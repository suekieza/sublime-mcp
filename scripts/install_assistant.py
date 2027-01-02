"""Per-user desktop setup. Only the standard library is needed to start."""

import argparse
import base64
import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(root))
from sublime_mcp.platforms import (  # pylint: disable=wrong-import-position  # bootstrap from checkout
    codex_path,
    layout,
)

from scripts.runtime_check import (
    check_version,
    check_wheels,
)  # pylint: disable=wrong-import-position

base, text_app, merge_app, keymap, interpreter = layout(
    sys.platform, Path.home(), os.environ
)
python = root / ".venv" / interpreter
BRIDGE = text_app + "/Packages/User/SublimeCodexBridge.py"
STATE_NAME = "StudioAssistant/install.json"
actions = (
    "install",
    "update",
    "repair",
    "diagnostics",
    "uninstall",
    "update-text",
    "update-merge",
)


def files():
    """Generate application-relative package files for the current checkout.

    Returns:
        Mapping of relative installation paths to file contents.
    """
    result = {
        BRIDGE: (root / "plugins/sublime_text/SublimeCodexBridge.py").read_bytes()
    }
    for app in (text_app, merge_app):
        prefix = app + "/Packages/StudioAssistant/"

        def write(name, value, folder=prefix):
            """Serialize a settings or keymap resource into the installation manifest.

            Args:
                name: Filename for the generated resource.
                value: JSON-compatible settings, commands or key bindings.
                folder: Package directory relative to the application data directory.
            """
            result[folder + name] = json.dumps(value, indent=2).encode()

        if app == text_app:
            result[prefix + "StudioAssistant.py"] = (
                root / "plugins/sublime_text/StudioAssistant.py"
            ).read_bytes()
            write("StudioAssistant.sublime-settings", {"root": str(root)})
            action = {"command": "studio_assistant"}
        else:
            launch = " ".join(
                shlex.quote(p.as_posix()) for p in (python, root / "assistant.py")
            )
            action = {
                "command": "git",
                "args": {
                    "argv": [
                        "-c",
                        "alias.studiochat=!" + launch + " --launch",
                        "studiochat",
                    ]
                },
            }
        if app == text_app:
            commands = [dict(action, caption="Text Assistant: Open Chat")]
            commands.append(
                {"command": "studio_manager", "caption": "Text Assistant: Manager"}
            )
        else:

            def merge_action(caption, *arguments, argv=action["args"]["argv"]):
                """Pass context values as Git arguments, outside the shell alias."""
                return {
                    "command": "git",
                    "args": {"argv": [*argv, *arguments]},
                    "caption": caption,
                }

            draft = merge_action("Assistant: Draft Commit Message", "draft")
            commands = [merge_action("Assistant: Inspect Current Branch"), draft]
            write("Advanced Commit.sublime-menu", [draft])
            write(
                "Branch.sublime-menu",
                [merge_action("Assistant: Inspect Branch", "inspect", "$ref")],
            )
        write("Default.sublime-commands", commands)
        keys = [dict(action, keys=["ctrl+alt+space"])]
        if app == text_app:
            send = ["ctrl+enter"] + (
                ["super+enter"] if sys.platform == "darwin" else []
            )
            for shortcut in send:
                keys.append(
                    {
                        "keys": [shortcut],
                        "command": "studio_chat_send",
                        "context": [
                            {"key": "setting.studio_composer", "operand": True}
                        ],
                    }
                )
        write(f"Default ({keymap}).sublime-keymap", keys)
    return result


def digest(data):
    """Identify package content independently of Windows line endings.

    Args:
        data: File contents as bytes.

    Returns:
        Hexadecimal SHA-256 digest after normalizing Windows line endings.
    """
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def installed(name, data):
    """Compare the installed file with its generated contents.

    Args:
        name: File path relative to the application data directory.
        data: File contents as bytes.

    Returns:
        Whether the installed file matches the expected contents.
    """
    path = base / name
    if not path.is_file():
        return False
    actual = digest(path.read_bytes())
    return actual == digest(data)


def original_text_file(name, data):
    """Recognize shipped versions that predate installation ownership tracking.

    Args:
        name: File path relative to the application data directory.
        data: File contents as bytes.

    Returns:
        Whether the file matches a recognized earlier installation.
    """
    prefix = text_app + "/Packages/StudioAssistant/"
    if name.endswith("/Default.sublime-commands"):
        current = json.loads(files()[name])
        # Older releases shipped only the chat command.
        return any(
            digest(data)
            == digest(
                json.dumps([dict(current[0], caption=caption)], indent=2).encode()
            )
            for caption in ("Assistant: Open Chat", "Codex: Ask Assistant")
        )
    if name == BRIDGE:
        return (
            digest(data)
            == "269e79f827036056496bf1e2e60015638c04e85b3d278e9e427f0fdb9bd7ff35"
        )
    if name == prefix + "StudioAssistant.py":
        return digest(data) in {
            "c2136174343550a84200f11455de049d3775605390f9796ae346709a9a754620",
            "2f5a93bfec3a2cb71392722fbf2cddd902a8474fa0a18da022db7fc7b5a542cf",
            "8d301b884086f5d9e0b40898b5bf03f135c19dd0e28f13f905cf27c928de0acb",
            "8de27915c2acffd844e604ff37a9a6bda652dabd22b55b55f91ee33f6563a9f9",
        }
    if name == prefix + f"Default ({keymap}).sublime-keymap":
        original = [{"command": "studio_assistant", "keys": ["ctrl+alt+space"]}]
        return digest(data) == digest(json.dumps(original, indent=2).encode())
    return False


def load():
    """Read the current user's installation record or initialize an empty one.

    Returns:
        Saved installation metadata or an empty initial record.
    """
    path = base / STATE_NAME
    if not path.exists():
        return {"files": {}, "mcp": False}
    return json.loads(path.read_text(encoding="utf8"))


def store(state):
    """Atomically replace the installation record.

    Args:
        state: Installer metadata recording managed files and registration.
    """
    path = base / STATE_NAME
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf8")
    tmp.replace(path)


def install(text_only=False, merge_only=False, bridge_only=False):
    """Preflight file ownership before copying any plugins or key bindings.

    Args:
        text_only: Whether to update only the Sublime Text integration.
        merge_only: Whether to update only Sublime Merge menus and shortcuts.
        bridge_only: Whether to install just the MCP editor bridge.

    Raises:
        RuntimeError: The Python environment is missing or an unmanaged file would be
            overwritten.
    """
    if not python.is_file():
        raise RuntimeError("Python environment is missing.")
    state = load()
    managed = state["files"]
    targets = files()
    if bridge_only:
        targets = {BRIDGE: targets[BRIDGE]}
    elif text_only or merge_only:
        app = text_app if text_only else merge_app
        targets = {
            k: v
            for k, v in targets.items()
            if k.startswith(app + "/Packages/StudioAssistant/")
        }
    for name, data in targets.items():
        path = base / name
        if (
            path.exists()
            and not installed(name, data)
            and digest(path.read_bytes()) != managed.get(name)
        ):
            if name not in managed and original_text_file(name, path.read_bytes()):
                state.setdefault("originals", {})[name] = base64.b64encode(
                    path.read_bytes()
                ).decode()
                continue
            raise RuntimeError(
                f"Preserved a different file at {path}. Back it up and move it before installing."
            )
    for name, data in targets.items():
        path = base / name
        if installed(name, data):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        managed[name] = digest(data)
        store(state)
        print("Installed", path)
    store(state)


def command(*args, capture=False):
    """Run a setup command from the checkout and raise on failure.

    Args:
        *args: Command arguments in execution order.
        capture: Whether to collect command output.

    Returns:
        Captured standard output, or None when capture is disabled.

    Raises:
        RuntimeError: The command exits unsuccessfully.
    """
    p = subprocess.run(
        args,
        check=False,
        cwd=root,
        capture_output=capture,
        text=True,
        encoding="utf8",
        errors="replace",
    )
    if p.returncode:
        raise RuntimeError(
            f"{Path(args[0]).name} {args[1]} failed (exit {p.returncode})."
        )
    return p.stdout


def codex():
    """Resolve the CLI or report how to repair a missing installation.

    Returns:
        Path to the available Codex command.

    Raises:
        RuntimeError: The Codex CLI cannot be located.
    """
    exe = codex_path()
    if not exe:
        raise RuntimeError("Install Codex CLI with codex on PATH, then run Repair.")
    return exe


def registration():
    """Locate the sublime entry in the active Codex profile.

    Returns:
        Existing Sublime MCP entry, or None if no entry matches.
    """
    entries = json.loads(command(codex(), "mcp", "list", "--json", capture=True))
    return next((item for item in entries if item["name"] == "sublime"), None)


def matches(item, folder):
    """Check the transport and both executable paths against one checkout.

    Args:
        item: MCP registration returned by the Codex CLI.
        folder: Directory containing the Assistant checkout.

    Returns:
        Whether the registration starts this checkout's server over standard I/O.
    """
    transport = item.get("transport", {})
    return (
        transport.get("type") == "stdio"
        and Path(transport.get("command") or "") == folder / ".venv" / interpreter
        and [Path(a) for a in transport.get("args", [])] == [folder / "server.py"]
    )


def register():
    """Register this checkout while preserving unrelated server configurations.

    Raises:
        RuntimeError: Another installation owns the existing registration.
    """
    item = registration()
    state = load()
    if item:
        if matches(item, root) and item.get("enabled", True):
            print("Existing sublime MCP registration retained.")
            return
        old = Path(state.get("mcp") or root)
        if not (
            state.get("mcp") and old != root and not old.exists() and matches(item, old)
        ):
            raise RuntimeError(
                "Existing sublime MCP registration differs or is disabled. "
                "Preserved it. Check codex mcp get sublime."
            )
    command(
        codex(), "mcp", "add", "sublime", "--", str(python), str(root / "server.py")
    )
    state["mcp"] = str(root)
    store(state)


def uninstall():
    """Remove owned files only when unchanged and restore previous versions."""
    state = load()
    if state.get("mcp"):
        item = registration()
        if item and matches(item, Path(state["mcp"])):
            command(codex(), "mcp", "remove", "sublime")
        elif item:
            print("Kept changed MCP registration.")
        state["mcp"] = False
        store(state)
    for name in files():
        path = base / name
        if name not in state["files"]:
            if path.is_file():
                print("Kept pre-existing file", path)
            continue
        if path.exists():
            if digest(path.read_bytes()) != state["files"][name]:
                print("Kept modified file", path)
                continue
            previous = state.get("originals", {}).pop(name, None)
            if previous:
                path.write_bytes(base64.b64decode(previous))
                print("Restored", path)
            else:
                path.unlink()
                print("Removed", path)
        del state["files"][name]
        store(state)
    if not state["files"]:
        (base / STATE_NAME).unlink(missing_ok=True)
    print("Checkout, Python environment and Codex sign-in retained.")


def verify_env():
    """Check interpreter, package pins, imports and dependency consistency."""
    command(
        str(python),
        "-c",
        """import sys, importlib.metadata as meta
from pathlib import Path
from scripts.runtime_check import check_version
check_version(sys.version_info)
for line in Path('requirements.txt').read_text().splitlines():
    if line.startswith('pywin32==') and sys.platform != 'win32':
        continue
    if '==' in line:
        package, pin = line.split(';')[0].strip().split('==')
        assert meta.version(package) == pin, package
import tkinter
from sublime_mcp import server, assistant, merge_tools
if sys.platform == 'win32':
    import win32com.client
    assert Path(sys.executable).with_name('pythonw.exe').is_file()
""",
        capture=True,
    )
    command(str(python), "-m", "pip", "check", capture=True)


def environment(repair):
    """Create or repair the private virtual environment using the base interpreter.

    Args:
        repair: Whether to rebuild the Python environment.
    """
    try:
        verify_env()
        if not repair:
            return
    except (RuntimeError, OSError):
        pass
    check_wheels(root / "wheelhouse", sys.version_info)
    runtime = Path(sys._base_executable)
    command(str(runtime), "-m", "venv", str(root / ".venv"))
    args = ["--force-reinstall"] if repair else []
    wheels = root / "wheelhouse"
    if wheels.is_dir():
        print("Using offline packages from", wheels)
        args.extend(["--no-index", "--find-links", str(wheels)])
    command(str(python), "-m", "pip", "install", *args, "-r", "requirements.txt")
    verify_env()


def diagnostics(login=True, use_codex=True):
    """Report all failed setup checks together.

    Args:
        login: Whether to check the Codex login status.
        use_codex: Whether to check the Codex executable and registration.

    Raises:
        RuntimeError: One or more required checks fail.
    """
    errors = []

    def check(label, test):
        """Run one diagnostic and collect any reported failure.

        Args:
            label: Name of the diagnostic shown in the setup report.
            test: Callable that performs one diagnostic check.
        """
        try:
            if test() is False:
                raise RuntimeError("missing or different")
            print("[OK]", label)
        except (RuntimeError, ValueError, OSError) as exc:
            print("[CHECK]", label, "-", exc)
            errors.append(label)

    check("Git", lambda: command("git", "--version", capture=True))
    check("Python 3.11+, dependencies, Tk and MCP imports", verify_env)
    if login and use_codex:
        check(
            "Codex sign-in", lambda: command(codex(), "login", "status", capture=True)
        )

    def registered():
        """Check whether the current checkout owns the MCP registration.

        Returns:
            Whether the registered server matches this checkout.
        """
        item = registration()
        return bool(item and matches(item, root) and item.get("enabled", True))

    if use_codex:
        check("Codex sublime MCP", registered)
    else:
        print("Codex setup skipped. Choose Ollama or another provider in Assistant.")
    for name, data in files().items():
        check(name, lambda n=name, d=data: installed(n, d))
    if errors:
        raise RuntimeError(
            f"{len(errors)} check(s) need attention. Review the messages above."
        )
    print(
        "Configuration checks passed. Restart Sublime Text and Merge after installation."
    )


def prepare_package(desktop=True):
    """Prepare the private runtime without installing loose Text package files."""
    command("git", "--version")
    environment(False)
    if desktop:
        for page in ("assistant", "manager", "merge"):
            if not (root / "build" / "assistant_ui" / (page + ".html")).is_file():
                raise RuntimeError("The desktop bundle is missing " + page + ".html")
        command(
            str(python), "-m", "pip", "install", "-r", "assistant_ui/requirements.txt"
        )
        command(str(python), "-m", "pip", "check")
        command(str(python), "-c", "import webview")


def main():
    """Dispatch a command-line action or show the interactive installer menu."""
    check_version(sys.version_info)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            *actions,
            "menu",
            "prepare-package",
            "prepare-native",
            "update-bridge",
        ),
        nargs="?",
        default="menu",
    )
    parser.add_argument(
        "--no-login",
        action="store_true",
        help="Skip interactive authentication and its check",
    )
    parser.add_argument(
        "--no-codex", action="store_true", help="Skip Codex registration and login"
    )
    args = parser.parse_args()
    action = args.action
    if action == "menu":
        print("Sublime Assistant    " + str(root))
        for i, name in enumerate(actions, 1):
            print(f"  {i}. {name.title()}")
        choice = input(f"Choose 1-{len(actions)} [1] or Q to quit: ").strip() or "1"
        if choice not in {str(i) for i in range(1, len(actions) + 1)}:
            return
        action = actions[int(choice) - 1]
        if (
            action == "uninstall"
            and input("Remove installer-managed files and registration? [y/N] ").lower()
            != "y"
        ):
            return
    if action in ("prepare-package", "prepare-native"):
        prepare_package(desktop=action == "prepare-package")
        return
    if action == "update-bridge":
        install(bridge_only=True)
        return
    if action == "update-merge":
        install(merge_only=True)
        print("Merge Assistant updated. Press Ctrl+Alt+Space in Sublime Merge.")
        return
    if action == "update-text":
        install(text_only=True)
        print("Text Assistant updated. Press Ctrl+Alt+Space in the editor.")
        return
    if action == "uninstall":
        uninstall()
        return
    use_codex = not args.no_codex and bool(codex_path())
    if action != "diagnostics":
        print("Close the companion and Sublime apps before updating files.")
        command("git", "--version")
        environment(action == "repair")
        install()
        if use_codex:
            register()
        if (
            use_codex
            and not args.no_login
            and subprocess.run([codex(), "login", "status"], check=False).returncode
        ):
            command(codex(), "login")
    diagnostics(not args.no_login, use_codex)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, EOFError) as exc:
        print("Setup incomplete:", exc)
        sys.exit(1)
