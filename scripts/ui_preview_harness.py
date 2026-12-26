"""Disposable VM-only test harness for capturing real Sublime Text rendering."""
import importlib
import json
import os
import traceback

import sublime
import sublime_plugin


def capture_path(name):
    return os.path.join(os.environ["UI_CAPTURE_DIR"], name)


def record(name, content):
    with open(capture_path(name), "w", encoding="utf8") as stream:
        stream.write(content)


def studio():
    return importlib.import_module("StudioAssistant.StudioAssistant")


def plugin_loaded():
    sublime.set_timeout(lambda: start(0), 1000)


def start(attempt):
    try:
        window = sublime.active_window()
        source = None
        if window:
            for view in window.views():
                if view.file_name() == os.environ["UI_CAPTURE_SOURCE"] and not view.is_loading():
                    source = view
                    break
        if not source:
            if attempt == 0 and window:
                window.open_file(os.environ["UI_CAPTURE_SOURCE"])
            if attempt >= 30:
                raise RuntimeError("Source file did not load")
            sublime.set_timeout(lambda: start(attempt + 1), 500)
            return
        window.focus_view(source)
        source.sel().clear()
        source.sel().add(sublime.Region(source.text_point(10, 0), source.size()))
        source.show(source.text_point(10, 0))
        # Execute in the same plugin host as StudioAssistant and catch the
        # native command's error directly instead of losing it in the console.
        module = studio()
        module.StudioAssistantCommand(window).run()
        pane = module.panes[window.id()]
        pane.session["provider"] = {"name": "Ollama", "model": "qwen3:4b"}
        pane.session["messages"] = [
            ("You", "Review this function. How could I simplify it?"),
            ("Assistant", "The function writes UTF-8 text and reports errors.\n\n"
             "Use pathlib.Path.write_text() to replace the manual file handle. "
             "Keep the try/except so failures still return False.\n\n"
             "In Edit with approval mode, I can propose this change for review."),
        ]
        studio().replace(pane.prompt, "\nRefactor this function to use pathlib.")
        window.run_command("toggle_minimap")
        pane.render()
        pane.log.show(0)
        pane.prompt.show(0)
        assert pane.log.is_read_only() and pane.prompt.settings().get("studio_composer")
        assert len(window.layout()["cells"]) == 3
        record("chat.ready", "Native chat views created and rendered")
    except Exception:
        record("harness-error.log", traceback.format_exc())


class PreviewHarnessCommand(sublime_plugin.WindowCommand):
    def run(self, state):
        try:
            module = studio()
            pane = module.panes[self.window.id()]
            if state == "review":
                pane.click("Mode")
                assert pane.edit_mode
                proposal = module.Proposal(pane.source)
                proposal.load(json.dumps({"summary": "Use pathlib to simplify writing, while keeping error handling.",
                    "edits": [
                        {"old": '        with open(file_path, "w", encoding="utf-8") as handle:\n            handle.write(new_content)',
                         "new": '        Path(file_path).write_text(new_content, encoding="utf-8")'},
                        {"old": '        print("Failed to write: {}".format(exc))',
                         "new": '        print("Could not write {}: {}".format(file_path, exc))'}
                    ]}))
                pane.proposal = proposal
                pane.render()
                assert proposal.pending() and proposal.valid(self.window)
            elif state == "final":
                before = module.contents(pane.source)
                pane.click("Approve")
                pane.click("Skip")
                assert not pane.proposal.pending()
                assert len(pane.proposal.accepted) == 1
                assert module.contents(pane.source) == before
            else:
                raise ValueError("Unknown capture state")
            pane.log.show(0)
            pane.prompt.show(0)
            record(state + ".ready", "Rendered in real Sublime Text; source unchanged")
        except Exception:
            record("harness-error.log", traceback.format_exc())
