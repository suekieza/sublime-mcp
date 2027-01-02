"""Keep failures of the provider contract separate from model quality misses."""

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import check_providers as checks


class ProviderCheckTests(unittest.TestCase):
    """Exercise the CI steps without calling a live model."""

    def setUp(self):
        self.model = "llama3.2:1b"
        self.proposal = {"summary": "Recolor", "edits": [{"old": "red", "new": "blue"}]}
        self.replies = {
            "Ollama": "4",
            "Compatible": "4",
            "proposal": self.proposal,
            "draft": "Change red to blue",
        }
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = str(Path(folder) / "replies.json")
        self.output = self.enterContext(redirect_stdout(StringIO()))

    def test_llama_misses_are_scored_offline(self):
        """Replay the wrong digit and generic subject from the failed VM run."""
        with (
            patch.object(checks.providers, "ollama_models", return_value=[self.model]),
            patch.object(
                checks,
                "editor",
                side_effect=["4", "2", json.dumps(self.proposal)],
            ) as editor,
            patch.object(
                checks.assistant,
                "commit_draft",
                return_value="Stage and commit color changes",
            ) as draft,
        ):
            self.assertEqual(checks.main([self.model, "--save-replies", self.path]), 0)
            self.assertEqual(checks.main([self.model, "--score-replies", self.path]), 3)
            self.assertEqual(editor.call_count, 3)
            draft.assert_called_once()
        self.assertIn("MISS - Compatible chat", self.output.getvalue())
        self.assertIn("MISS - Commit draft", self.output.getvalue())
        with self.assertRaises(ValueError):
            checks.main(["another-model", "--score-replies", self.path])

    def test_content_only(self):
        """A valid empty edit list or a wrong digit is a quality miss."""
        self.assertTrue(all(checks.quality(self.replies).values()))
        self.replies["Ollama"] = "42"
        self.proposal["edits"] = []
        self.assertEqual(list(checks.quality(self.replies).values()).count(False), 2)

    def test_bad_contract_is_blocking(self):
        """Neither step accepts malformed replies as a quality miss."""
        for invalid in (
            {"Compatible": "  "},
            {"Ollama": "hidden</think>4"},
            {"draft": None},
            {"proposal": {"edits": []}},
            {"proposal": {"summary": "", "edits": [{"old": "red"}]}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                checks.quality({**self.replies, **invalid})

    def test_provider_failure_is_blocking(self):
        """Missing models and failed requests cannot produce a passing recording."""
        with patch.object(checks.providers, "ollama_models", return_value=[]) as models:
            with self.assertRaises(RuntimeError):
                checks.main([self.model, "--save-replies", self.path])
            models.return_value = [self.model]
            with patch.object(checks, "editor", side_effect=RuntimeError("HTTP 503")):
                with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                    checks.main([self.model, "--save-replies", self.path])
        self.assertFalse(Path(self.path).exists())
