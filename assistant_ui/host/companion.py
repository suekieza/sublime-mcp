"""WebView2 companion. Only the parent Sublime process can feed it state."""

import ctypes
import json
import os
import queue
import sys
import threading
from pathlib import Path

import webview
import win32con as flags
import win32gui as gui

# Sublime launches this script with -I. Load the sibling desktop helper from
# the installed checkout, independent of the active project's working directory.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from docking import Dock
from window import BUILD_DIR, enable_spelling_menu

PAGE = BUILD_DIR / "assistant.html"


class Bridge:
    """Expose two narrow methods to the local page, with no listener or filesystem API."""

    def __init__(self):
        self._states = queue.Queue()
        self._toggle = threading.Event()
        self._lock = threading.Lock()

    def receive(self):
        """Wait for the next editor snapshot or window state update."""
        try:
            return self._states.get(timeout=1)
        except queue.Empty:
            return None

    def send(self, event):
        """Deliver actions in order over the inherited output pipe."""
        if event.get("action") == "ToggleDock":
            self._toggle.set()
            return
        with self._lock:
            sys.stdout.buffer.write((json.dumps(event) + "\n").encode("utf8"))
            sys.stdout.buffer.flush()


def main():
    """Exit when the plugin closes its pipe, including on plugin reload."""
    editor = int(sys.argv[1])
    bridge = Bridge()
    window = webview.create_window(
        "Sublime MCP Assistant",
        html=PAGE.read_text(encoding="utf8"),
        js_api=bridge,
        width=730,
        height=min(890, webview.screens[0].height - 90),
        min_size=(360, 500),
        background_color="#191b1e",
    )
    done = threading.Event()
    focus = threading.Event()

    def read():
        try:
            # The parent keeps stdin open until this child exits. A private reader
            # avoids holding the interpreter's standard input lock during shutdown.
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as incoming:
                for line in incoming:
                    state = json.loads(line.decode("utf8"))
                    if state.get("focus"):
                        focus.set()
                    else:
                        bridge._states.put(state)
        finally:
            done.set()

    def monitor():
        window.events.shown.wait()
        # DWM reports physical pixels. Use matching coordinates on this docking
        # thread even when the two monitors have different scaling settings.
        set_dpi = getattr(ctypes.windll.user32, "SetThreadDpiAwarenessContext", None)
        if set_dpi:
            set_dpi(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        panel = window.native.Handle.ToInt64()
        dock = Dock(editor, panel)
        if sys.argv[2] == "dock":
            bridge._toggle.set()
        previous = None
        try:
            while not done.wait(0.15) and gui.IsWindow(editor) and gui.IsWindow(panel):
                try:
                    if bridge._toggle.is_set():
                        bridge._toggle.clear()
                        if dock.active:
                            dock.detach()
                        else:
                            dock.attach()
                    dock.follow()
                    if dock.active != previous:
                        bridge._states.put({"docked": dock.active})
                        previous = dock.active
                    if focus.is_set():
                        focus.clear()
                        if gui.IsIconic(panel):
                            gui.ShowWindow(panel, flags.SW_RESTORE)
                        gui.SetForegroundWindow(panel)
                except gui.error:
                    # Windows can deny foreground activation while another app is active.
                    continue
        finally:
            dock.detach()
            if gui.IsWindow(panel):
                window.destroy()

    threading.Thread(target=read, daemon=True).start()
    window.events.before_show += enable_spelling_menu
    window.events.closed += done.set
    webview.start(monitor, gui="edgechromium")


if __name__ == "__main__":
    main()
