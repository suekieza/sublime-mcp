"""Sublime Text plugin behavior without an interactive editor."""

import importlib.util
import json
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts import install_assistant as setup
from sublime_mcp import assistant, server


def plugin():
    """Load the plugin against lightweight substitutes for Sublime's Python modules."""
    stub = Mock(WindowCommand=object, TextCommand=object, EventListener=object)
    with patch.dict(sys.modules, sublime=Mock(), sublime_plugin=stub):
        spec = importlib.util.spec_from_file_location(
            "studio_test", setup.root / "plugins/sublime_text/StudioAssistant.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class ChatTests(unittest.TestCase):
    """Conversation, layout and upgrade behavior."""

    def test_split_preserves_editor_positions(self):
        """Keep existing group geometry when inserting chat panes."""
        original = {
            "cols": [0, 0.5, 1],
            "rows": [0, 0.5, 1],
            "cells": [[0, 0, 1, 2], [1, 0, 2, 1], [1, 1, 2, 2]],
        }
        split = plugin().split_layout(original)
        self.assertEqual(
            split["cells"],
            [[0, 0, 1, 3], [1, 0, 2, 1], [1, 1, 2, 3], [2, 0, 3, 2], [2, 2, 3, 3]],
        )
        self.assertEqual(original["rows"], [0, 0.5, 1])
        self.assertAlmostEqual(split["cols"][-2], 0.6)
        self.assertAlmostEqual(split["rows"][-2], 0.62)

    def test_submit_and_followup(self):
        """Include the previous reply without clearing a follow-up draft."""
        m = plugin()
        w = Mock()
        w.layout.return_value = {
            "cols": [0, 1],
            "rows": [0, 1],
            "cells": [[0, 0, 1, 1]],
        }
        pane = m.Chat(w, None)
        pane.repo, pane.context = "project", "file and selection"
        pane.session = {"messages": [], "busy": False, "draft": ""}
        pane.prompt = Mock()
        pane.render = Mock()
        m.panes[w.id()] = pane
        m.sublime.set_timeout_async.side_effect = lambda cb, delay: cb()
        m.sublime.set_timeout.side_effect = lambda cb, delay: cb()
        with (
            patch.object(m, "request", return_value="answer") as request,
            patch.object(m, "contents", return_value="first\nsecond"),
            patch.object(m, "replace") as replace,
        ):
            pane.submit()
            self.assertEqual(request.call_args.args[1]["question"], "first\nsecond")
            self.assertEqual(request.call_args.args[1]["context"], pane.context)
            pane.click("Review")
            self.assertIn("answer", request.call_args.args[1]["history"])
            replace.assert_called_once_with(pane.prompt, "\n")
            pane.click("Copy")
            m.sublime.set_clipboard.assert_called_once_with("answer")
            selected = {"name": "Ollama", "model": "example"}
            with (
                patch.object(m, "assistant_command", return_value=["python"]),
                patch.object(m.subprocess, "Popen") as proc,
            ):
                proc.return_value.communicate.return_value = (
                    json.dumps(selected).encode(),
                    None,
                )
                pane.click("Provider")
            self.assertEqual(pane.session["messages"], [])
            pane.submit()
            self.assertEqual(request.call_args.args[1]["provider"], selected)
            self.assertFalse(request.call_args.args[1]["history"])
            pane.click("New")
            self.assertEqual(pane.session["messages"], [])

    def test_upgrade_and_restore_original_keymap(self):
        """Restore the original key bindings during removal."""
        with tempfile.TemporaryDirectory() as d, patch.object(setup, "base", Path(d)):
            keymap = next(
                k
                for k in setup.files()
                if k.startswith(setup.text_app) and k.endswith("keymap")
            )
            path = setup.base / keymap
            path.parent.mkdir(parents=True)
            old = json.dumps(
                [{"command": "studio_assistant", "keys": ["ctrl+alt+space"]}], indent=2
            )
            path.write_text(old)
            setup.install(text_only=True)
            keys = json.loads(path.read_text())
            self.assertEqual(keys[1]["context"][0]["key"], "setting.studio_composer")
            self.assertFalse((setup.base / setup.merge_app).exists())
            setup.uninstall()
            self.assertEqual(path.read_text(), old)


class LinkParser(HTMLParser):
    """Inspect native control markup without executing links."""

    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        """Collect only real link destinations."""
        if tag == "a":
            self.links.append(dict(attrs).get("href"))


class ChatDesignTests(unittest.TestCase):
    """Verify the new UI exposes only valid state-specific actions."""

    def setUp(self):
        self.m = plugin()
        self.profile = {"name": "Ollama", "model": '<a href="Apply">fake</a>'}

    def controls(self, busy=False, choosing=False, edit=False, proposal=None):
        """Return the markup and its actual clickable links."""
        markup = self.m.composer_controls(
            self.profile,
            '<a href="Stop">file</a>',
            {"busy": busy, "choosing": choosing},
            edit,
            proposal,
        )
        parser = LinkParser()
        parser.feed(markup)
        return markup, set(parser.links)

    def test_idle_and_edit_controls(self):
        """Model and attachment strings cannot inject actions."""
        markup, links = self.controls()
        self.assertEqual(
            links,
            {
                "Provider",
                "New",
                "Copy",
                "Close",
                "Explain",
                "Review",
                "Refactor",
                "Mode",
                "Send",
            },
        )
        self.assertIn("&lt;a href=", markup)
        self.assertIn("Local endpoint · model may use cloud", markup)
        self.assertIn("Send ↗", markup)
        self.assertIn("Propose edits", self.controls(edit=True)[0])

    def test_busy_and_settings_controls(self):
        """Only stop/close are available while a request runs."""
        self.assertEqual(self.controls(busy=True)[1], {"Stop", "Close"})
        self.assertEqual(self.controls(choosing=True)[1], {"Close"})

    def test_proposal_controls(self):
        """Applying is offered only for the final reviewed batch."""
        proposal = Mock(index=1, accepted=["approved"], changes=[1, 2])
        proposal.pending.return_value = True
        proposal.name = "<unsafe>.py"
        proposal.summary = '<a href="Apply">fake</a>'
        markup, links = self.controls(proposal=proposal)
        self.assertEqual(links, {"Approve", "Skip", "Discard", "Close"})
        self.assertIn("1 approved · 0 skipped", markup)
        header = self.m.chat_header(proposal)
        self.assertIn("Change 2 of 2", header)
        self.assertIn("&lt;unsafe&gt;.py", header)
        parser = LinkParser()
        parser.feed(header)
        self.assertEqual(parser.links, [])
        proposal.pending.return_value = False
        self.assertEqual(
            self.controls(proposal=proposal)[1], {"Apply", "Discard", "Close"}
        )

    def test_provider_destination(self):
        """Never describe all local endpoints as guaranteed offline."""
        for profile, expected in (
            ({"name": "Codex"}, "Codex CLI · may use network"),
            ({"name": "OpenAI"}, "Remote API"),
            (
                {"name": "Compatible", "url": "http://127.0.0.1:1234/v1"},
                "Local endpoint · forwarding depends on server",
            ),
            (
                {"name": "Compatible", "url": "https://example.org/v1"},
                "Remote endpoint",
            ),
        ):
            self.assertEqual(self.m.provider_route(profile), expected)

    def test_composer_keeps_draft_without_anchor(self):
        """The blank first line is reserved for the native block phantom."""
        with patch.object(self.m, "contents", return_value="\nhello\nworld"):
            self.assertEqual(self.m.composer_text(Mock()), "hello\nworld")
        with patch.object(self.m, "contents", return_value="hello"):
            self.assertEqual(self.m.composer_text(Mock()), "hello")

    def test_render_updates_native_panes(self):
        """The native transcript remains selectable and controls are phantoms."""
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = self.m.Chat(window, None)
        pane.log, pane.prompt, pane.header, pane.controls = (Mock() for _ in range(4))
        pane.title = "example.py · Lines 5–9"
        pane.session = {"messages": [("Assistant", "Hello")], "busy": False}
        with patch.object(self.m, "replace") as write:
            pane.render()
        write.assert_called_once_with(pane.log, "\n## Assistant\n\nHello\n")
        pane.header.update.assert_called_once()
        pane.controls.update.assert_called_once()
        markup = self.m.sublime.Phantom.call_args.args[1]
        self.assertIn("example.py · Lines 5–9", markup)


class EditorContextTests(unittest.TestCase):
    """Scope editor data to the requested action."""

    def test_explain_uses_open_readme_without_git_tool(self):
        """Use the live README including its unsaved edits."""

        m = plugin()
        self.assertEqual(set(m.actions.values()), assistant.EDITOR_ACTIONS)
        path = str(setup.root / "README.md")
        text = Path(path).read_text(encoding="utf8") + "\nUnsaved line"
        tabs = [{"views": [{"id": 16, "path": path}]}]
        page = {
            "path": path,
            "revision": 1,
            "size": len(text),
            "start": 0,
            "end": len(text),
            "text": text,
        }

        def fake_cli(cmd, **opts):
            self.assertNotIn("-c", cmd)
            payload = json.loads(opts["input"].splitlines()[-1])
            self.assertIn(text, payload["context"])
            Path(cmd[cmd.index("-o") + 1]).write_text("Explained", encoding="utf8")
            return SimpleNamespace(returncode=0)

        with (
            patch.object(server, "editor_tabs", return_value=tabs),
            patch.object(server, "editor_read", return_value=page),
            patch.object(assistant.subprocess, "run", side_effect=fake_cli),
        ):
            answer = assistant.ask_editor(".", m.actions["Explain"], "", path)
            self.assertEqual(answer, "Explained")

    def test_selection_stays_scoped(self):
        """Never expand a selected passage to the entire document."""

        context = "README.md\nSelection starting at line 2:\nchosen"
        with (
            patch.object(assistant, "attached_buffer") as read,
            patch.object(assistant, "ask") as ask,
        ):
            assistant.ask_editor(".", plugin().actions["Review"], "", context)
            read.assert_not_called()
            self.assertEqual(ask.call_args.args[3], context)
            self.assertTrue(ask.call_args.kwargs["editor_only"])

    def test_ordinary_prompt_never_attaches_whole_file(self):
        """Ordinary chat must not implicitly read an open file."""

        with (
            patch.object(assistant, "attached_buffer") as read,
            patch.object(assistant, "ask"),
        ):
            assistant.ask_editor(".", "What is git?", "", str(setup.root / "README.md"))
            read.assert_not_called()

    def test_ambiguous_view(self):
        """Reject ambiguous paths shared by multiple views."""

        views = [{"id": i, "path": "same"} for i in (1, 2)]
        with patch.object(server, "editor_tabs", return_value=[{"views": views}]):
            self.assertRaises(ValueError, assistant.attached_buffer, "same")

    def test_changed_revision(self):
        """Abort when a buffer changes between pages."""

        pages = [
            {
                "path": "doc",
                "start": i,
                "end": i + 1,
                "size": 2,
                "revision": i,
                "text": "x",
            }
            for i in (0, 1)
        ]
        with (
            patch.object(
                server,
                "editor_tabs",
                return_value=[{"views": [{"id": 1, "path": "doc"}]}],
            ),
            patch.object(server, "editor_read", side_effect=pages),
        ):
            self.assertRaises(ValueError, assistant.attached_buffer, "doc")


class ReliabilityTests(unittest.TestCase):
    """Assistant failures, cancellation and history."""

    def test_status_and_output(self):
        """Separate CLI exit status from valid text that resembles an error."""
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
            proc.communicate.return_value = (
                b'{"ok":true,"text":"Codex error: quoted text"}',
                b"",
            )
            self.assertEqual(
                m.request(str(setup.root), {}, m.Job(5)), "Codex error: quoted text"
            )
            proc.communicate.return_value = (b'{"ok":false,"text":"expired"}', b"")
            with self.assertRaisesRegex(ValueError, "expired"):
                m.request(str(setup.root), {}, m.Job(5))
        self.assertRaises(ValueError, m.request, None, {}, m.Job(1))

    def test_timeout_and_reap(self):
        """Clean up the child process after a request times out."""
        m = plugin()
        job = m.Job(2)
        with (
            patch.object(m.subprocess, "Popen") as launch,
            patch.object(job, "terminate") as stop,
        ):
            proc = launch.return_value
            proc.communicate.side_effect = [
                m.subprocess.TimeoutExpired("assistant", 2),
                (b"", b""),
            ]
            with self.assertRaisesRegex(ValueError, "timed out"):
                m.request(str(setup.root), {}, job)
            stop.assert_called_once()
            self.assertEqual(proc.communicate.call_count, 2)

    def test_fresh_selection_and_cancel(self):
        """Refresh selections and ignore replies delivered after cancellation."""
        m = plugin()
        w = Mock()
        w.layout.return_value = {
            "cols": [0, 1],
            "rows": [0, 1],
            "cells": [[0, 0, 1, 1]],
        }
        view = Mock()
        view.window.return_value = w
        view.file_name.return_value = str(setup.root / "README.md")

        def region(a, b):
            r = Mock()
            r.empty.return_value = a == b
            r.begin.return_value, r.end.return_value = a, b
            return r

        m.sublime.Region.side_effect = slice
        view.rowcol.return_value = (0, 0)
        view.sel.return_value = [region(0, 0), region(1, 3), region(4, 6)]
        view.substr.side_effect = lambda r: "123456"[r]
        pane = m.Chat(w, view)
        pane.prompt = Mock()
        pane.render = Mock()
        m.panes[w.id()] = pane
        with (
            patch.object(m, "replace"),
            patch.object(m, "request", return_value="late") as req,
        ):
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
        """Preserve complete turns and resized columns."""
        m = plugin()
        messages = [
            ("You", "old"),
            ("Assistant", "x" * 300),
            ("You", "failed"),
            ("Error", "bad"),
            ("You", "new"),
            ("Assistant", "ok"),
        ]
        self.assertEqual(m.history_for(messages, 25), "You: new\nAssistant: ok")
        original = {
            "cols": [0, 0.5, 1],
            "rows": [0, 1],
            "cells": [[0, 0, 1, 1], [1, 0, 2, 1]],
        }
        split = m.split_layout(original)
        current = dict(split, cols=[0, 0.3, 0.75, 1])
        restored = m.restored_layout(original, split, current)
        self.assertAlmostEqual(restored["cols"][1], 0.4)
        self.assertIsNone(m.restored_layout(original, split, original))

    def test_editor_mode_and_unsaved_untitled_text(self):
        """Provide the current untitled buffer without enabling write tools."""

        m = plugin()

        def fake(cmd, **kwargs):
            self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")
            self.assertNotIn("-c", cmd)
            self.assertIn("fresh buffer", kwargs["input"])
            Path(cmd[cmd.index("-o") + 1]).write_text("ok", encoding="utf8")
            return Mock(returncode=0)

        with patch.object(assistant.subprocess, "run", side_effect=fake):
            self.assertEqual(
                assistant.ask_editor(
                    ".", m.actions["Explain"], "", "Untitled", "fresh buffer"
                ),
                "ok",
            )


class ApprovalTests(unittest.TestCase):
    """Approval decisions and revision checks."""

    def setUp(self):
        self.m = plugin()
        self.w = Mock()
        self.w.layout.return_value = {
            "cols": [0, 1],
            "rows": [0, 1],
            "cells": [[0, 0, 1, 1]],
        }
        self.text = "outside\nred\ngreen\nblue\noutside\n"
        self.view = Mock()
        self.view.window.return_value = self.w
        self.view.is_read_only.return_value = False
        self.view.file_name.return_value = str(setup.root / "example.txt")
        self.view.change_count.return_value = 12
        self.view.size.side_effect = lambda: len(self.text)
        self.view.rowcol.return_value = (1, 0)
        self.m.sublime.Region.side_effect = slice
        self.region = Mock()
        self.region.empty.return_value = False
        self.region.begin.return_value = 8
        self.region.end.return_value = 23
        self.view.sel.return_value = [self.region]

        def read(r):
            return self.text[8:23] if r is self.region else self.text[r]

        def write(_edit, r, new):
            self.text = self.text[: r.start] + new + self.text[r.stop :]

        self.view.substr.side_effect = read
        self.view.replace.side_effect = write
        self.pane = self.m.Chat(self.w, self.view)
        self.pane.render = Mock()
        self.pane.prompt = Mock()
        self.m.panes[self.w.id()] = self.pane
        self.m.sublime.set_timeout_async.side_effect = lambda cb, delay: cb()
        self.m.sublime.set_timeout.side_effect = lambda cb, delay: cb()
        with patch.object(self.m, "replace"):
            self.pane.attach(self.view)
        self.command = self.m.StudioApplyApprovedCommand()
        self.command.view = self.view
        self.view.run_command.side_effect = lambda cmd: self.command.run(None)
        self.m.sublime.ok_cancel_dialog.return_value = True

    def propose(self):
        """Prepare three proposed changes inside one selection."""
        self.assertFalse(self.pane.edit_mode)
        self.pane.click("Mode")
        response = json.dumps(
            {
                "summary": "change colors",
                "edits": [
                    {"old": "blue", "new": "black"},
                    {"old": "green", "new": "pink"},
                    {"old": "red", "new": "yellow"},
                ],
            }
        )
        with patch.object(self.m, "request", return_value=response) as request:
            self.pane.click("Refactor")
            payload = request.call_args.args[1]
            self.assertTrue(payload["propose"])
            self.assertEqual(payload["buffer_text"], "red\ngreen\nblue\n")
        self.assertIsNotNone(self.pane.proposal)

    def test_partial_approval_requires_confirmation(self):
        """Only apply confirmed replacements in one editor transaction."""
        self.propose()
        self.pane.click("Apply")
        self.assertIn("+yellow", self.pane.proposal.preview())
        self.pane.click("Approve")
        self.pane.click("Skip")
        self.pane.click("Approve")
        self.assertNotIn("pink", self.pane.proposal.preview())
        self.command.run(None)
        self.view.replace.assert_not_called()
        self.m.sublime.ok_cancel_dialog.return_value = False
        self.pane.click("Apply")
        self.view.replace.assert_not_called()
        self.m.sublime.ok_cancel_dialog.return_value = True
        self.pane.click("Apply")
        self.assertEqual(self.text, "outside\nyellow\ngreen\nblack\noutside\n")
        self.view.run_command.assert_called_once_with("studio_apply_approved")
        self.command.run(None)
        self.assertEqual(self.view.replace.call_count, 2)
        self.assertIsNone(self.pane.proposal)

    def test_discard(self):
        """Discarding a proposal also discards previously accepted changes."""
        self.propose()
        self.pane.click("Approve")
        self.pane.click("Discard")
        self.assertIsNone(self.pane.proposal)
        self.view.replace.assert_not_called()

    def test_stale_during_confirmation(self):
        """A final revision check protects edits made during confirmation."""
        self.propose()
        for _ in range(3):
            self.pane.click("Approve")

        def change(*_args):
            self.view.change_count.return_value = 13
            return True

        self.m.sublime.ok_cancel_dialog.side_effect = change
        self.pane.click("Apply")
        self.view.replace.assert_not_called()

    def test_read_only_ignores_proposal(self):
        """Never accept an edit payload in read-only mode."""
        with patch.object(self.m, "request", return_value='{"edits":[]}') as request:
            self.pane.click("Refactor")
            self.assertNotIn("propose", request.call_args.args[1])
        self.assertIsNone(self.pane.proposal)
        self.view.replace.assert_not_called()

    def test_unsafe_replacements_rejected(self):
        """Reject ambiguous matches, overlapping replacements and external paths."""
        for edits in (
            [{"old": "a", "new": "b"}],
            [{"old": "unknown", "new": "b"}],
            [{"old": "abc", "new": "1"}, {"old": "bc", "new": "2"}],
            [{"old": "abc", "new": "1", "path": "other"}],
            [{"old": "", "new": "2"}],
        ):
            with self.assertRaises(ValueError):
                self.m.parse_edits("abcaa", json.dumps({"summary": "", "edits": edits}))

    def test_cli_remains_read_only(self):
        """Generate proposals with a strict schema in the read-only sandbox."""

        def fake(cmd, **_kwargs):
            self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")
            self.assertNotIn("-c", cmd)
            schema = Path(cmd[cmd.index("--output-schema") + 1])
            self.assertEqual(
                json.loads(schema.read_text(encoding="utf8")), assistant.EDIT_SCHEMA
            )
            Path(cmd[cmd.index("-o") + 1]).write_text(
                '{"summary":"ok","edits":[]}', encoding="utf8"
            )
            return Mock(returncode=0)

        with patch.object(assistant.subprocess, "run", side_effect=fake):
            answer = assistant.ask_editor(
                ".", "simplify", "", "file", "example", propose=True
            )
            self.assertEqual(json.loads(answer)["edits"], [])
