"""Integration tests for workspace tools and conflict resolution."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sublime_mcp import workspace
from sublime_mcp.server import git


class Tools(dict):
    """Collect tool registrations without starting an MCP server."""

    def tool(self):
        """Expose the same decorator interface as the production registry.

        Returns:
            Decorator that records each tool under its function name.
        """

        def register(fn):
            """Capture a decorated workspace tool for direct invocation.

            Args:
                fn: Function being registered as a tool.

            Returns:
                Original function, unchanged by registration.
            """
            self[fn.__name__] = fn
            return fn

        return register


class ReviewTests(unittest.TestCase):
    """Workspace review and conflict handling."""

    def setUp(self):
        """Initialize a temporary workspace and register its test tools."""
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp).resolve()
        self.repo = self.root / "project"
        self.repo.mkdir()
        self.tools = Tools()
        workspace.install(self.tools, git, lambda *a, **k: [], lambda r, b: b)
        self.run_git("init", "-b", "main")
        self.run_git("config", "user.name", "Test")
        self.run_git("config", "user.email", "test@example.invalid")
        self.run_git("config", "core.autocrlf", "false")

    def run_git(self, *args):
        """Execute a checked command in the fixture repository.

        Args:
            *args: Command arguments in execution order.

        Returns:
            Git output from the test repository.
        """
        return git(self.repo, *args)

    def commit(self, text):
        """Record a version of the shared merge fixture.

        Args:
            text: Contents to commit in the test repository.
        """
        (self.repo / "file.txt").write_bytes(text.encode())
        self.run_git("add", "file.txt")
        self.run_git("commit", "-m", "test")

    def test_hunks(self):
        """Validate the preview digest before resolving multiple conflicts."""
        gap = "unchanged\n" * 15
        self.commit("base\n" + gap + "end\n")
        self.run_git("switch", "-c", "topic")
        self.commit("topic\n" + gap + "topic end\n")
        self.run_git("switch", "main")
        self.commit("main\n" + gap + "main end\n")
        git(self.repo, "merge", "topic", codes=(1,))
        original = (self.repo / "file.txt").read_bytes()
        review = self.tools["conflict_hunks"](self.repo, "file.txt")
        self.assertEqual(len(review["hunks"]), 2)
        with self.assertRaises(ValueError):
            self.tools["conflict_hunks"](
                self.repo, "file.txt", ["ours", "theirs"], "bad"
            )
        recovery = self.tools["conflict_hunks"](
            self.repo, "file.txt", ["ours", "theirs"], review["sha256"]
        )
        self.assertEqual(Path(recovery["backup"]).read_bytes(), original)
        self.assertEqual(
            (self.repo / "file.txt").read_text(), "main\n" + gap + "topic end\n"
        )
        self.assertTrue(self.run_git("ls-files", "-u"))

    def test_worktree(self):
        """A second worktree remains independently inspectable."""
        self.commit("hello\n")
        self.run_git("branch", "other")
        other = self.root / "other"
        self.tools["worktrees"](self.repo, "add", "other", str(other))
        self.assertEqual((other / "file.txt").read_text(), "hello\n")
        self.assertEqual(self.tools["project_info"](other)["files"], 1)

    def test_project(self):
        """Report dependency manifests and tracked references."""
        (self.repo / "requirements.txt").write_text("example_pkg==1.2")
        self.run_git("add", "requirements.txt")
        self.commit("test_symbol")
        self.assertEqual(
            self.tools["project_info"](self.repo)["dependencies"]["requirements.txt"],
            ["example_pkg"],
        )
        self.assertIn("file.txt", self.tools["references"](self.repo, "test_symbol"))

    def test_diff3(self):
        """Exclude ancestor text from the resolved conflict."""
        raw = "<<<<<<< HEAD\r\na\r\n||||||| base\r\nb\r\n=======\r\nc\r\n>>>>>>> topic\r\n"
        self.assertEqual(workspace.resolve(raw, ["both"]), "a\r\nc\r\n")

    def test_preview(self):
        """Preview only the exact editor revision requested."""

        def bridge(op, **kwargs):
            """Simulate reading an editor buffer and previewing its diff.

            Args:
                op: Simulated editor operation.
                **kwargs: Editor request fields for the simulated operation.

            Returns:
                Simulated buffer metadata or the proposed diff.
            """
            if op == "read":
                return {"revision": 1, "size": 3, "text": "abc"}
            return kwargs["diff"]

        workspace.install(self.tools, git, bridge, None)
        self.assertIn("+axc", self.tools["preview_edit"](1, 1, 1, 2, "x"))
        self.assertRaises(ValueError, self.tools["preview_edit"], 1, 2, 1, 2, "x")
