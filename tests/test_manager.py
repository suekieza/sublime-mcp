"""Exercise manager and editor integration with synthetic, offline responses."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx

from sublime_mcp import agents, assistant, manager, privacy, providers
from tests.test_text_chat import plugin


class ManagerTests(unittest.TestCase):
    """Never contact external services or install packages during tests."""

    def setUp(self):
        """Isolate privacy settings and provider credentials."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder).resolve()
        self.enterContext(patch.object(privacy, "POLICY", self.root / "policy.json"))

    def test_blocked_routes(self):
        """Reject cloud inference, redirects to remote models and suspicious prompts."""
        with patch.object(assistant.subprocess, "run") as process:
            with self.assertRaisesRegex(ValueError, "secret"):
                dummy = "x" * 24
                assistant.ask(".", f"api_key = {dummy}", "")
            privacy.save("Local only")
            with self.assertRaisesRegex(ValueError, "Local only"):
                assistant.ask(".", "question", "")
            with self.assertRaises(ValueError):
                manager.catalog({"name": "Gemini"})
            with providers.use({"name": "Ollama", "model": "test"}):
                response = Mock()
                response.json.return_value = {
                    "remote_model": "remote",
                    "model_info": {"size": 1},
                }
                with patch.object(httpx, "post", return_value=response) as post:
                    with self.assertRaisesRegex(ValueError, "verify"):
                        assistant.ask(".", "hello", "")
                    self.assertEqual(post.call_count, 1)
            process.assert_not_called()

    def test_secret_scan_original_text(self):
        """Diff markers and escaped newlines must not extend a short expression."""
        profile = {"name": "OpenAI"}
        diff = "+SECRET = " + "re.compile(\n+    pattern\n+)"
        self.assertEqual(privacy.check(profile, {"context": diff}), "Cloud allowed")
        dummy = "x" * 24
        for data, location in [
            ({"previous": "hello\npassword=" + dummy}, "chat history at line 2"),
            ({"question": json.dumps({"api_key": dummy})}, "prompt at line 1"),
            (
                {"context": [{"source": diff + "\n+secret=" + dummy}]},
                "source at line 4",
            ),
        ]:
            with self.assertRaisesRegex(ValueError, location) as error:
                privacy.check(profile, data)
            self.assertNotIn(dummy, str(error.exception))

    def test_ask_before_sharing(self):
        """Cancellation happens before any request leaves the process."""
        privacy.save("Ask before sharing")
        with (
            patch.object(
                privacy.subprocess, "run", return_value=Mock(returncode=1)
            ) as consent,
            patch.object(providers, "complete") as send,
            providers.use({"name": "OpenAI", "model": "test"}),
        ):
            with self.assertRaisesRegex(ValueError, "cancelled"):
                assistant.ask(".", "question", "old", "source")
            self.assertIn(b"source", consent.call_args.kwargs["input"])
            send.assert_not_called()

    def test_external_agents(self):
        """Constrain external commands and keep prompts off the argument list."""
        for name, flag in (
            ("Claude Code", "--tools"),
            ("Pi", "--no-tools"),
            ("OpenCode", "--format"),
        ):
            response = (
                '{"type":"text","part":{"text":"ok"}}' if name == "OpenCode" else "ok"
            )
            proc = SimpleNamespace(stdout=response, returncode=0)
            profile = {"name": name, "model": "provider/example"}
            with (
                patch.object(agents, "executable", return_value="agent"),
                patch.object(agents, "version", return_value="2.1.0"),
                patch.object(agents.subprocess, "run", return_value=proc) as run,
                providers.use(profile),
            ):
                self.assertEqual(assistant.ask(".", "synthetic question", ""), "ok")
                self.assertIn(flag, run.call_args.args[0])
                self.assertIn("synthetic question", run.call_args.kwargs["input"])
                self.assertNotIn("synthetic question", str(run.call_args.args))
        with self.assertRaises(ValueError):
            providers.validate({"name": "Pi", "model": "--tools"})

    def test_cloud_credentials(self):
        """Bind cloud keys to their named provider even with a supplied custom URL."""
        for name in ("OpenRouter", "Gemini", "Anthropic"):
            base, env = providers.ENDPOINTS[name]
            data = (
                {"content": [{"type": "text", "text": "ok"}]}
                if name == "Anthropic"
                else {"choices": [{"message": {"content": "ok"}}]}
            )
            with (
                patch.dict(os.environ, {env: "synthetic"}),
                patch.object(
                    httpx, "post", return_value=httpx.Response(200, json=data)
                ) as post,
                providers.use(
                    {"name": name, "model": "demo", "url": "https://other.invalid"}
                ),
            ):
                self.assertEqual(assistant.ask(".", "test", ""), "ok")
                self.assertTrue(post.call_args.args[0].startswith(base + "/"))
                self.assertIn("synthetic", str(post.call_args.kwargs["headers"]))

    def test_references(self):
        """Prefer current buffer text and reject ambiguity or invalid line ranges."""
        m = plugin()
        window = Mock()
        window.find_open_file.return_value.substr.return_value = "first\nlive\nthird\n"
        window.find_open_file.return_value.size.return_value = 17
        window.find_open_file.return_value.is_loading.return_value = False
        with patch.object(
            m, "source_files", return_value=["a/a.py", "b/a.py", "pkg/b.py"]
        ):
            text = m.referenced_text(window, str(self.root), "check @b.py#L2-3")
            self.assertIn("live\nthird", text)
            self.assertNotIn("first", text)
            for question in ("@a.py", "@../outside.py", "@b.py#L0", "@b.py#L3-9"):
                with self.assertRaises(ValueError):
                    m.referenced_text(window, str(self.root), question)

    def test_plans_and_git(self):
        """No edits or arbitrary commands can be introduced through review mode."""
        with patch.object(assistant, "ask", return_value="steps") as ask:
            self.assertEqual(assistant.ask_editor(".", "plan", "", plan=True), "steps")
            self.assertTrue(ask.call_args.kwargs["editor_only"])
            with self.assertRaises(ValueError):
                assistant.ask_editor(".", "change", "", plan=True, propose=True)
            assistant.ask_editor(".", "question", "", reviews=[])
            self.assertTrue(ask.call_args.kwargs["editor_only"])
            with self.assertRaises(ValueError):
                assistant.ask_editor(".", "change", "", reviews=["fetch"])
            with patch(
                "sublime_mcp.server.git_review", return_value="branch"
            ) as review:
                assistant.ask_editor(".", "question", "", reviews=["status"])
                review.assert_called_once_with(".", "status")
                self.assertIn("branch", str(ask.call_args))

    def test_plan_approval_and_rewind(self):
        """Approval prepares a draft and rewind restores a prompt without applying it."""
        m = plugin()
        window = Mock()
        window.layout.return_value = dict(
            cols=[0, 1], rows=[0, 1], cells=[[0, 0, 1, 1]]
        )
        pane = m.Chat(window, None)
        pane.session = {
            "messages": [("You", "question"), ("Assistant", "plan")],
            "busy": False,
        }
        pane.render = Mock()
        pane.prompt = Mock()
        pane.prompt.substr.return_value = "\n"
        pane.click("Plan")
        self.assertTrue(pane.planning)
        pane.plan = ("question", "steps")
        with patch.object(m, "replace") as write, patch.object(m, "request") as send:
            pane.click("ApprovePlan")
            self.assertTrue(pane.edit_mode)
            self.assertIn("steps", write.call_args.args[1])
            send.assert_not_called()
            pane.click("History")
            pane.click("Rewind")
            self.assertFalse(pane.edit_mode)
            self.assertEqual(write.call_args.args[1], "\nquestion")
            pane.resume_options = m.archived_chats(pane.session)
            pane.history = True
            pane.click("Resume0")
            self.assertEqual(pane.session["messages"][-1], ("Assistant", "plan"))
            send.assert_not_called()

    def test_model_pages(self):
        """Each page retains the absolute model selection index."""
        m = plugin()
        pane = Mock()
        pane.menu = dict(
            field="Provider",
            profile={"name": "Ollama"},
            models=["model%d" % n for n in range(7)],
            hint="",
        )
        first = m.Chat.picker_markup(pane)
        self.assertIn("NextModels", first)
        self.assertNotIn("model6", first)
        pane.menu["offset"] = 6
        last = m.Chat.picker_markup(pane)
        self.assertIn("pick6", last)
        self.assertIn("PrevModels", last)
        self.assertNotIn("NextModels", last)
