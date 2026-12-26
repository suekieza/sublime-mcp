"""Git integration tests for the Merge companion."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sublime_mcp.merge_tools import Repo


class Operations(unittest.TestCase):
    """Exercise repository actions against a disposable origin and clone."""

    def setUp(self):
        """Create a temporary Git repository for Merge operations."""
        d = self.enterContext(tempfile.TemporaryDirectory())
        self.origin = Repo(d)
        self.origin.git("init", "-b", "main")
        self.commit(self.origin, "base")
        self.origin.git("clone", ".", "work")
        self.r = Repo(Path(d) / "work")
        self.git = self.r.git
        bridge = patch("sublime_mcp.server.bridge", return_value=[])
        self.bridge = bridge.start()
        self.addCleanup(bridge.stop)

    def commit(self, r, content):
        """Record a change without depending on the user's Git identity.

        Args:
            r: Repository fixture receiving the commit.
            content: New contents of the tracked fixture file.
        """
        (r.root / "file").write_text(content)
        r.git("add", "file")
        r.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-m",
            content,
        )

    def test_checkout_and_recovery(self):
        """Block unsafe switches and recover the previous commit on a new branch."""
        self.git("branch", "topic")
        self.bridge.return_value = [{"views": [{"path": None, "dirty": True}]}]
        self.assertRaises(ValueError, self.r.checkout, "refs/heads/topic")
        self.bridge.return_value = []
        self.r.checkout("refs/heads/topic")
        self.assertEqual(self.git("branch", "--show-current"), "topic")
        self.commit(self.r, "work")
        self.assertIn("+work", self.r.compare("refs/heads/main", "refs/heads/topic"))
        point = self.r.recovery()[0].split()[0]
        self.r.recover(point, "rescue/test")
        self.assertEqual(
            self.git("rev-parse", "rescue/test"), self.git("rev-parse", "main")
        )
        self.assertEqual(self.git("branch", "--show-current"), "topic")
        self.assertRaises(ValueError, self.r.recover, point, "rescue/test")

    def test_stash(self):
        """Preserve untracked files and staged state when restoring a stash."""
        path = self.r.root / "new"
        path.write_text("extra")
        (self.r.root / "file").write_text("staged")
        self.git("add", "file")
        self.assertIn("+staged", self.r.staged())
        self.assertRaises(ValueError, self.r.checkout, "refs/heads/main")
        self.r.save("test")
        self.assertFalse(path.exists())
        oid = self.r.stashes()[0].split()[0]
        self.assertIn("extra", self.r.inspect(oid, True))
        self.r.apply(oid)
        self.assertEqual(path.read_text(), "extra")
        self.assertIn("+staged", self.r.staged())
        self.assertTrue(self.r.stashes())
        self.assertRaises(ValueError, self.r.apply, oid)

    def test_review(self):
        """Report sensitive filenames and block a divergent checkout."""
        self.assertEqual(self.r.health()[0], "green")
        (self.r.root / ".env").write_text("test")
        self.git("add", ".env")
        self.commit(self.r, "outgoing")
        self.assertEqual(self.r.health()[0], "amber")
        self.assertIn(".env", self.r.review())
        self.commit(self.origin, "incoming")
        self.git("fetch", "origin")
        self.assertEqual(self.r.health()[0], "red")
        self.assertRaises(ValueError, self.r.checkout, "refs/remotes/origin/main")

    def test_large_staged(self):
        """Return the end of a staged file larger than a model request."""
        text = "a" * 180000 + "final"
        (self.r.root / "file").write_text(text)
        self.git("add", "file")
        self.assertIn(text, self.r.staged())
