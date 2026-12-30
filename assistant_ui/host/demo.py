"""Open the offline sample in a WebView2 window."""

import webview

from window import APP_NAME, BUILD_DIR, enable_spelling_menu


def main():
    """Display the self-contained build without starting an HTTP server."""
    page = BUILD_DIR / "demo.html"
    if not page.is_file():
        raise SystemExit("Run npm run build in assistant_ui/ first.")
    screen = webview.screens[0]
    window = webview.create_window(
        APP_NAME + " · Offline preview",
        html=page.read_text(encoding="utf-8"),
        width=min(730, screen.width - 32),
        height=min(890, screen.height - 90),
        min_size=(370, 520),
        background_color="#191b1e",
    )
    window.events.before_show += enable_spelling_menu
    webview.start(gui="edgechromium")


if __name__ == "__main__":
    main()
