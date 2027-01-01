"""Route desktop, editor and review requests without starting Tk for CLI operations."""

import ctypes
import json
import os
import sys
from pathlib import Path

from sublime_mcp import providers
from sublime_mcp.assistant import ask_editor, launch_companion, trace


def setup_tk():
    """Locate Tcl resources before importing the graphical interface."""
    # Windows virtual environments can miss the base interpreter's Tcl library.
    for name in ("tcl", "tk"):
        library = Path(sys.base_prefix) / "tcl" / (name + "8.6")
        if library.is_dir():
            os.environ[name.upper() + "_LIBRARY"] = str(library)


def companion(ready=None, view=None, ref=None):
    """Open the Merge companion.

    Args:
        ready: Optional path to touch when the window is ready.
        view: Optional draft or inspect action from a Merge menu.
        ref: Branch selected in Merge.
    """
    trace("Starting companion in " + os.getcwd())
    from sublime_mcp import merge_dashboard, server

    repo = server.git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    if view != "legacy" and merge_dashboard.available():
        if merge_dashboard.open_window(repo, ready, view, ref):
            return
        trace("Merge desktop renderer did not load. Starting native companion.")
    setup_tk()
    from sublime_mcp.merge_ui import Companion

    Companion(repo).start(ready, view, ref)


def editor_request():
    """Bind all chunks of one editor request to the active chat.

    Returns:
        Response text for the request read from standard input.
    """
    payload = json.loads(sys.stdin.buffer.read())
    profile = payload.pop("provider", {"name": "Codex"})
    with providers.use(profile):
        return ask_editor(**payload)


def main():
    """Dispatch requests from the installed Text and Merge launchers."""
    if sys.argv[1:2] == ["--preview-context"]:
        setup_tk()
        from sublime_mcp.privacy import preview

        preview()
    elif sys.argv[1:2] == ["--manager"]:
        from sublime_mcp import manager_dashboard

        profile = (
            json.loads(sys.stdin.buffer.read())
            if "--json" in sys.argv
            else providers.load()
        )
        if manager_dashboard.available():
            selected = manager_dashboard.open_window(profile)
        else:
            setup_tk()
            import tkinter as tk
            from sublime_mcp.manager import show

            root = tk.Tk()
            root.withdraw()
            try:
                selected = show(root, profile)
            finally:
                root.destroy()
        if "--json" in sys.argv:
            sys.stdout.buffer.write(json.dumps({"profile": selected}).encode("utf8"))
    elif sys.argv[1:2] in (["--list-local"], ["--list-models"], ["--save-provider"]):
        try:
            if sys.argv[1] == "--list-models":
                from sublime_mcp.manager import catalog

                result = {"models": catalog(json.loads(sys.stdin.buffer.read()))}
            elif sys.argv[1] == "--list-local":
                result = {"models": providers.ollama_models()}
            else:
                result = {
                    "profile": providers.save(json.loads(sys.stdin.buffer.read()))
                }
        except Exception as exc:
            result = {
                "error": (
                    "Ollama unavailable. Type a model ID below."
                    if sys.argv[1] == "--list-local"
                    else str(exc)
                )
            }
        sys.stdout.buffer.write(json.dumps(result).encode("utf8"))
    elif sys.argv[1:2] == ["--provider"]:
        setup_tk()
        from sublime_mcp.provider_ui import standalone

        if "--json" in sys.argv:
            current = json.loads(sys.stdin.buffer.read())
        else:
            current = providers.load()
        selected = standalone(current)
        if "--json" in sys.argv:
            sys.stdout.buffer.write(json.dumps(selected).encode("utf8"))
    elif sys.argv[1:2] == ["--review-mcp"]:
        from sublime_mcp.review_server import serve

        serve(sys.argv[2])
    elif sys.argv[1:2] == ["--ask-json"]:
        try:
            answer = editor_request()
            if not answer.strip():
                raise ValueError("Assistant returned an empty response.")
            result = {"ok": True, "text": answer}
        except Exception as error:
            result = {"ok": False, "text": str(error)}
        sys.stdout.buffer.write(json.dumps(result).encode("utf-8"))
    elif sys.argv[1:2] == ["--ask"]:
        try:
            answer = editor_request()
        except Exception as error:
            answer = "Codex error: " + str(error)
        sys.stdout.buffer.write(answer.encode("utf-8"))
    else:
        try:
            if sys.argv[1:2] == ["--launch"]:
                launch_companion(*sys.argv[2:])
            elif sys.argv[1:2] == ["--window"]:
                companion(Path(sys.argv[2]), *sys.argv[3:])
            else:
                companion()
        except Exception as exc:
            trace(repr(exc))
            if os.name == "nt":
                ctypes.windll.user32.MessageBoxW(
                    None, str(exc), "Codex startup error", 0x40010
                )
            raise
