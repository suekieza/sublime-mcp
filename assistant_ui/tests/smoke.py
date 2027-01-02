"""Open each real desktop renderer in its own process with offline data."""

import faulthandler
import json
import os
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

import webview

from assistant_ui.host import companion
from sublime_mcp import manager, manager_dashboard, merge_dashboard, server

DIAGNOSTICS = "Offline diagnostics complete"


def check_window(title):
    """Require a round trip through the JS bridge after React renders."""
    create = webview.create_window
    observed = []

    def instrument(*args, **kwargs):
        window = create(*args, **kwargs)

        def inspect():
            # Manager renders its heading before its startup diagnostics round trip.
            # Closing WKWebView mid-reply can strand a Python bridge thread.
            for _ in range(150):
                heading = window.evaluate_js(
                    "document.querySelector('h1')?.textContent || ''"
                )
                ready = bool(heading)
                if ready and title == "Assistant Manager":
                    report = window.evaluate_js(
                        """document.querySelector('pre[aria-label="Diagnostics"]')"""
                        "?.textContent || ''"
                    )
                    ready = report == DIAGNOSTICS
                if ready:
                    observed.append(heading)
                    break
                time.sleep(0.1)
            window.destroy()

        window.events.loaded += inspect
        return window

    with patch.object(webview, "create_window", instrument):
        if title == "Text Assistant":
            if os.name == "nt":
                import win32gui

                # Monitor a valid handle without moving any application window.
                sys.argv[1:] = [str(win32gui.GetDesktopWindow()), "float"]
            companion.main()
        elif title == "Merge Assistant":
            with tempfile.TemporaryDirectory() as repo:
                server.git(repo, "init", "-b", "main")
                merge_dashboard.open_window(repo)
        else:
            assert manager_dashboard.available()
            with (
                patch.object(manager, "credential_status", return_value={}),
                patch.object(
                    manager,
                    "inspect_system",
                    return_value={"models": {}, "text": DIAGNOSTICS},
                ),
            ):
                manager_dashboard.open_window({"name": "Codex"})
    if observed != [title]:
        raise RuntimeError(f"Expected {title}, got {observed}")
    print(f"{title} rendered with {webview.renderer}", flush=True)


def main():
    """Keep the editor pipe open until the child has consumed its snapshot."""
    if len(sys.argv) > 1:
        # Include blocked workers in CI logs before the parent's 45s timeout.
        faulthandler.dump_traceback_later(35)
        check_window(sys.argv[1])
        return
    command = [sys.executable, "-m", "assistant_ui.tests.smoke"]
    with subprocess.Popen(command + ["Text Assistant"], stdin=subprocess.PIPE) as child:
        try:
            snapshot = dict(
                epoch=0,
                revision=1,
                text="",
                messages=[],
                provider="Codex",
                providers=["Codex"],
                model="Default",
                route="CLI",
                mode="Read",
                scopes=["Selection"],
                scope="Selection",
                title="sample.py",
                number=1,
            )
            child.stdin.write((json.dumps(snapshot) + "\n").encode())
            child.stdin.flush()
            if child.wait(timeout=45):
                raise RuntimeError("Text Assistant smoke test failed")
        finally:
            if child.poll() is None:
                child.kill()
    subprocess.run(command + ["Assistant Manager"], check=True, timeout=45)
    subprocess.run(command + ["Merge Assistant"], check=True, timeout=45)


if __name__ == "__main__":
    main()
