from pathlib import Path
import importlib.util
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from scripts import install_assistant as setup


def plugin():
    stub = Mock(WindowCommand=object, TextCommand=object, EventListener=object)
    with patch.dict(sys.modules, sublime=Mock(), sublime_plugin=stub):
        spec = importlib.util.spec_from_file_location("studio_test", setup.root / "plugins/sublime_text/StudioAssistant.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class ChatTests(unittest.TestCase):
    def test_split_preserves_editor_positions(self):
        original = dict(cols=[0, .5, 1], rows=[0, .5, 1],
                        cells=[[0,0,1,2], [1,0,2,1], [1,1,2,2]])
        split = plugin().split_layout(original)
        self.assertEqual(split["cells"], [[0,0,1,3], [1,0,2,1], [1,1,2,3],
                                         [2,0,3,2], [2,2,3,3]])
        self.assertEqual(original["rows"], [0, .5, 1])

    def test_submit_and_followup(self):
        m = plugin()
        w = Mock()
        w.layout.return_value = dict(cols=[0,1], rows=[0,1], cells=[[0,0,1,1]])
        pane = m.Chat(w, None)
        pane.repo, pane.context = "project", "file and selection"
        pane.session = dict(messages=[], busy=False, draft="")
        pane.prompt = Mock()
        pane.render = Mock()
        m.panes[w.id()] = pane
        m.sublime.set_timeout_async.side_effect = lambda cb, delay: cb()
        m.sublime.set_timeout.side_effect = lambda cb, delay: cb()
        with patch.object(m, "request", return_value="answer") as request, patch.object(
                m, "contents", return_value="first\nsecond"), patch.object(m, "replace") as replace:
            pane.submit()
            self.assertEqual(request.call_args.args[1]["question"], "first\nsecond")
            self.assertEqual(request.call_args.args[1]["context"], pane.context)
            pane.click("Review")
            self.assertIn("answer", request.call_args.args[1]["history"])
            replace.assert_called_once_with(pane.prompt, "")
            pane.click("Copy")
            m.sublime.set_clipboard.assert_called_once_with("answer")
            pane.click("New")
            self.assertEqual(pane.session["messages"], [])

    def test_upgrade_and_restore_original_keymap(self):
        with tempfile.TemporaryDirectory() as d, patch.object(setup, "base", Path(d)):
            keymap = next(k for k in setup.files() if k.startswith(setup.text_app) and k.endswith("keymap"))
            path = setup.base / keymap
            path.parent.mkdir(parents=True)
            old = json.dumps([dict(command="studio_assistant", keys=["ctrl+alt+space"])], indent=2)
            path.write_text(old)
            setup.install(text_only=True)
            keys = json.loads(path.read_text())
            self.assertEqual(keys[1]["context"][0]["key"], "setting.studio_composer")
            self.assertFalse((setup.base / setup.merge_app).exists())
            setup.uninstall()
            self.assertEqual(path.read_text(), old)

class EditorContextTests(unittest.TestCase):
    def test_explain_uses_open_readme_without_git_tool(self):
        from sublime_mcp import assistant, server
        from types import SimpleNamespace
        m = plugin()
        self.assertEqual(set(m.actions.values()), assistant.EDITOR_ACTIONS)
        path = str(setup.root / "README.md")
        text = Path(path).read_text(encoding="utf8") + "\nUnsaved line"
        tabs = [{"views": [{"id": 16, "path": path}]}]
        page = dict(path=path, revision=1, size=len(text), start=0, end=len(text), text=text)

        def fake_cli(cmd, **opts):
            self.assertNotIn("-c", cmd)
            payload = json.loads(opts["input"].splitlines()[-1])
            self.assertIn(text, payload["context"])
            Path(cmd[cmd.index("-o") + 1]).write_text("Explained")
            return SimpleNamespace(returncode=0)

        with patch.object(server, "editor_tabs", return_value=tabs), patch.object(
                server, "editor_read", return_value=page), patch.object(
                assistant.subprocess, "run", side_effect=fake_cli):
            answer = assistant.ask_editor(".", m.actions["Explain"], "", path)
            self.assertEqual(answer, "Explained")

    def test_selection_stays_scoped(self):
        from sublime_mcp import assistant
        context = "README.md\nSelection starting at line 2:\nchosen"
        with patch.object(assistant, "attached_buffer") as read, patch.object(assistant, "ask") as ask:
            assistant.ask_editor(".", plugin().actions["Review"], "", context)
            read.assert_not_called()
            self.assertEqual(ask.call_args.args[3], context)
            self.assertTrue(ask.call_args.kwargs["editor_only"])

    def test_ordinary_prompt_never_attaches_whole_file(self):
        from sublime_mcp import assistant
        with patch.object(assistant, "attached_buffer") as read, patch.object(assistant, "ask"):
            assistant.ask_editor(".", "What is git?", "", str(setup.root / "README.md"))
            read.assert_not_called()

    def test_ambiguous_view(self):
        from sublime_mcp import assistant, server
        views = [{"id": i, "path": "same"} for i in (1, 2)]
        with patch.object(server, "editor_tabs", return_value=[{"views": views}]):
            self.assertRaises(ValueError, assistant.attached_buffer, "same")

    def test_changed_revision(self):
        from sublime_mcp import assistant, server
        pages = [dict(path="doc", start=i, end=i+1, size=2, revision=i, text="x") for i in (0, 1)]
        with patch.object(server, "editor_tabs", return_value=[{"views": [{"id": 1, "path": "doc"}]}]), patch.object(
                server, "editor_read", side_effect=pages):
            self.assertRaises(ValueError, assistant.attached_buffer, "doc")

class ReliabilityTests(unittest.TestCase):
    def test_status_and_output(self):
        m = plugin()
        with patch.object(m.subprocess, "Popen") as launch:
            proc = launch.return_value
            proc.returncode = 1
            proc.communicate.return_value = (b"misleading answer", b"login failed")
            with self.assertRaisesRegex(ValueError, "login failed"):
                m.request(str(setup.root), {}, m.Job(5))
            proc.returncode = 0
            proc.communicate.return_value = (b"   ", b"")
            self.assertRaises(ValueError, m.request, str(setup.root), {}, m.Job(5))
            proc.communicate.return_value = (b'{"ok":true,"text":"Codex error: quoted text"}', b"")
            self.assertEqual(m.request(str(setup.root), {}, m.Job(5)), "Codex error: quoted text")
            proc.communicate.return_value = (b'{"ok":false,"text":"expired"}', b"")
            with self.assertRaisesRegex(ValueError, "expired"):
                m.request(str(setup.root), {}, m.Job(5))
        self.assertRaises(ValueError, m.request, None, {}, m.Job(1))

    def test_timeout_and_reap(self):
        m = plugin()
        job = m.Job(2)
        with patch.object(m.subprocess, "Popen") as launch, patch.object(job, "terminate") as stop:
            proc = launch.return_value
            proc.communicate.side_effect = [m.subprocess.TimeoutExpired("assistant", 2), (b"", b"")]
            with self.assertRaisesRegex(ValueError, "timed out"):
                m.request(str(setup.root), {}, job)
            stop.assert_called_once()
            self.assertEqual(proc.communicate.call_count, 2)

    def test_fresh_selection_and_cancel(self):
        m = plugin()
        w = Mock()
        w.layout.return_value = dict(cols=[0,1], rows=[0,1], cells=[[0,0,1,1]])
        view = Mock()
        view.window.return_value = w
        view.file_name.return_value = str(setup.root / "README.md")
        def region(a,b):
            r = Mock()
            r.empty.return_value = a == b
            r.begin.return_value, r.end.return_value = a, b
            return r
        m.sublime.Region.side_effect = slice
        view.rowcol.return_value = (0,0)
        view.sel.return_value = [region(0,0), region(1,3), region(4,6)]
        view.substr.side_effect = lambda r: "123456"[r]
        pane = m.Chat(w, view)
        pane.prompt = Mock()
        pane.render = Mock()
        m.panes[w.id()] = pane
        with patch.object(m, "replace"), patch.object(m, "request", return_value="late") as req:
            pane.attach(view)
            view.substr.side_effect = lambda r: "abcdef"[r]
            pane.click("Explain")
            worker = m.sublime.set_timeout_async.call_args.args[0]
            worker()
            payload = req.call_args.args[1]
            self.assertIn("bc", payload["context"])
            self.assertIn("ef", payload["context"])
            self.assertNotIn("buffer_text", payload)
            pane.click("Stop")
            m.sublime.set_timeout.call_args.args[0]()
            self.assertFalse(pane.session["busy"])
            self.assertEqual(pane.session["messages"][-1][0], "Error")
            view.sel.return_value = []
            pane.click("Review")
            self.assertFalse(pane.session["busy"])

    def test_history_and_resize(self):
        m = plugin()
        messages = [("You","old"), ("Assistant","x"*300), ("You","failed"),
                    ("Error","bad"), ("You","new"), ("Assistant","ok")]
        self.assertEqual(m.history_for(messages, 25), "You: new\nAssistant: ok")
        original = dict(cols=[0,.5,1],rows=[0,1],cells=[[0,0,1,1],[1,0,2,1]])
        split = m.split_layout(original)
        current = dict(split, cols=[0,.3,.75,1])
        restored = m.restored_layout(original, split, current)
        self.assertAlmostEqual(restored["cols"][1],.4)
        self.assertIsNone(m.restored_layout(original, split, original))

    def test_editor_mode_and_unsaved_untitled_text(self):
        from sublime_mcp import assistant
        m = plugin()
        def fake(cmd, **kwargs):
            self.assertEqual(cmd[cmd.index("--sandbox")+1], "read-only")
            self.assertNotIn("-c", cmd)
            self.assertIn("fresh buffer", kwargs["input"])
            Path(cmd[cmd.index("-o")+1]).write_text("ok")
            return Mock(returncode=0)
        with patch.object(assistant.subprocess, "run", side_effect=fake):
            self.assertEqual(assistant.ask_editor(".", m.actions["Explain"], "", "Untitled", "fresh buffer"), "ok")
