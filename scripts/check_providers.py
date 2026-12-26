"""Run live loopback inference checks using synthetic inputs only."""

import argparse
import json
import subprocess
import sys
import unittest

from sublime_mcp import assistant, providers


def editor(profile, **payload):
    """Run the same JSON subprocess as Sublime Text.

    Args:
        profile: Provider settings, including the model and endpoint when applicable.
        **payload: Additional editor request fields.

    Returns:
        Assistant reply decoded from the launcher response.

    Raises:
        RuntimeError: The launcher reports an unsuccessful request.
    """
    request = {"repo": ".", "history": "", "provider": profile, **payload}
    proc = subprocess.run(
        [sys.executable, "assistant.py", "--ask-json"],
        input=json.dumps(request).encode("utf8"),
        capture_output=True,
        check=True,
        timeout=275,
    )
    response = json.loads(proc.stdout)
    if not response["ok"]:
        raise RuntimeError(response["text"])
    return response["text"]


class LiveChecks(unittest.TestCase):
    """Check both protocol routes, an edit proposal and a draft."""

    model = ""

    def test_discovery(self):
        """The selected model is visible to the picker."""
        self.assertIn(self.model, providers.ollama_models())

    def test_chat(self):
        """Check a concrete result over both API formats."""
        for name in ("Ollama", "Compatible"):
            with self.subTest(provider=name):
                profile = {
                    "name": name,
                    "model": self.model,
                    "url": providers.OLLAMA + "/v1",
                }
                answer = editor(
                    profile, question="What is 2 + 2? Reply with the digit only."
                )
                self.assertIn("4", answer)
                self.assertNotIn("</think>", answer)

    def test_proposal(self):
        """Return a literal replacement without opening an editor or writing a file."""
        answer = editor(
            {"name": "Ollama", "model": self.model},
            question="Replace exactly the word red with blue.",
            context="sample.txt",
            buffer_text="red",
            propose=True,
        )
        self.assertEqual(json.loads(answer)["edits"], [{"old": "red", "new": "blue"}])

    def test_draft(self):
        """Generate a draft using only a synthetic staged diff."""
        diff = "diff --git a/color b/color\n--- a/color\n+++ b/color\n@@ -1 +1 @@\n-red\n+blue\n"
        with providers.use({"name": "Ollama", "model": self.model}):
            draft = assistant.commit_draft(
                ".", diff, list(assistant.diff_pages(diff)), lambda _: None
            )
        self.assertIn("blue", draft.lower())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    LiveChecks.model = parser.parse_args().model
    unittest.main(argv=[sys.argv[0]], verbosity=2)
