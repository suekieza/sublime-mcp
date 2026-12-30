"""Shared build paths and renderer settings for both desktop windows."""

import os
import sys
from pathlib import Path

BUILD_DIR = Path(__file__).resolve().parents[2] / "build" / "assistant_ui"
APP_NAME = "Text Assistant"


def renderer():
    """Select the same backend for screen enumeration and the GUI loop."""
    gui = {"win32": "edgechromium", "darwin": "cocoa", "linux": "qt"}[sys.platform]
    # Reading webview.screens initializes a backend before start(gui=...).
    os.environ["PYWEBVIEW_GUI"] = gui
    return gui


def page_html(page):
    """Allow pywebview to construct its JS wrappers only in the embedded page."""
    html = page.read_text(encoding="utf8")
    if os.name != "nt":
        # Qt enforces CSP on the bridge's injected new Function() calls.
        # Keep the bundle hash and leave standalone pages and WebView2 unchanged.
        html = html.replace(
            "script-src 'sha256-", "script-src 'unsafe-eval' 'sha256-", 1
        )
    return html


def enable_spelling_menu(window):
    """Restore WebView2's editing menu without enabling pywebview debug mode."""

    def editing_only(_sender, args):
        if not args.ContextMenuTarget.IsEditable:
            args.Handled = True

    def initialized(sender, args):
        if args.IsSuccess:
            core = sender.CoreWebView2
            core.Settings.AreDefaultContextMenusEnabled = True
            core.ContextMenuRequested += editing_only

    # pywebview disables the menu during initialization. Register after its
    # handler on the WinForms thread, before the document is displayed.
    window.native.webview.CoreWebView2InitializationCompleted += initialized
