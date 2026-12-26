"""MCP checkout and optional live editor tests."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from sublime_mcp import server
from sublime_mcp.server import git, safe_checkout


class Tests(unittest.TestCase):
    """Exercise the MCP server with real Git repositories."""

    @patch("sublime_mcp.server.bridge", return_value=[])
    def test_checkout(self, bridge):
        """Check branch safety, fast-forward and recovery behavior.

        Args:
            bridge: Mock editor bridge reporting unsaved views during checkout.
        """
        with tempfile.TemporaryDirectory() as d:
            source, local = Path(d) / "origin", Path(d) / "work"
            source.mkdir()
            git(source, "init", "-b", "main")

            def commit(repo, name):
                """Create a commit in the temporary test repository.

                Args:
                    repo: Working directory of the Git checkout.
                    name: Filename and commit message for the fixture.
                """
                (repo / name).write_text(name)
                git(repo, "add", name)
                git(
                    repo,
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-m",
                    name,
                )

            commit(source, "base")
            git(d, "clone", str(source), str(local))
            git(local, "branch", "feature/demo")
            git(source, "switch", "-c", "feature/demo")
            commit(source, "remote")
            self.assertEqual(safe_checkout(local, "feature/demo")["behind"], 1)
            bridge.return_value = [
                {"views": [{"dirty": True, "path": str(local / "base")}]}
            ]
            self.assertRaises(ValueError, safe_checkout, local, "feature/demo", True)
            bridge.return_value = []
            previous = git(local, "rev-parse", "HEAD")
            ref = safe_checkout(local, "feature/demo", True)["recovery"]["ref"]
            self.assertEqual(git(local, "rev-parse", ref), previous)
            self.assertEqual(
                git(local, "rev-parse", "@{u}"), git(source, "rev-parse", "HEAD")
            )
            commit(local, "mine")
            commit(source, "theirs")
            self.assertRaises(ValueError, safe_checkout, local, "feature/demo", True)
            self.assertTrue((local / "mine").exists())
            git(source, "branch", "newbranch")
            (local / "dirty").touch()
            self.assertRaises(ValueError, safe_checkout, local, "newbranch", True)
            (local / "dirty").unlink()
            safe_checkout(local, "newbranch", True)
            self.assertEqual(git(local, "branch", "--show-current"), "newbranch")

    @unittest.skipUnless(os.getenv("SUBLIME_MCP_LIVE"), "requires Sublime Text")
    def test_live(self):
        """Connect to the live bridge using the public server entry point."""

        async def smoke(repo):
            """Exercise the live integration and verify the expected result.

            Args:
                repo: Working directory of the Git checkout.
            """
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(Path(server.__file__).resolve().parents[1] / "server.py")],
            )
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as c:
                    await c.initialize()
                    tools = await c.list_tools()
                    print([t.name for t in tools.tools])
                    for name, args in [
                        ("editor_tabs", {}),
                        ("git_review", {"repo": str(repo)}),
                    ]:
                        result = await c.call_tool(name, args)
                        self.assertFalse(
                            result.isError,
                            str(result.content) if result.isError else "",
                        )

        with tempfile.TemporaryDirectory() as repo:
            git(repo, "init", "-b", "main")
            asyncio.run(smoke(repo))


if __name__ == "__main__":
    unittest.main()
