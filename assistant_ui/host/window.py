"""Shared build paths and WebView2 settings for both desktop windows."""

from pathlib import Path

BUILD_DIR = Path(__file__).resolve().parents[2] / "build" / "assistant_ui"
APP_NAME = "Text Assistant"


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
