"""Sublime Text plugin behavior without an interactive editor."""

import importlib.util
import json
import subprocess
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
    """Load the plugin against lightweight substitutes for Sublime's Python modules.

    Returns:
        Plugin module bound to mock Sublime APIs.
    """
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
            [
                [0, 0, 1, 4],
                [1, 0, 2, 2],
                [1, 2, 2, 4],
                [2, 0, 3, 1],
                [2, 1, 3, 3],
                [2, 3, 3, 4],
            ],
        )
        self.assertEqual(original["rows"], [0, 0.5, 1])
        self.assertAlmostEqual(split["cols"][-2], 0.6)
        self.assertEqual(split["rows"], [0, 0.31, 0.5, 0.69, 1])

    def test_toolbar_has_its_own_group(self):
        """Scrolling the conversation cannot move the controls."""
        m = plugin()
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        toolbar, log, prompt = Mock(), Mock(), Mock()
        window.new_file.side_effect = [toolbar, log, prompt]
        pane = m.Chat(window, None)
        with patch.object(pane, "attach"):
            pane.open()
        self.assertEqual(pane.views, [toolbar, log, prompt])
        prompt.settings().set.assert_any_call("spell_check", True)
        self.assertEqual(
            [call.args for call in window.set_view_index.call_args_list],
            [(toolbar, 1, 0), (log, 2, 0), (prompt, 3, 0)],
        )
        self.assertEqual(
            m.sublime.PhantomSet.call_args_list[0].args, (toolbar, "studio_header")
        )
        toolbar.set_read_only.assert_called_once_with(True)

    def test_history_includes_current_chat_before_new(self):
        """Show live messages without moving them into the archive."""
        m = plugin()
        turns = [("You", "hello"), ("Assistant", "reply")]
        session = {"messages": turns, "archive": [("Earlier", [("You", "old")])]}
        rows = m.history_messages(session)
        self.assertIn("Current", rows[0][0])
        self.assertEqual(rows[1:3], turns)
        self.assertEqual(rows[-1], ("You", "old"))
        self.assertEqual(
            m.history_for(session["messages"]), "You: hello\nAssistant: reply"
        )

    def test_history_is_opt_in_and_survives_reload(self):
        """Persist sent turns only and keep old context out of new requests."""
        m = plugin()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "chats.json"
            session = {
                "history_file": str(path),
                "messages": [("You", "sent")],
                "archive": [
                    ("Chat 1 · Test", [("You", "old"), ("Unsent draft", "secret")])
                ],
                "draft": "secret",
                "chat_number": 2,
            }
            m.save_history(session)
            self.assertFalse(path.exists())
            m.save_history(session, enable=True)
            session["messages"].append(("Assistant", "response"))
            m.save_history(session)
            self.assertEqual(len(m.read_history(path)), 2)
            self.assertNotIn("secret", path.read_text(encoding="utf8"))
            self.assertEqual(
                sum(text == "sent" for _, text in m.history_messages(session)), 1
            )
            fresh = {"messages": [], "local_history": True, "history_file": str(path)}
            rows = plugin().history_messages(fresh)
            self.assertEqual(
                [text for _, text in rows if text], ["sent", "response", "old"]
            )
            self.assertEqual(m.history_for(fresh["messages"]), "")
            window = Mock()
            window.layout.return_value = dict(
                cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
            )
            pane = m.Chat(window, None)
            pane.session = fresh
            pane.render = Mock()
            m.sublime.ok_cancel_dialog.return_value = True
            pane.toggle_history()
            self.assertFalse(path.exists())
            self.assertFalse(fresh["local_history"])

    def test_new_chat_from_empty_and_history(self):
        """Show a new number on every click without archiving empty conversations."""
        m = plugin()
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = m.Chat(window, None)
        pane.log, pane.prompt, pane.header, pane.controls = (Mock() for _ in range(4))
        pane.session = {"messages": [], "busy": False, "draft": ""}
        pane.prompt.substr.return_value = "\n"
        with patch.object(m, "replace") as write:
            pane.click("New")
            self.assertIn("## Chat 2", write.call_args.args[1])
            self.assertIn("Chat 2", m.sublime.Phantom.call_args_list[0].args[1])
            self.assertNotIn("archive", pane.session)
            pane.click("History")
            pane.click("New")
            self.assertFalse(pane.history)
            self.assertIn("## Chat 3", write.call_args.args[1])
            window.focus_view.assert_called_with(pane.prompt)

    def test_new_chat_archives_draft_and_resets_context(self):
        """Retain unsent text in history and isolate the next provider request."""
        m = plugin()
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = m.Chat(window, Mock())
        pane.prompt = Mock()
        pane.prompt.substr.return_value = "\nunfinished"
        pane.render = Mock()
        profile = {"name": "Ollama", "model": "local"}
        pane.session = {
            "messages": [("You", "prior"), ("Assistant", "answer")],
            "draft": "old",
            "provider": profile,
            "busy": False,
        }
        with patch.object(m, "replace") as write:
            pane.click("New")
            write.assert_called_once_with(pane.prompt, "\n")
        label, turns = pane.session["archive"][0]
        self.assertEqual(label, "Chat 1 · Ollama local")
        self.assertEqual(turns[-1], ("Unsent draft", "unfinished"))
        self.assertEqual(pane.session["draft"], "")
        payload, _ = pane._prepare_request("fresh", None)
        self.assertEqual(payload["history"], "")
        self.assertEqual(payload["provider"], profile)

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
                patch.object(m.subprocess, "check_output") as proc,
            ):
                proc.side_effect = [
                    json.dumps({"models": ["example"]}).encode(),
                    json.dumps({"profile": selected}).encode(),
                ]
                pane.click("Provider")
                proc.assert_not_called()
                pane.click("Ollama")
                pane.click("pick0")
                self.assertEqual(proc.call_args.args[0][-1], "--save-provider")
                replace.assert_called_with(pane.prompt, "\nfirst\nsecond")
                self.assertTrue(pane.session["archive"])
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
        """Initialize the HTML parser and collected link targets."""
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        """Collect only real link destinations.

        Args:
            tag: HTML element name.
            attrs: Attribute pairs reported by the HTML parser.
        """
        if tag == "a":
            self.links.append(dict(attrs).get("href"))


class ChatDesignTests(unittest.TestCase):
    """Verify the new UI exposes only valid state-specific actions."""

    def setUp(self):
        """Load the plugin and a profile containing untrusted markup."""
        self.m = plugin()
        self.profile = {"name": "Ollama", "model": '<a href="Apply">fake</a>'}

    def controls(self, busy=False, choosing=False, edit=False, proposal=None):
        """Return the markup and its actual clickable links.

        Args:
            busy: Whether a model request is running.
            choosing: Whether provider configuration is in progress.
            edit: Sublime edit token for the current transaction.
            proposal: Pending edit review, or None for ordinary chat.

        Returns:
            Rendered markup and the set of clickable action names.
        """
        markup = self.m.composer_controls(
            self.profile,
            '<a href="Stop">file</a>',
            {"busy": busy, "choosing": choosing},
            "Mode" if edit else "Read",
            proposal,
        )
        if not (busy or choosing or proposal):
            markup += self.m.send_controls(edit)
            markup += self.m.chat_toolbar(
                self.profile, '<a href="Stop">file</a>', False, False
            )
        parser = LinkParser()
        parser.feed(markup)
        return markup, set(parser.links)

    def test_button_row_clearance(self):
        """Keep explicit gaps between links and before the next text block."""
        row = self.m.ui_row(
            self.m.ui_button("New", "New") + self.m.ui_button("Close", "×")
        )
        self.assertIn("</a></span>&nbsp;&nbsp; <span", row)
        self.assertIn("</a></span></div>", row)
        self.assertIn(".studio-slot { white-space: nowrap; }", self.m.CHAT_STYLE)
        self.assertIn(".studio-actions { line-height: 2.15rem;", self.m.CHAT_STYLE)
        self.assertIn(
            ".studio-clearance { font-size: 0.8rem; line-height: 0.85rem;",
            self.m.CHAT_STYLE,
        )
        self.assertTrue(row.endswith('<div class="studio-clearance">&nbsp;</div>'))
        self.assertNotIn("studio-clearance", self.m.ui_row("Context"))

    def test_picker_and_mode_row_spacing(self):
        """Each control group reserves its own baseline and trailing space."""
        pane = Mock()
        pane.menu = dict(field="Provider", profile=self.profile, hint="")
        picker = self.m.Chat.picker_markup(pane)
        self.assertNotIn("<br>", picker)
        self.assertEqual(picker.count('class="studio-clearance"'), 2)
        for mode in self.m.MODES:
            markup = self.m.composer_controls(
                self.profile, "file", {"busy": False}, mode, None
            )
            self.assertEqual(
                markup.count('class="studio-clearance"'), 3 if mode == "Mode" else 2
            )
            self.assertEqual(markup.count("</a></span>&nbsp;&nbsp; <span"), 5)

    def test_mode_toggles(self):
        """Every mode is clickable, exclusive, and can return to read-only."""
        m = self.m
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = m.Chat(window, None)
        pane.session = {"busy": False}
        pane.render = Mock()
        for action in ("Read", "Plan", "Mode", "Agent", "Plan", "Read", "Mode"):
            pane.click(action)
            self.assertEqual(pane.mode, action)
            markup = m.composer_controls(
                self.profile, "file", pane.session, pane.mode, None
            )
            self.assertEqual(markup.count("●"), 1)
            self.assertEqual(markup.count("○"), 3)
            self.assertEqual(markup.count('class="studio-btn studio-toggle'), 4)
            for key, label in m.MODES.items():
                indicator = "●" if key == action else "○"
                self.assertIn(f'href="{key}">{indicator}\u00a0{label}</a>', markup)
            self.assertEqual('href="Scope"' in markup, action == "Mode")
            self.assertEqual("@git:status" in markup, action == "Agent")
        for action in ("Mode", "Plan", "Agent"):
            if pane.mode != action:
                pane.click(action)
            pane.click(action)
            self.assertEqual(pane.mode, "Read")
            self.assertFalse(pane.edit_mode or pane.planning or pane.agent_mode)

    def test_idle_and_edit_controls(self):
        """Model and attachment strings cannot inject actions."""
        markup, links = self.controls()
        self.assertEqual(
            links,
            {
                "Provider",
                "Manager",
                "Model",
                "Chat",
                "History",
                "New",
                "Copy",
                "Close",
                "Explain",
                "Review",
                "Refactor",
                "Read",
                "Mode",
                "Plan",
                "Agent",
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
        proposal = Mock(
            index=1, accepted=["approved"], approved_count=1, changes=[1, 2]
        )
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

    def test_cancel_model_keeps_draft_and_history(self):
        """Verify that cancelling model selection restores the draft and conversation."""
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = self.m.Chat(window, None)
        pane.prompt = Mock()
        pane.render = Mock()
        pane.session = {"messages": [("You", "Hello")], "busy": False}
        with (
            patch.object(self.m, "contents", return_value="\ndraft"),
            patch.object(self.m, "replace") as write,
        ):
            pane.click("Model")
            self.assertIn("CLI default", pane.picker_markup())
            pane.click("Cancel")
            write.assert_called_with(pane.prompt, "\ndraft")
            self.assertEqual(pane.session["messages"], [("You", "Hello")])

    def test_footer_hint_only_appears_for_empty_input(self):
        """Check that typing hides the placeholder while keeping the send button."""
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = self.m.Chat(window, None)
        pane.prompt, pane.footer = Mock(), Mock()
        pane.session = {"busy": False}
        pane.prompt.size.return_value = 1
        with patch.object(self.m, "composer_text", return_value=""):
            pane.refresh_footer()
        self.assertEqual(len(pane.footer.update.call_args.args[0]), 2)
        pane.prompt.size.return_value = 8
        pane.refresh_footer()
        self.assertEqual(len(pane.footer.update.call_args.args[0]), 1)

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
        write.assert_called_once_with(pane.log, "## Assistant\n\nHello\n")
        pane.header.update.assert_called_once()
        pane.controls.update.assert_called_once()
        markup = self.m.sublime.Phantom.call_args_list[0].args[1]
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
            """Simulate the Codex CLI writing its answer to the requested output file.

            Args:
                cmd: Command and arguments passed to the simulated process.
                **opts: Subprocess options supplied by the caller.

            Returns:
                Successful simulated CLI exit status.
            """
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
            """Construct a mock selection with the specified endpoints.

            Args:
                a: First selection endpoint.
                b: Second selection endpoint.

            Returns:
                Mock region representing the selected range.
            """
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
            """Simulate a successful CLI response without starting a process.

            Args:
                cmd: Command and arguments passed to the simulated process.
                **kwargs: Options supplied to the simulated subprocess.

            Returns:
                Successful simulated process result.
            """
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
        """Build an editable mock view and a pending proposal for review."""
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
            """Read the selected region or full contents of the simulated buffer.

            Args:
                r: Region in the simulated buffer.

            Returns:
                Selected text or the complete simulated source.
            """
            return self.text[8:23] if r is self.region else self.text[r]

        def write(_edit, r, new):
            """Apply an approved replacement to the simulated buffer.

            Args:
                _edit: Unused edit token from the mock editor.
                r: Range to replace in the mock buffer.
                new: Replacement text for the simulated buffer.
            """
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

    def test_scope_confirmation_keeps_draft(self):
        """Declining broader access must not submit even a single file."""
        question = "update all docstrings in this whole repo"
        self.pane.prompt.substr.return_value = question
        self.m.sublime.ok_cancel_dialog.return_value = False
        with (
            patch.object(self.m, "replace") as replace,
            patch.object(self.m, "request") as request,
            patch.object(self.m, "source_files", return_value=["example.py"]) as files,
        ):
            self.pane.submit()
            self.assertFalse(self.pane.edit_mode)
            files.assert_not_called()
            self.pane.click("Mode")
            self.pane.submit()
            files.assert_called_once()
            replace.assert_not_called()
            request.assert_not_called()
            self.assertFalse(self.pane.session["busy"])
            self.assertIsNone(self.pane.proposal)

    def test_scope_resolution(self):
        """Explicit settings and local wording constrain automatic discovery."""
        self.assertEqual(
            self.m.edit_scope("all docstrings in this file", "Auto"), "Auto"
        )
        self.assertEqual(
            self.m.edit_scope("all docstrings in this folder", "Auto"), "Folder"
        )
        self.assertEqual(
            self.m.edit_scope("entire repository", "Selection"), "Selection"
        )

    def test_repository_docstrings(self):
        """Exercise discovery, live input, file approval and stale revision checks."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / "pkg").mkdir()
        for name in ("a.py", "pkg/b.py", "pkg/c.py", "readme.md", "private.py"):
            (root / name).write_text("original = 1\\n", encoding="utf8")
        subprocess.run(
            ["git", "-C", str(root), "add", "a.py", "pkg", "readme.md"], check=True
        )
        self.view.file_name.return_value = str(root / "a.py")
        self.view.is_loading.return_value = False
        self.pane.repo = str(root)
        self.pane.click("Mode")
        question = "add google style docstrings to this whole repo"
        self.pane.prompt.substr.return_value = question
        self.w.find_open_file.side_effect = lambda path: (
            self.view if Path(path).name == "a.py" else None
        )
        self.assertEqual(
            self.m.source_files(str(root), str(root / "pkg"), question),
            ["pkg/b.py", "pkg/c.py"],
        )
        responses = [
            json.dumps({"summary": "open", "edits": [{"old": "red", "new": "pink"}]}),
            json.dumps(
                {"summary": "closed", "edits": [{"old": "original", "new": "updated"}]}
            ),
            json.dumps(
                {"summary": "skip", "edits": [{"old": "original", "new": "ignored"}]}
            ),
        ]
        with patch.object(self.m, "request", side_effect=responses) as request:
            self.pane.submit()
        self.assertEqual(request.call_count, 3)
        fields = [call.args[1] for call in request.call_args_list]
        self.assertEqual(
            [field["context"] for field in fields], ["a.py", "pkg/b.py", "pkg/c.py"]
        )
        self.assertEqual(fields[0]["buffer_text"], self.text)
        self.assertEqual(fields[1]["buffer_text"], "original = 1\\n")
        self.assertTrue(all(field["propose"] for field in fields))
        self.pane.click("Approve")
        self.pane.click("Approve")
        self.pane.click("Skip")
        self.assertNotIn("ignored", self.pane.proposal.preview())
        self.view.replace.assert_not_called()
        self.view.change_count.return_value += 1
        second = Mock()
        second.file_name.return_value = str(root / "pkg/b.py")
        second.is_loading.return_value = second.is_read_only.return_value = False
        second.window.return_value = self.w
        second.substr.return_value = "original = 1\\n"
        second.size.return_value = len("original = 1\\n")
        self.w.open_file.return_value = second
        self.command.view = second
        second.run_command.side_effect = lambda cmd: self.command.run(None)
        self.m.sublime.ok_cancel_dialog.reset_mock()
        self.pane.click("Apply")
        self.m.sublime.ok_cancel_dialog.assert_not_called()
        self.view.replace.assert_not_called()
        self.w.open_file.assert_called_once_with(str(root / "pkg/b.py"))
        second.replace.assert_called_once_with(None, slice(0, 8), "updated")
        self.assertEqual((root / "pkg/b.py").read_text(), "original = 1\\n")
        report = self.pane.session["messages"][-1][1]
        for line in ("Failed: a.py", "Applied: pkg/b.py", "Skipped: pkg/c.py"):
            self.assertIn(line, report)

    def test_batch_cancellation_and_failure(self):
        """Stop between files and reject a model-supplied destination."""
        m = self.m
        job = m.Job(10)
        batch = m.Batch("repo", ["a.py", "b.py", "c.py"])
        snapshots = {name: ("text", None) for name in batch.names}

        def respond(*args):
            """Cancel after receiving the second reply."""
            if request.call_count == 1:
                return '{"summary":"bad","edits":[{"old":"text","new":"x","path":"other"}]}'
            job.cancelled.set()
            return '{"summary":"unchanged","edits":[]}'

        with patch.object(m, "request", side_effect=respond) as request:
            m.run_batch(batch, snapshots, {"question": "test"}, "", job, Mock())
        self.assertEqual(request.call_count, 2)
        self.assertFalse(batch.changes)
        self.assertIn("Failed: a.py", batch.report())

    def test_explicit_file_scope_overrides_repo_language(self):
        """Explicit file scope ignores the selection without expanding to other files."""
        self.pane.click("Mode")
        self.pane.click("Scope")
        self.assertEqual(self.pane.scope, "Selection")
        self.pane.click("Scope")
        self.assertEqual(self.pane.scope, "File")
        self.assertEqual(self.m.edit_scope("whole repo", self.pane.scope), "File")
        payload, _ = self.pane._prepare_request("whole repo", None)
        self.assertEqual(payload["buffer_text"], self.text)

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

    def test_partial_approval_applies_without_dialog(self):
        """Apply only approved replacements in one editor transaction."""
        self.propose()
        self.pane.click("Apply")
        self.assertIn("+yellow", self.pane.proposal.preview())
        self.pane.click("Approve")
        self.pane.click("Skip")
        self.pane.click("Approve")
        self.assertNotIn("pink", self.pane.proposal.preview())
        self.command.run(None)
        self.view.replace.assert_not_called()
        self.pane.click("Apply")
        self.m.sublime.ok_cancel_dialog.assert_not_called()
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

    def test_stale_at_command_dispatch(self):
        """Check the revision again inside the editor transaction."""
        self.propose()
        for _ in range(3):
            self.pane.click("Approve")

        def change(_command):
            """Simulate a modification immediately before the editor command runs."""
            self.view.change_count.return_value = 13
            self.command.run(None)

        self.view.run_command.side_effect = change
        self.pane.click("Apply")
        self.view.run_command.assert_called_once_with("studio_apply_approved")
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
            """Simulate a successful CLI response without starting a process.

            Args:
                cmd: Command and arguments passed to the simulated process.
                **_kwargs: Unused subprocess options.

            Returns:
                Successful simulated process result.
            """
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
