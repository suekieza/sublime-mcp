"""Create the real companion in an isolated Git checkout on desktop runners."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sublime_mcp import launcher, server
from sublime_mcp.platforms import layout


class PlatformTests(unittest.TestCase):
    """Desktop paths and GUI smoke tests."""

    def test_package_locations(self):
        """Generate the expected platform-specific package paths."""
        home = Path("example")
        self.assertEqual(
            layout("darwin", home, {})[:4],
            (
                home / "Library/Application Support",
                "Sublime Text",
                "Sublime Merge",
                "OSX",
            ),
        )
        self.assertEqual(
            layout("linux", home, {"XDG_CONFIG_HOME": "cfg"})[:4],
            (Path("cfg"), "sublime-text", "sublime-merge", "Linux"),
        )
        self.assertEqual(
            layout("win32", home, {"APPDATA": "data"})[-2:],
            ("Windows", "Scripts/python.exe"),
        )

    @unittest.skipUnless(
        os.getenv("SUBLIME_GUI_TEST"), "requires a desktop or virtual display"
    )
    def test_companion_window(self):
        # Keep Tk's interpreter and finalizers out of the threaded MCP test process.
        """Start a real Tk window and wait for the initial Git report."""
        if os.environ.get("SUBLIME_TK_CHILD") != "1":
            # Discovery with -s tests omits the package prefix in the parent.
            test_id = self.id() if __package__ else "tests." + self.id()
            subprocess.run(
                [sys.executable, "-m", "unittest", test_id],
                env=dict(os.environ, SUBLIME_TK_CHILD="1"),
                check=True,
                timeout=45,
            )
            return
        import tkinter as tk

        observed = []
        mainloop = tk.Tk.mainloop

        def children(parent):
            """Walk the widget hierarchy below the supplied container.

            Args:
                parent: Parent Tk widget.

            Yields:
                Each descendant widget in traversal order.
            """
            for widget in parent.winfo_children():
                yield widget
                yield from children(widget)

        def smoke(window):
            """Exercise the live integration and verify the expected result.

            Args:
                window: Companion window under test.
            """
            window.withdraw()

            def inspect():
                """Inspect the running companion widgets before ending the test."""
                for widget in children(window):
                    if isinstance(
                        widget, tk.Text
                    ) and "Working tree clean" in widget.get("1.0", "end"):
                        observed.extend(
                            b.cget("text")
                            for b in children(window)
                            if isinstance(b, tk.Button)
                        )
                        for button in list(children(window)):
                            if isinstance(button, tk.Button) and button.cget(
                                "text"
                            ) in {"Compare", "Stashes", "Checkout"}:
                                button.invoke()
                                for dialog in list(window.winfo_children()):
                                    if isinstance(dialog, tk.Toplevel):
                                        observed.append(
                                            dialog.title().split(" / ")[-1].strip()
                                        )
                                        dialog.destroy()
                        window.destroy()
                        return
                window.after(100, inspect)

            window.after(100, inspect)
            window.after(12000, window.destroy)
            mainloop(window)

        with tempfile.TemporaryDirectory() as repo:
            server.git(repo, "init", "-b", "main")
            with (
                patch("os.getcwd", return_value=repo),
                patch.object(tk.Tk, "mainloop", smoke),
            ):
                launcher.companion(view="legacy")
        self.assertTrue(
            {
                "Refresh",
                "Commit draft",
                "Safe pull",
                "Stashes",
                "Compare",
                "Checkout",
            }.issubset(observed)
        )
