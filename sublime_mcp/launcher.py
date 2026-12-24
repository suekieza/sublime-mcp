"""Route desktop, editor and review requests without starting Tk for CLI operations."""

import ctypes
import json
import os
import sys
from pathlib import Path

from sublime_mcp.assistant import ask_editor, launch_companion, trace


def companion(ready=None):
    """Locate Tcl resources before importing the graphical interface."""
    trace("Starting companion in " + os.getcwd())
    # Windows virtual environments can miss the base interpreter's Tcl library.
    for name in ("tcl", "tk"):
        library = Path(sys.base_prefix) / "tcl" / (name + "8.6")
        if library.is_dir():
            os.environ[name.upper() + "_LIBRARY"] = str(library)
    from sublime_mcp import server
    from sublime_mcp.merge_ui import Companion

    repo = server.git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    Companion(repo).start(ready)


def main():
    """Dispatch requests from the installed Text and Merge launchers."""
    if sys.argv[1:2] == ["--review-mcp"]:
        from sublime_mcp.assistant_mcp import serve

        serve(sys.argv[2])
    elif sys.argv[1:2] == ["--ask-json"]:
        try:
            answer = ask_editor(**json.loads(sys.stdin.buffer.read()))
            if not answer.strip():
                raise ValueError("Codex returned an empty response.")
            result = {"ok": True, "text": answer}
        except Exception as error:
            result = {"ok": False, "text": str(error)}
        sys.stdout.buffer.write(json.dumps(result).encode("utf-8"))
    elif "--ask" in sys.argv:
        try:
            answer = ask_editor(**json.loads(sys.stdin.buffer.read()))
        except Exception as error:
            answer = "Codex error: " + str(error)
        sys.stdout.buffer.write(answer.encode("utf-8"))
    else:
        try:
            if "--launch" in sys.argv:
                launch_companion()
            else:
                companion(Path(sys.argv[2]) if sys.argv[1:2] == ["--window"] else None)
        except Exception as exc:
            trace(repr(exc))
            if os.name == "nt":

                ctypes.windll.user32.MessageBoxW(
                    None, str(exc), "Codex startup error", 0x40010
                )
            raise
