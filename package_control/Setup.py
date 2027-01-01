"""Opt-in setup for the packaged Sublime Text frontend. Use only the stdlib here."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import sublime  # pylint: disable=import-error
import sublime_plugin  # pylint: disable=import-error

SETTINGS = "StudioAssistant.sublime-settings"
PREFIX = "Packages/StudioAssistant/"
BUSY = threading.Lock()
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def load(name):
    """Read the same resources from a packed or unpacked distribution."""
    return sublime.load_binary_resource(PREFIX + name)


def unpack(folder):
    """Materialize only manifest entries in a freshly created backend directory."""
    manifest = json.loads(load("backend.json").decode("utf8"))
    for name, digest in manifest.items():
        if (
            "\\" in name
            or ":" in name
            or any(part in ("", ".", "..") for part in name.split("/"))
        ):
            raise ValueError("Invalid backend resource path.")
        data = load("backend/" + name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Package changed during setup. Reinstall and try again.")
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
    # The existing installer reads this to generate its platform resources.
    (folder / "plugins/sublime_text/StudioAssistant.py").write_bytes(
        load("StudioAssistant.py")
    )
    for name in ("LICENSE", "THIRD-PARTY-NOTICES.txt"):
        (folder / name).write_bytes(load(name))


def base_python(folder):
    """Find an external Python 3.11+ with venv and Tk, never the editor host."""
    candidates = [("py", "-3")] if os.name == "nt" else []
    candidates.extend([("python3",), ("python",)])
    for name, *args in candidates:
        exe = shutil.which(name)
        if not exe or not os.path.isabs(exe):
            continue
        command = [exe] + args
        try:
            probe = subprocess.run(
                command
                + [
                    "-I",
                    "-c",
                    "import sys, tkinter, venv; sys.exit(sys.version_info < (3,11))",
                ],
                cwd=str(folder),
                timeout=12,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=HIDDEN,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if not probe.returncode:
            return command
    raise RuntimeError(
        "Install Python 3.11+ with venv and Tk on PATH, then restart Sublime Text."
    )


def invoke(root, command, action):
    """Run a fixed installer action without a shell or project-specific Python paths."""
    script = root / "scripts/install_assistant.py"
    if not script.is_file():
        raise ValueError("The backend does not contain the Assistant installer.")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH")}
    result = subprocess.run(
        command + ["-I", str(script), action],
        cwd=str(root),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=HIDDEN,
        timeout=1200,
        check=False,
    )
    if result.returncode:
        # Avoid exposing package index credentials or URLs from pip's output.
        if action.startswith("prepare-"):
            raise RuntimeError(
                "Could not prepare the Python environment. Check Git, pip and network access. "
                "If the desktop dependencies are unavailable, try native setup."
            )
        raise RuntimeError(
            result.stdout.decode("utf8", "replace")[-600:] or "Integration failed."
        )


def create_runtime(parent, action):
    """Keep the previous backend intact until the new environment passes its checks."""
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="runtime-", dir=str(parent)))
    try:
        unpack(root)
        invoke(root, base_python(root), action)
        return root
    except Exception:
        # This directory was created exclusively for the current attempt.
        shutil.rmtree(str(root), ignore_errors=True)
        raise


def executable(root):
    """Return the interpreter selected by the trusted backend connection."""
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


class StudioSetupCommand(sublime_plugin.WindowCommand):
    """Start the wizard explicitly or when opening a disconnected package."""

    def run(self):
        """Present only actions that make sense for the current connection."""
        if BUSY.locked():
            sublime.status_message("StudioAssistant setup is already running.")
            return
        value = sublime.load_settings(SETTINGS).get("root") or ""
        root = Path(value)
        connected = (
            root.is_absolute()
            and executable(root).is_file()
            and (root / "assistant.py").is_file()
        )
        options = []
        if connected:
            options.extend(
                [
                    ("Choose provider in Assistant Manager", "studio_manager"),
                    ("Open chat", "studio_assistant"),
                    ("Enable or update Sublime Merge", "update-merge"),
                    ("Enable or update the MCP editor bridge", "update-bridge"),
                ]
            )
        options.extend(
            [
                ("Set up a new backend with desktop UI", "prepare-package"),
                ("Set up a new backend with native UI", "prepare-native"),
                ("Connect an existing backend", "studio_connect_backend"),
            ]
        )

        def choose(index):
            if index < 0:
                return
            action = options[index][1]
            if action.startswith("studio_"):
                self.window.run_command(action)
                return
            parent = Path.home() / ".sublime-assistant" / "backends"
            if action.startswith("prepare-"):
                prompt = (
                    "Create a private backend in " + str(parent) + "?\n\n"
                    "Runs bundled code with Python 3.11+ and uses pip to download dependencies. "
                    "Requires Git and internet access. No provider credentials are needed."
                )
                if connected:
                    prompt += "\n\nSwitches this editor to the new backend. Re-enable Merge afterwards if used."
            else:
                feature = (
                    "Sublime Merge menus and the Ctrl+Alt+Space shortcut"
                    if action == "update-merge"
                    else "the local MCP bridge in Packages/User, allowing local tools to read and edit buffers"
                )
                prompt = "Run the installer from {} to enable {}?".format(root, feature)
            if sublime.ok_cancel_dialog(prompt, "Continue") and BUSY.acquire(False):
                sublime.status_message("StudioAssistant setup is running…")
                threading.Thread(
                    target=self.setup, args=(action, root, parent), daemon=True
                ).start()

        self.window.show_quick_panel([item[0] for item in options], choose)

    def setup(self, action, root, parent):
        """Keep Python environment creation and installation off the UI thread."""
        try:
            if action.startswith("prepare-"):
                root = create_runtime(parent, action)
            else:
                invoke(root, [str(executable(root))], action)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            sublime.set_timeout(lambda error=str(exc): sublime.error_message(error), 0)
        else:
            sublime.set_timeout(lambda: self.finish(action, root), 0)
        finally:
            BUSY.release()

    def finish(self, action, root):
        """Commit the new connection only after successful setup."""
        if action.startswith("prepare-"):
            settings = sublime.load_settings(SETTINGS)
            settings.set("root", str(root))
            settings.set("desktop_ui", action == "prepare-package")
            sublime.save_settings(SETTINGS)
            sublime.status_message("StudioAssistant is ready. Choose a provider.")
        else:
            sublime.message_dialog(
                "Merge integration enabled. Reopen Sublime Merge to refresh its commands."
                if action == "update-merge"
                else "Editor bridge enabled. Configure your MCP client separately."
            )
        self.run()
