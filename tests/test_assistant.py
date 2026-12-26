"""Integration and regression tests for the desktop assistant."""

import asyncio
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from scripts import install_assistant
from sublime_mcp import assistant, server


class AssistantTests(unittest.TestCase):
    """Generated packages and Codex requests."""

    def test_packages(self):
        """Repeated setup keeps one working shortcut per application."""
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(install_assistant, "base", Path(d)),
        ):
            install_assistant.install()
            install_assistant.install()
            keys = list(Path(d).rglob("*.sublime-keymap"))
            self.assertEqual(len(keys), 2)
            for key in keys:
                action = json.loads(key.read_text())[0]
                self.assertEqual(action["keys"], ["ctrl+alt+space"])
                if action["command"] == "git":
                    self.assertIn("--launch", action["args"]["argv"][1])

    def test_prompt(self):
        """The CLI receives editor context and a valid MCP configuration."""

        def fake(cmd, **kw):
            """Simulate a successful CLI response without starting a process.

            Args:
                cmd: Command line for the mocked Codex invocation.
                **kw: Options supplied to the simulated subprocess.

            Returns:
                Successful simulated process result.
            """
            cfg = tomllib.loads(cmd[cmd.index("-c") + 1])
            self.assertIn("sublime", cfg["mcp_servers"])
            self.assertEqual(
                json.loads(kw["input"].splitlines()[-1])["context"], "selection"
            )
            Path(cmd[cmd.index("-o") + 1]).write_text("answer", encoding="utf8")
            return subprocess.CompletedProcess(cmd, 0)

        with patch.object(subprocess, "run", fake):
            self.assertEqual(assistant.ask(".", "explain", "", "selection"), "answer")

    def test_refuse_branch_change(self):
        """A branch switch between confirmation and execution blocks the pull."""
        with (
            patch.object(server, "git", return_value="other"),
            patch.object(server, "safe_checkout") as checkout,
        ):
            self.assertRaises(ValueError, assistant.pull, ".", "main")
            checkout.assert_not_called()


class ToolTests(unittest.TestCase):
    """Read-only MCP transport."""

    def test_review(self):
        """The review server exposes one tool and can read a fresh checkout."""

        async def check(repo):
            """Verify that the isolated review server exposes only the expected tools.

            Args:
                repo: Working directory of the Git checkout.
            """
            params = StdioServerParameters(
                command=sys.executable, args=["assistant.py", "--review-mcp", repo]
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    self.assertEqual(
                        [t.name for t in (await client.list_tools()).tools], ["review"]
                    )
                    result = await client.call_tool("review", {"action": "status"})
                    self.assertFalse(result.isError)
                    self.assertIn("##", result.content[0].text)

        with tempfile.TemporaryDirectory() as repo:
            server.git(repo, "init")
            asyncio.run(check(repo))


class LauncherTests(unittest.TestCase):
    """Desktop launcher handoff."""

    def test_merge_launch_releases_command(self):
        """Release Merge after the GUI signals readiness."""

        def start(root, ready):
            """Simulate starting the companion and signaling readiness.

            Args:
                root: Expected companion working directory.
                ready: Optional path to touch when the window is ready.
            """
            self.assertEqual(root, Path.cwd())
            ready.touch()

        with (
            patch.object(assistant, "open_window", side_effect=start) as launch,
            patch.object(assistant, "trace"),
        ):
            assistant.launch_companion()
        launch.assert_called_once()

    def test_window_failure_is_reported(self):
        """A missing readiness signal must time out."""
        with (
            patch.object(assistant, "open_window"),
            patch.object(assistant, "trace"),
            patch("time.monotonic", side_effect=[0, 16]),
        ):
            with self.assertRaises(TimeoutError):
                assistant.launch_companion()


class BranchTests(unittest.TestCase):
    """Branch synchronization reporting."""

    def test_compare(self):
        """Distinguish local and remote commits even after divergence."""
        with tempfile.TemporaryDirectory() as temp:
            origin = Path(temp) / "origin"
            local = Path(temp) / "work"
            origin.mkdir()
            git = server.git

            def commit(repo, msg):
                """Create a commit in the temporary test repository.

                Args:
                    repo: Working directory of the Git checkout.
                    msg: Commit message for the fixture.
                """
                git(
                    repo,
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "--allow-empty",
                    "-m",
                    msg,
                )

            git(origin, "init", "-b", "main")
            commit(origin, "base")
            self.assertIn(
                "No upstream", assistant.branch_report(origin, "Branch check")
            )
            git(temp, "clone", str(origin), str(local))

            def report(name):
                """Run a branch report against the local fixture.

                Args:
                    name: Branch report action to exercise.

                Returns:
                    Branch comparison output for the fixture.
                """
                return assistant.branch_report(local, name)

            self.assertIn("0 ahead", report("Branch check"))
            self.assertIn("origin/main", report("Branches"))
            commit(origin, "from-remote")
            commit(local, "from-local")
            self.assertIn("Diverged", report("Fetch origin"))
            self.assertIn("from-remote", report("Incoming"))
            self.assertIn("from-local", report("Outgoing"))
            self.assertIn("No unresolved", report("Conflicts"))
            git(local, "switch", "--detach")
            self.assertIn("Detached HEAD", report("Branch check"))


class DraftTests(unittest.TestCase):
    """Staged diff coverage."""

    def test_large_single_request(self):
        """A complete small diff fits in one request."""
        text = "a" * 30000 + "last change"
        with patch("sublime_mcp.assistant.ask", return_value="draft") as ask:
            assistant.commit_draft(
                ".", text, list(assistant.diff_pages(text)), lambda _: None
            )
            self.assertEqual(ask.call_args.args[3], text)

    def test_multiple_requests(self):
        """Chunk boundaries preserve every character and the last summary."""
        text = (
            "diff --git a/file b/file\n"
            + "x" * 144000
            + "\ndiff --git a/end b/end\n+final"
        )
        calls = []

        def reply(_repo, _prompt, _history, context):
            """Record a model call and return a numbered summary.

            Args:
                _repo: Simulated repository directory.
                _prompt: Prompt received by the test double.
                _history: Prior messages received by the test double.
                context: Source fragment passed to the simulated model.

            Returns:
                Numbered response identifying this model call.
            """
            calls.append(context)
            return "summary" + str(len(calls))

        with patch("sublime_mcp.assistant.ask", side_effect=reply):
            pages = list(assistant.diff_pages(text))
            assistant.commit_draft(".", text, pages, lambda _: None)
            self.assertEqual("".join(calls[:-1]), text)
            self.assertIn("summary" + str(len(pages)), calls[-1])
