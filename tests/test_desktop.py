"""Create the real companion in an isolated Git checkout on desktop runners."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sublime_mcp import assistant, server
from sublime_mcp.platforms import layout


class PlatformTests(unittest.TestCase):
    def test_package_locations(self):
        home = Path("example")
        self.assertEqual(layout("darwin", home, {})[:4],
                         (home / "Library/Application Support", "Sublime Text", "Sublime Merge", "OSX"))
        self.assertEqual(layout("linux", home, {"XDG_CONFIG_HOME": "cfg"})[:4],
                         (Path("cfg"), "sublime-text", "sublime-merge", "Linux"))
        self.assertEqual(layout("win32", home, {"APPDATA": "data"})[-2:],
                         ("Windows", "Scripts/python.exe"))

    @unittest.skipUnless(os.getenv("SUBLIME_GUI_TEST"), "requires a desktop or virtual display")
    def test_companion_window(self):
        # Keep Tk's interpreter and finalizers out of the threaded MCP test process.
        if os.environ.get("SUBLIME_TK_CHILD") != "1":
            subprocess.run([sys.executable, "-m", "unittest", self.id()],
                           env=dict(os.environ, SUBLIME_TK_CHILD="1"), check=True, timeout=45)
            return
        import tkinter as tk
        observed = []
        mainloop = tk.Tk.mainloop

        def children(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from children(widget)

        def smoke(window):
            window.withdraw()
            def inspect():
                for widget in children(window):
                    if isinstance(widget, tk.Text) and "Working tree clean" in widget.get("1.0", "end"):
                        observed.extend(b.cget("text") for b in children(window) if isinstance(b, tk.Button))
                        window.destroy()
                        return
                window.after(100, inspect)
            window.after(100, inspect)
            window.after(12000, window.destroy)
            mainloop(window)

        with tempfile.TemporaryDirectory() as repo:
            server.git(repo, "init", "-b", "main")
            with patch("os.getcwd", return_value=repo), patch.object(tk.Tk, "mainloop", smoke):
                assistant.companion()
        self.assertTrue({"Refresh", "Commit draft", "Safe pull"}.issubset(observed))
