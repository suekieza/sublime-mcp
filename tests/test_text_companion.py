"""Desktop transport tests using the same editable view as native review."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests import test_text_chat


class CompanionTests(unittest.TestCase):
    """Exercise the private desktop protocol without launching a GUI."""

    def setUp(self):
        self.editor = test_text_chat.ApprovalTests()
        self.editor.setUp()
        self.m = self.editor.m
        self.pane = self.m.DesktopChat(self.editor.w, self.editor.view)
        self.m.panes[self.editor.w.id()] = self.pane
        self.pane.attach(self.editor.view)

    def action(self, action, text=""):
        """Deliver one desktop action using the last displayed revision."""
        event = dict(
            action=action, text=text, epoch=self.pane.epoch, revision=self.pane.revision
        )
        self.pane.receive(event)
        return event

    def test_host_launch_path(self):
        """Use a window handle and Windows process flags only on Windows."""
        root = Path(__file__).resolve().parents[1]
        host = root / "assistant_ui" / "host" / "companion.py"
        self.assertTrue(host.is_file())
        self.assertEqual(
            Path(self.m.DESKTOP_PAGE), Path("build/assistant_ui/assistant.html")
        )
        self.m.sublime.load_settings.return_value = {"root": str(root)}
        with (
            patch.object(self.m, "assistant_command", return_value=["python"]),
            patch.object(self.m.subprocess, "Popen") as launch,
            patch.object(self.m.threading, "Thread"),
        ):
            self.pane.open()
        self.assertEqual(launch.call_args.args[0][:3], ["python", "-I", str(host)])
        if os.name == "nt":
            self.editor.w.hwnd.assert_called_once_with()
            self.assertEqual(launch.call_args.args[0][-1], "dock")
            self.assertEqual(launch.call_args.kwargs["creationflags"], 0x08000000)
        else:
            self.editor.w.hwnd.assert_not_called()
            self.assertEqual(len(launch.call_args.args[0]), 3)
            self.assertEqual(launch.call_args.kwargs["creationflags"], 0)

    def test_optional_desktop_install(self):
        """Keep the native chat until both the page and renderer are installed."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo [test]"
        for name in (self.m.DESKTOP_HOST, self.m.DESKTOP_PAGE):
            path = root / name
            path.parent.mkdir(parents=True)
            path.touch()
        self.assertFalse(self.m.desktop_available(str(root)))
        lib = "Lib" if os.name == "nt" else "lib/python3.12"
        site = root / ".venv" / lib / "site-packages"
        (site / "webview").mkdir(parents=True)
        if sys.platform == "linux":
            self.assertFalse(self.m.desktop_available(str(root)))
            (site / "qtpy").mkdir()
            (site / "PySide6").mkdir()
        self.assertTrue(self.m.desktop_available(str(root)))
        (root / self.m.DESKTOP_PAGE).unlink()
        self.assertFalse(self.m.desktop_available(str(root)))

    def test_drafts_and_stale_controls(self):
        """Late keystrokes cannot replace another chat's draft."""
        event = self.action("Draft", "unsent")
        self.action("New", "unsent")
        self.pane.receive(event)
        self.assertEqual(self.pane.draft(), "")
        self.action("History")
        self.action("Resume0")
        self.assertEqual(self.pane.draft(), "unsent")
        self.pane.close()
        self.assertEqual(self.pane.session["draft"], "unsent")
        self.editor.w.set_layout.assert_not_called()
        self.editor.w.new_file.assert_not_called()

    def test_help_during_review(self):
        """Open the GitHub guide without changing the draft or review."""
        self.action("Mode")
        self.propose("red", "pink")
        review = self.pane.proposal
        with patch.object(self.m.webbrowser, "open_new_tab") as browser:
            self.action("Help", "still typing")
        browser.assert_called_once_with(
            "https://github.com/suekieza/sublime-mcp/blob/main/README.md"
        )
        self.editor.w.open_file.assert_not_called()
        self.assertIs(self.pane.proposal, review)
        self.assertIs(self.pane.source, self.editor.view)
        self.assertEqual(self.pane.draft(), "still typing")

    def test_help_without_browser(self):
        """Show the URL when a default browser isn't available."""
        with patch.object(self.m.webbrowser, "open_new_tab", return_value=False):
            self.action("Help")
        self.assertIn(
            "https://github.com/suekieza/sublime-mcp/blob/main/README.md",
            self.pane.notice,
        )

    def test_apply_is_final_confirmation(self):
        """Consume each approval once and apply without another dialog."""
        response = json.dumps(
            {
                "summary": "Adjust colors",
                "edits": [
                    {"old": "red", "new": "pink"},
                    {"old": "blue", "new": "navy"},
                ],
            }
        )
        self.action("Mode")
        with patch.object(self.m, "request", return_value=response) as ask:
            self.action("Send", "Change colors")
            self.assertEqual(ask.call_args.args[1]["buffer_text"], "red\ngreen\nblue\n")
        duplicate = self.action("Approve")
        self.pane.receive(duplicate)
        self.assertEqual(self.pane.proposal.index, 1)
        self.action("Skip")
        self.editor.view.replace.assert_not_called()
        self.action("Apply")
        self.m.sublime.ok_cancel_dialog.assert_not_called()
        self.assertIn("pink\ngreen\nblue", self.editor.text)

    def test_stale_buffer(self):
        """Reject source changes between approval and application."""
        self.action("Mode")
        response = '{"summary":"Test","edits":[{"old":"red","new":"pink"}]}'
        with patch.object(self.m, "request", return_value=response):
            self.action("Refactor")
        self.action("Approve")
        self.editor.view.change_count.return_value += 1
        self.action("Apply")
        self.editor.view.replace.assert_not_called()
        self.assertIsNone(self.pane.proposal)

    def propose(self, old, new):
        """Submit one edit and return the exact source the provider received."""
        answer = json.dumps({"summary": "Update", "edits": [{"old": old, "new": new}]})
        with patch.object(self.m, "request", return_value=answer) as ask:
            self.action("Send", "Replace " + old)
        return ask.call_args.args[1]["buffer_text"]

    def second_tab(self):
        """Activate a second editable Sublime buffer with its own edit command."""
        view = Mock()
        view.window.return_value = self.editor.w
        view.is_loading.return_value = view.is_read_only.return_value = False
        view.file_name.return_value = str(
            Path(self.editor.view.file_name()).with_name("other.txt")
        )
        view.sel.return_value = []
        view.size.return_value = len("cyan\n")
        view.substr.side_effect = lambda region: "cyan\n"[region]
        command = self.m.StudioApplyApprovedCommand()
        command.view = view
        view.run_command.side_effect = lambda cmd: command.run(None)
        self.editor.w.active_view.return_value = view
        return view

    def test_attach_after_approval(self):
        """Keep the draft and approved selection when attaching a different file."""
        self.action("Mode")
        self.propose("red", "pink")
        self.action("Approve")
        original = self.pane.session
        other = self.second_tab()
        self.action("Attach", "edit the next file")
        self.assertIs(self.pane.session, original)
        self.assertEqual(self.pane.draft(), "edit the next file")
        self.assertTrue(self.pane.can_follow_up())
        self.assertEqual(self.propose("cyan", "teal"), "cyan\n")
        self.action("Approve")
        self.editor.view.replace.assert_not_called()
        other.replace.assert_not_called()
        review = self.pane.outbox.queue[-1]["review"]
        self.assertEqual(review["approved"], 2)
        self.assertIn("+pink", review["diff"])
        self.assertIn("+teal", review["diff"])
        self.action("Apply")
        self.assertIn("pink\ngreen", self.editor.text)
        other.replace.assert_called_once_with(None, slice(0, 4), "teal")
        self.assertIsNone(self.pane.proposal)
        self.assertIn("2 proposed", self.pane.session["messages"][-1][1])
        self.m.sublime.ok_cancel_dialog.assert_not_called()

    def test_return_to_pending_attachment(self):
        """Block early application while another tab still needs a decision."""
        self.action("Mode")
        self.propose("red", "pink")
        other = self.second_tab()
        self.action("Attach")
        self.propose("cyan", "teal")
        self.action("Approve")
        self.action("Apply")
        other.replace.assert_not_called()
        self.assertTrue(
            self.pane.outbox.queue[-1]["review"]["otherTargets"][0]["pending"]
        )
        self.action("Target0")
        self.assertIn("+pink", self.pane.proposal.preview())
        self.action("Approve")
        other.is_valid.return_value = False
        self.action("Apply")
        self.assertIn("pink\ngreen", self.editor.text)
        other.replace.assert_not_called()
        self.assertIn("1 failed", self.pane.session["messages"][-1][1])

    def test_new_selection_in_same_buffer(self):
        """Keep review offsets correct before and after a length-changing edit."""
        for pending in (False, True):
            with self.subTest(pending=pending):
                self.setUp()
                self.action("Mode")
                self.propose("red", "bright red")
                if not pending:
                    self.action("Approve")
                view = self.editor.view
                view.is_loading.return_value = False
                self.editor.w.active_view.return_value = view
                start = self.editor.text.index("blue")
                region = self.editor.region
                region.begin.return_value = start
                region.end.return_value = start + 4
                view.substr.side_effect = lambda r: (
                    "blue" if r is region else self.editor.text[r]
                )
                self.action("Attach")
                self.assertEqual(self.propose("blue", "navy"), "blue")
                self.action("Approve")
                if pending:
                    self.assertIn("+bright red", self.pane.proposal.preview())
                    self.action("Approve")
                self.action("Apply")
                view.run_command.assert_called_once_with("studio_apply_approved")
                self.assertEqual(
                    self.editor.text, "outside\nbright red\ngreen\nnavy\noutside\n"
                )

    def test_skip_restores_pending_review(self):
        """An overlapping attachment or skipped second file never loses work."""
        self.action("Mode")
        self.propose("red", "pink")
        self.editor.view.is_loading.return_value = False
        self.editor.w.active_view.return_value = self.editor.view
        self.action("Attach")
        self.assertIn("overlapping", self.pane.notice)
        self.second_tab()
        self.action("Attach")
        self.propose("cyan", "teal")
        self.action("Skip")
        self.assertIn("+pink", self.pane.proposal.preview())
        self.action("Approve")
        self.action("Attach")
        self.action("Discard")
        self.assertFalse(self.pane.parked)
        self.assertIsNone(self.pane.proposal)
        self.editor.view.replace.assert_not_called()

    def test_multiple_requests_one_apply(self):
        """Review incremental diffs and apply the full result in one transaction."""
        self.action("Mode")
        self.propose("red", "bright red")
        self.assertFalse(self.pane.can_follow_up())
        self.action("Approve")
        self.assertTrue(self.pane.can_follow_up())
        self.editor.view.sel.return_value = []
        self.assertEqual(
            self.propose("bright red", "pink"), "bright red\ngreen\nblue\n"
        )
        self.assertIn("-bright red", self.pane.proposal.preview())
        self.action("Approve")
        self.assertEqual(self.propose("blue", "navy"), "pink\ngreen\nblue\n")
        self.action("Approve")
        self.assertEqual(self.pane.proposal.approved_count, 3)
        diff = self.pane.proposal.preview()
        self.assertIn("-red", diff)
        self.assertNotIn("bright red", diff)
        self.assertIn("+navy", diff)
        self.editor.view.replace.assert_not_called()
        self.action("Apply")
        self.editor.view.run_command.assert_called_once_with("studio_apply_approved")
        self.assertEqual(self.editor.text, "outside\npink\ngreen\nnavy\noutside\n")
        self.m.sublime.ok_cancel_dialog.assert_not_called()

    def test_skipped_or_failed_followup_keeps_approvals(self):
        """Earlier approvals survive skipped, empty, failed and cancelled replies."""
        self.action("Mode")
        self.propose("red", "pink")
        self.action("Approve")
        self.propose("pink", "white")
        self.action("Skip")
        with patch.object(
            self.m, "request", return_value='{"summary":"ok","edits":[]}'
        ):
            self.action("Send", "No change")
        with patch.object(self.m, "request", side_effect=ValueError("failed")):
            self.action("Send", "Try again")
        with patch.object(self.m.sublime, "set_timeout_async"):
            self.action("Send", "One more")
            self.assertTrue(self.pane.session["busy"])
            self.action("Apply")
            self.editor.view.replace.assert_not_called()
            self.action("Stop")
        self.assertTrue(self.pane.can_follow_up())
        self.assertEqual(self.pane.proposal.approved_count, 1)
        self.action("Apply")
        self.assertEqual(self.editor.text, "outside\npink\ngreen\nblue\noutside\n")

    def test_stale_followup_is_not_sent(self):
        """Keep the user's draft if the underlying buffer changed."""
        self.action("Mode")
        self.propose("red", "pink")
        self.action("Approve")
        self.editor.view.change_count.return_value += 1
        with patch.object(self.m, "request") as ask:
            self.action("Send", "Another change")
            ask.assert_not_called()
        self.assertIsNone(self.pane.proposal)
        self.assertEqual(self.pane.draft(), "Another change")
        self.editor.view.replace.assert_not_called()

    def test_batch_followup(self):
        """Keep earlier file approvals and merge new edits to the same file."""
        first = self.m.Batch("root", ["a.py", "b.py"])
        first.changes = [
            self.m.FileEdit(
                name,
                "red",
                None,
                '{"summary":"one","edits":[{"old":"red","new":"pink"}]}',
            )
            for name in first.names
        ]
        first.choose(True)
        first.choose(True)
        second = self.m.Batch("root", first.names, previous=first)
        snapshots = {name: ("red", None) for name in first.names}
        with patch.object(
            self.m,
            "request",
            return_value='{"summary":"two","edits":[{"old":"pink","new":"blue"}]}',
        ) as ask:
            self.m.run_batch(
                second,
                snapshots,
                {"question": "next"},
                "",
                self.m.Job(10),
                lambda _: None,
            )
        self.assertEqual(ask.call_args.args[1]["buffer_text"], "pink")
        second.choose(True)
        second.choose(False)
        self.assertEqual(second.approved_count, 3)
        self.assertEqual(len(second.accepted), 2)
        self.assertIn("+blue", second.preview())
        self.assertIn("+pink", second.preview())
        self.assertNotIn("+blue", first.preview())

    def test_detached_prompt(self):
        """Detach drops context and resets edit permissions."""
        self.action("Mode")
        self.action("Detach")
        with patch.object(self.m, "request", return_value="reply") as ask:
            self.action("Send", "hello")
            self.assertEqual(ask.call_args.args[1]["context"], "")
            self.assertNotIn("buffer_text", ask.call_args.args[1])
        self.assertFalse(self.pane.edit_mode)
