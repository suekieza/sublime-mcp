"""Verify Merge actions using only disposable repositories and offline drafts."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import install_assistant as setup
from sublime_mcp import assistant, merge_dashboard
from sublime_mcp.merge_tools import Repo


class MergeTests(unittest.TestCase):
    """Exercise the same API used by the embedded page."""

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = Repo(folder)
        self.git = self.repo.git
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Example")
        self.git("config", "user.email", "example@example.invalid")
        self.path = Path(folder) / "a file"
        self.enterContext(
            patch("sublime_mcp.providers.load", return_value={"name": "Codex"})
        )
        self.bridge = merge_dashboard.MergeBridge(folder, "draft")

    def stage(self, content):
        """Update the index without relying on the active editor."""
        self.path.write_text(content)
        self.git("add", self.path.name)

    def test_preview_and_recheck(self):
        """Unstaged edits are excluded and an old preview cannot be sent."""
        self.stage("staged")
        self.path.write_text("unstaged")
        preview = self.bridge.perform("preview")
        self.assertTrue(preview["draft"])
        self.assertIn("+staged", preview["diff"])
        self.assertNotIn("unstaged", preview["diff"])
        for key in ("Staged", "Unstaged"):
            self.assertEqual(preview["groups"][key]["count"], 1)
        with patch.object(
            assistant, "commit_draft", return_value="Subject\n\nBody"
        ) as generate:
            self.stage("different")
            self.assertIn("error", self.bridge.perform("generate", preview))
            generate.assert_not_called()
            updated = self.bridge.perform("preview")
            self.assertIn("error", self.bridge.perform("generate", preview))
            result = self.bridge.perform("generate", updated)
            self.assertEqual(result["text"], "Subject\n\nBody")
            self.assertEqual(generate.call_args.args[1], updated["diff"])

    def test_inspect_without_checkout(self):
        """Resolve exact branch names and report the two sides of divergence."""
        self.stage("base")
        self.git("commit", "-m", "base")
        self.git("switch", "-c", "feature/a")
        self.stage("feature")
        self.git("commit", "-m", "change on feature")
        self.git("switch", "main")
        self.stage("main")
        self.git("commit", "-m", "change on main")
        bridge = merge_dashboard.MergeBridge(
            self.repo.root, "inspect", "refs/heads/feature/a"
        )
        state = bridge.perform("status")
        self.assertEqual(state["sync"]["ahead"], 1)
        self.assertEqual(state["sync"]["behind"], 1)
        self.assertIn("change on feature", bridge.perform("incoming")["commits"][0])
        self.assertIn("change on main", bridge.perform("outgoing")["commits"][0])
        self.assertIn("No upstream", bridge.perform("current")["sync"]["reason"])
        self.assertEqual(self.git("branch", "--show-current"), "main")
        self.git("merge", "feature/a", codes=(1,))
        conflict = bridge.perform("status")
        self.assertEqual(conflict["operation"], "Merge")
        self.assertEqual(conflict["groups"]["Conflicts"]["files"], [["UU", "a file"]])
        self.assertIn("error", bridge.perform("preview"))
        before = self.path.read_bytes()
        review = bridge.perform("conflicts", {"path": "../other"})["conflict"]
        self.assertEqual(review["path"], "a file")
        self.assertEqual(review["hunks"][0]["line"], 1)
        self.assertEqual(review["hunks"][0]["ours"].strip(), "main")
        self.assertEqual(review["hunks"][0]["theirs"].strip(), "feature")
        self.assertEqual(self.path.read_bytes(), before)
        self.stage("resolved")
        self.assertNotIn("conflict", bridge.perform("conflicts"))

    def test_conflict_preview(self):
        """Show both sides but exclude diff3 ancestors and unsuitable files."""
        preview = merge_dashboard.conflict_preview
        self.path.write_text(
            "header\n<<<<<<< HEAD\nours\n||||||| base\nold\n=======\ntheirs\n>>>>>>> topic\n"
            "<<<<<<< HEAD\nleft\n=======\nright\n>>>>>>> topic\n"
        )
        result = preview(self.repo.root, self.path.name, "UU")
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["hunks"][0]["line"], 2)
        self.assertEqual(result["hunks"][0]["ours"].strip(), "ours")
        self.assertEqual(result["hunks"][1]["theirs"].strip(), "right")
        self.path.write_bytes(b"binary\0data")
        self.assertIn("Binary", preview(self.repo.root, self.path.name, "AA")["note"])
        self.assertIn("deletion", preview(self.repo.root, "deleted", "DU")["note"])

    def test_return_to_merge(self):
        """Always open the bound repository, ignoring any path from the page."""
        with patch.object(merge_dashboard.server, "merge_open") as open_merge:
            self.bridge.perform("open_merge", {"path": "../other"})
            open_merge.assert_called_once_with(str(self.repo.root))

    def test_missing_target_and_detached(self):
        """Do not guess at an invalid revision or unavailable branch."""
        self.stage("base")
        self.git("commit", "-m", "base")
        self.git("switch", "--detach")
        bridge = merge_dashboard.MergeBridge(self.repo.root, "inspect", "--all")
        self.assertIn("missing", bridge.perform("incoming")["error"])
        self.assertIn("Detached HEAD", bridge.perform("current")["sync"]["reason"])

    def test_merge_menus(self):
        """Install only Merge resources and keep selected refs out of shell code."""
        with patch.object(setup, "base", self.repo.root):
            setup.install(merge_only=True)
            folder = self.repo.root / setup.merge_app / "Packages/StudioAssistant"
            self.assertFalse((self.repo.root / setup.text_app).exists())
            for name, arguments in [
                ("Branch", ["inspect", "$ref"]),
                ("Advanced Commit", ["draft"]),
            ]:
                item = json.loads((folder / (name + ".sublime-menu")).read_bytes())[0]
                argv = item["args"]["argv"]
                self.assertNotIn("$ref", argv[1])
                self.assertEqual(argv[3:], arguments)
