"""Provider routing, credential isolation and approval-only requests."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from scripts import install_assistant
from sublime_mcp import assistant, providers

LOCAL = {"name": "Ollama", "model": "example"}
COMPATIBLE = {
    "name": "Compatible",
    "model": "example",
    "url": "http://localhost:1234/v1",
}


class ProviderTests(unittest.TestCase):
    """Exercise providers without sending test data outside the process."""

    def test_chat_contracts(self):
        """Both routes deliver the same prompt and preserve even a wrong reply."""
        for profile, url, payload in (
            (LOCAL, providers.OLLAMA + "/api/chat", {"message": {"content": "2"}}),
            (
                COMPATIBLE,
                COMPATIBLE["url"] + "/chat/completions",
                {"choices": [{"message": {"content": "2"}}]},
            ),
        ):
            with (
                self.subTest(route=profile["name"]),
                providers.use(profile),
                patch.object(
                    httpx, "post", return_value=httpx.Response(200, json=payload)
                ) as post,
            ):
                question = "What is 2 + 2? Reply with the digit only."
                answer = assistant.ask_editor(".", question, "prior", "sample")
                self.assertEqual(answer, "2")
                self.assertEqual(post.call_args.args[0], url)
                body = post.call_args.kwargs["json"]
                self.assertEqual(body["model"], profile["model"])
                self.assertFalse(body["stream"])
                system, user = body["messages"]
                self.assertEqual(system["role"], "system")
                self.assertIn("read-only", system["content"])
                self.assertEqual(user["role"], "user")
                self.assertEqual(
                    json.loads(user["content"]),
                    {"question": question, "previous": "prior", "context": "sample"},
                )
                if profile == LOCAL:
                    self.assertIs(body["think"], False)
                else:
                    self.assertNotIn("think", body)
                for invalid in ({"message": {"content": ""}}, {"choices": []}):
                    post.return_value = httpx.Response(200, json=invalid)
                    with self.assertRaises(RuntimeError):
                        assistant.ask_editor(".", question, "")

    def test_commit_prompt(self):
        """Supply the complete staged diff to the selected model."""
        diff = "diff --git a/color b/color\n@@ -1 +1 @@\n-red\n+blue\n"
        with providers.use(LOCAL), patch.object(providers, "complete") as complete:
            complete.return_value = "Change color"
            result = assistant.commit_draft(
                ".", diff, list(assistant.diff_pages(diff)), lambda _: None
            )
        self.assertEqual(result, "Change color")
        profile, data, schema = complete.call_args.args
        self.assertEqual(profile, LOCAL)
        self.assertEqual(data["context"], diff)
        self.assertIn("Git commit subject", data["question"])
        self.assertIsNone(schema)

    def test_local_edit(self):
        """Use the editor schema without giving the server tools or credentials."""
        proposal = json.dumps({"summary": "Example", "edits": []})
        response = httpx.Response(200, json={"message": {"content": proposal}})
        with (
            patch.object(httpx, "post", return_value=response) as post,
            providers.use(LOCAL),
        ):
            result = assistant.ask_editor(".", "edit", "", "file", "body", propose=True)
            self.assertEqual(result, proposal)
            request = post.call_args.kwargs
            self.assertEqual(request["json"]["format"], assistant.EDIT_SCHEMA)
            data = json.loads(request["json"]["messages"][1]["content"])
            self.assertEqual(
                data["context"], {"target": "file", "editable_text": "body"}
            )
            self.assertTrue(data["question"].endswith("User request: edit"))
            self.assertNotIn("tools", request["json"])
            self.assertEqual(request["headers"], {})
            self.assertFalse(request["follow_redirects"])
            self.assertFalse(request["trust_env"])
        self.assertIsNone(providers.ACTIVE.get())

    def test_compatible_api(self):
        """Never forward OpenAI credentials to another service."""
        response = httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]}
        )
        with (
            patch.dict(
                os.environ, OPENAI_API_KEY="example", SUBLIME_ASSISTANT_API_KEY="other"
            ),
            patch.object(httpx, "post", return_value=response) as post,
        ):
            for profile, key in [
                (COMPATIBLE, None),
                (dict(COMPATIBLE, auth=True), "other"),
                ({"name": "OpenAI", "model": "example"}, "example"),
            ]:
                with providers.use(profile):
                    self.assertEqual(assistant.ask(".", "hello", ""), "ok")
                self.assertTrue(post.call_args.args[0].endswith("/v1/chat/completions"))
                expected = {"Authorization": "Bearer " + key} if key else {}
                self.assertEqual(post.call_args.kwargs["headers"], expected)

    def test_no_fallback(self):
        """Reject errors and malformed proposals without invoking another provider."""
        with (
            providers.use(LOCAL),
            patch.object(assistant.subprocess, "run") as codex,
            patch.object(httpx, "post") as post,
        ):
            for response in (
                httpx.Response(401, text="private diagnostic"),
                httpx.Response(200, json={"message": {"content": "bad edit"}}),
            ):
                post.return_value = response
                with self.assertRaises(RuntimeError) as error:
                    assistant.ask(".", "edit", "", schema=assistant.EDIT_SCHEMA)
                self.assertNotIn("private diagnostic", str(error.exception))
            codex.assert_not_called()

    def test_config(self):
        """Keep API keys out of the file and reject insecure endpoints."""
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(providers, "CONFIG", Path(folder) / "provider.json"),
        ):
            self.assertEqual(providers.load(), {"name": "Codex"})
            providers.save(dict(COMPATIBLE, key="unused"))
            self.assertNotIn("key", providers.load())
            providers.CONFIG.write_text("invalid", encoding="utf8")
            with self.assertRaises(ValueError), providers.use(providers.load()):
                self.fail("Invalid settings must not silently change destination.")
            for url in (
                "http://example.org",
                "https://example.org/?k=v",
                "https://user@example.org",
            ):
                with self.assertRaises(ValueError):
                    providers.save(dict(COMPATIBLE, url=url))

    def test_setup_without_codex(self):
        """Allow an Ollama-only installation on machines without the CLI."""
        with (
            patch("sys.argv", ["setup", "install", "--no-codex"]),
            patch.object(install_assistant, "environment"),
            patch.object(install_assistant, "command"),
            patch.object(install_assistant, "install") as install,
            patch.object(install_assistant, "diagnostics"),
            patch.object(install_assistant, "register") as register,
            patch.object(install_assistant, "codex") as codex,
        ):
            install_assistant.main()
            install.assert_called_once()
            register.assert_not_called()
            codex.assert_not_called()
