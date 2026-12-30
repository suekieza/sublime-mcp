"""Assistant Manager window and its local pywebview message interface."""

import ctypes
import importlib.util
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import httpx

from sublime_mcp import agents, credentials, manager, privacy, providers

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "build" / "assistant_ui" / "manager.html"


def available():
    """Keep the native manager available for installations without the UI build."""
    packages = (
        ("webview", "qtpy", "PySide6") if sys.platform == "linux" else ("webview",)
    )
    return PAGE.is_file() and all(
        importlib.util.find_spec(name) is not None for name in packages
    )


class Dashboard:
    """Serve only manager actions. The JS bridge calls these on worker threads."""

    def __init__(self, profile):
        try:
            self._profile = providers.validate(profile)
        except ValueError:
            self._profile = {"name": "Select provider"}
        self._lock = threading.Lock()
        self._progress = ""
        self._running = ""

    def initial(self):
        """Expose selectable options and the profile, never provider secrets."""
        return {
            "profile": self._profile,
            "agents": {name: spec[1] for name, spec in agents.TOOLS.items()},
            "direct": providers.DIRECT,
            "efforts": agents.EFFORTS,
            "modes": privacy.MODES,
            "policy": privacy.mode(),
            "credentials": manager.credential_status(),
            "canStoreKeys": credentials.win32cred is not None,
        }

    def progress(self):
        """Return the current model download or capability test stage."""
        return self._progress

    def _report(self, text):
        self._progress = text

    def perform(self, action, data):
        """Serialize requests and keep errors local to the dashboard."""
        if not self._lock.acquire(blocking=False):
            return {"error": "Wait for the current operation to finish."}
        try:
            self._running = action
            return self._perform(action, data)
        except (ValueError, RuntimeError) as exc:
            return {"error": str(exc)[:400]}
        except httpx.HTTPError:
            return {
                "error": "Request failed. Check the service, connection and credentials."
            }
        except Exception:
            return {
                "error": "Operation failed. Check the installation and permissions."
            }
        finally:
            self._progress = self._running = ""
            self._lock.release()

    def _perform(self, action, data):
        if action in ("diagnostics", "updates"):
            return manager.inspect_system(action == "updates")
        if action == "privacy":
            privacy.save(data["mode"])
            return {"policy": privacy.mode()}
        if action == "save":
            self._profile = providers.save(data["profile"])
            return {"profile": self._profile}
        if action == "catalog":
            profile = providers.validate(dict(data["profile"], model="discovery"))
            return {"catalog": manager.catalog(profile)}
        if action == "test":
            profile = providers.validate(data["profile"])
            return {"text": manager.capabilities(profile, self._report)}
        if action == "credential":
            name = data["name"]
            if name not in providers.ENDPOINTS:
                raise ValueError("Choose a built-in API provider.")
            if os.environ.get(providers.ENDPOINTS[name][1], "").strip():
                raise ValueError("This key is managed by an environment variable.")
            if data.get("remove") is True:
                credentials.update(name, None)
            elif isinstance(data.get("key"), str):
                credentials.update(name, data["key"])
            else:
                raise ValueError("Enter an API key.")
            return {"credentials": manager.credential_status()}
        if action in ("download", "maintain"):
            if data.get("confirmed") is not True:
                raise ValueError("Confirm the operation first.")
            if privacy.mode() == "Local only":
                raise ValueError("Network changes are disabled in Local only mode.")
            if action == "download":
                return {"text": manager.pull(data["model"], self._report)}
            if data["name"] not in agents.TOOLS:
                raise ValueError("Unknown agent.")
            return {"text": agents.maintain(data["name"], data["operation"])}
        raise ValueError("Unknown manager operation.")


def open_window(profile):
    """Run the dashboard on its own process's main thread."""
    import webview  # pylint: disable=import-error
    from assistant_ui.host.window import page_html, renderer

    bridge = Dashboard(profile)
    gui_name = renderer()
    screen = webview.screens[0]
    window = webview.create_window(
        "Assistant Manager",
        html=page_html(PAGE),
        js_api=bridge,
        width=min(1460, screen.width - 64),
        height=min(820, screen.height - 88),
        min_size=(760, 540),
        background_color="#12161e",
    )

    def theme():
        """Use the system title bar for resizing, snapping and keyboard controls."""
        hwnd = ctypes.c_void_p(window.native.Handle.ToInt64())
        for attr, color in ((20, 1), (35, 0x29231E), (36, 0xFFFFFF)):
            value = ctypes.c_int(color)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), 4
            )

    def closing():
        if bridge._running in (
            "test",
            "download",
            "maintain",
            "credential",
            "save",
            "privacy",
        ):
            bridge._report("Wait for the current operation to finish before closing.")
            return False
        return True

    window.events.closing += closing
    icon = None
    if os.name == "nt":
        window.events.before_show += theme
        icon = str(ROOT / "assistant_ui" / "manager" / "feather.ico")
    webview.start(gui=gui_name, icon=icon)
    return bridge._profile


def from_merge(parent, profile):
    """Keep Tk responsive while pywebview owns a separate process and UI thread."""
    import tkinter as tk
    from tkinter import messagebox

    done = tk.BooleanVar(parent, False)
    result = []

    def run():
        try:
            output = subprocess.check_output(
                [sys.executable, str(ROOT / "assistant.py"), "--manager", "--json"],
                input=json.dumps(profile).encode("utf8"),
                creationflags=agents.HIDDEN,
            )
            result.append(json.loads(output)["profile"])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            result.append(None)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def poll():
        if thread.is_alive():
            parent.after(100, poll)
        else:
            done.set(True)

    pinned = parent.attributes("-topmost")
    parent.attributes("-topmost", False)
    if os.name == "nt":
        parent.attributes("-disabled", True)
    else:
        # Tk's -disabled attribute is Windows-only. Prevent a second manager
        # from starting while the first one owns the profile.
        parent.withdraw()
    try:
        parent.after(100, poll)
        parent.wait_variable(done)
    finally:
        if os.name == "nt":
            parent.attributes("-disabled", False)
        else:
            parent.deiconify()
        parent.attributes("-topmost", pinned)
    if not result or result[0] is None:
        messagebox.showerror(
            "Assistant Manager", "Could not open the dashboard.", parent=parent
        )
        return profile
    return result[0]
