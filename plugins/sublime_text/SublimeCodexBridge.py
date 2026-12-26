"""File-based adapter between the MCP server and Sublime Text."""

import glob
import json
import os
import time
from threading import Event

import sublime  # pylint: disable=import-error  # supplied by Sublime Text
import sublime_plugin  # pylint: disable=import-error  # supplied by Sublime Text

folder = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache"),
    "SublimeCodexBridge",
)
running = Event()


class CodexBufferReplaceCommand(sublime_plugin.TextCommand):
    """Apply an editor replacement within one undo operation."""

    def run(self, edit, start, end, text):
        """Replace the requested region in the active edit transaction.

        Args:
            edit: Sublime edit token for the current transaction.
            start: Inclusive character offset in the buffer.
            end: Exclusive character offset in the buffer.
            text: Replacement text for the requested buffer range.
        """
        self.view.replace(edit, sublime.Region(start, end), text)


def handle(q):
    """Dispatch a validated editor request on the Sublime main thread.

    Args:
        q: Request dictionary from the local bridge.

    Returns:
        Operation-specific response to send back through the bridge.

    Raises:
        ValueError: The request is unsupported or targets a stale or read-only buffer.
    """
    w = sublime.active_window()
    op = q["op"]
    if op == "list":
        return [
            {
                "window": x.id(),
                "folders": x.folders(),
                "project": x.project_file_name(),
                "views": [
                    {
                        "id": v.id(),
                        "path": v.file_name(),
                        "title": v.name(),
                        "active": v == x.active_view(),
                        "dirty": v.is_dirty(),
                    }
                    for v in x.views()
                ],
            }
            for x in sublime.windows()
        ]
    if op == "open":
        v = w.open_file(q["path"] + ":" + str(q["line"]), sublime.ENCODED_POSITION)
        return {"id": v.id()}
    v = (
        next(
            (v for x in sublime.windows() for v in x.views() if v.id() == q["view_id"]),
            None,
        )
        if q.get("view_id")
        else w.active_view()
    )
    if not v or not v.is_valid():
        raise ValueError("No matching editor view")
    if v.is_loading():
        raise ValueError("View still loading. Retry.")
    if op == "symbols":
        query = q["query"]
        return {
            "buffer": [
                {"name": name, "offset": r.begin(), "line": v.rowcol(r.begin())[0] + 1}
                for r, name in v.symbols()
                if query.lower() in name.lower()
            ][:200],
            "definitions": (
                v.window().lookup_symbol_in_index(query)[:100] if query else []
            ),
        }
    if op == "preview":
        review = v.window().new_file()
        review.set_scratch(True)
        review.set_name("MCP proposed changes")
        review.set_syntax_file("Packages/Diff/Diff.sublime-syntax")
        review.run_command("append", {"characters": q["diff"], "scroll_to_end": False})
        review.set_read_only(True)
        return {"id": review.id(), "source": v.id()}
    if op == "replace":
        if v.change_count() != q["revision"] or v.is_read_only():
            raise ValueError("Changed or read-only buffer. Read again.")
        if not 0 <= q["start"] <= q["end"] <= v.size():
            raise ValueError("Invalid range")
        v.run_command(
            "codex_buffer_replace",
            {"start": q["start"], "end": q["end"], "text": q["text"]},
        )
        return {"revision": v.change_count(), "dirty": v.is_dirty()}
    if op == "command":
        if q["command"] not in (
            "show_overlay",
            "select_all",
            "expand_selection",
            "reindent",
            "upper_case",
            "lower_case",
            "undo",
            "redo",
        ):
            raise ValueError("Unsupported editor command")
        if q["command"] == "show_overlay":
            v.window().run_command("show_overlay", {"overlay": "goto", "text": ":"})
        else:
            v.run_command(
                q["command"],
                {"to": "line"} if q["command"] == "expand_selection" else {},
            )
        return "Executed"
    if op != "read":
        raise ValueError("Unknown operation")
    start = q["start"]
    end = min(start + q["limit"], v.size())
    return {
        "id": v.id(),
        "path": v.file_name(),
        "revision": v.change_count(),
        "dirty": v.is_dirty(),
        "size": v.size(),
        "start": start,
        "end": end,
        "selections": [[r.begin(), r.end()] for r in v.sel()],
        "diagnostics": [
            {"key": k, "regions": [[r.begin(), r.end()] for r in v.get_regions(k)]}
            for k in ("exec", "lsp_error", "lsp_warning")
            if v.get_regions(k)
        ],
        "text": v.substr(sublime.Region(start, end)),
    }


def poll():
    """Process a bounded number of requests before yielding to the editor."""
    if not running.is_set():
        return
    try:
        for path in glob.glob(os.path.join(folder, "*.req"))[:10]:
            try:
                with open(path, encoding="utf8") as f:
                    q = json.load(f)
                os.remove(path)
                if time.time() > q["expires"]:
                    continue
                result = {"result": handle(q)}
            except Exception as e:
                result = {"error": str(e)}
            with open(path + ".tmp", "w", encoding="utf8") as f:
                json.dump(result, f)
            os.replace(path + ".tmp", path + ".out")
    finally:
        sublime.set_timeout(poll, 200)


def plugin_loaded():
    """Start polling after Sublime initializes the plugin."""
    running.set()
    poll()


def plugin_unloaded():
    """Stop scheduling work when the package unloads."""
    running.clear()
