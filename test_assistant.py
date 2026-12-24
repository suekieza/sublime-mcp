import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess
import sys
import tomllib
import assistant
import install_assistant
import server


class AssistantTests(unittest.TestCase):
    def test_packages(self):
        with tempfile.TemporaryDirectory() as d, patch.object(install_assistant, "base", Path(d)):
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
        def fake(cmd, **kw):
            cfg = tomllib.loads(cmd[cmd.index("-c")+1])
            self.assertIn("sublime", cfg["mcp_servers"])
            self.assertEqual(json.loads(kw["input"].splitlines()[-1])["context"], "selection")
            Path(cmd[cmd.index("-o")+1]).write_text("answer")
            return subprocess.CompletedProcess(cmd, 0)
        with patch.object(subprocess, "run", fake):
            self.assertEqual(assistant.ask(".", "explain", "", "selection"), "answer")

    def test_refuse_branch_change(self):
        with patch.object(server, "git", return_value="other"), patch.object(server, "safe_checkout") as checkout:
            self.assertRaises(ValueError, assistant.pull, ".", "main")
            checkout.assert_not_called()

import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class ToolTests(unittest.TestCase):
    def test_review(self):
        async def check(repo):
            params = StdioServerParameters(command=sys.executable, args=["assistant_mcp.py", repo])
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    self.assertEqual([t.name for t in (await client.list_tools()).tools], ["review"])
                    result = await client.call_tool("review", {"action": "status"})
                    self.assertFalse(result.isError)
                    self.assertIn("##", result.content[0].text)
        with tempfile.TemporaryDirectory() as repo:
            server.git(repo, "init")
            asyncio.run(check(repo))


class LauncherTests(unittest.TestCase):
    def test_merge_launch_runs_in_calling_process(self):
        import runpy
        import tkinter
        with patch.object(sys, "argv", [assistant.__file__, "--launch"]), \
                patch.object(server, "git", return_value="test-repo"), \
                patch.object(tkinter, "Tk") as window, \
                patch.object(tkinter, "Label"), patch.object(tkinter, "Frame"), \
                patch.object(tkinter, "Button"), patch.object(tkinter, "Entry"), \
                patch("tkinter.scrolledtext.ScrolledText"), patch("threading.Thread"), \
                patch.object(subprocess, "Popen") as spawn, patch.object(Path, "open"):
            runpy.run_path(assistant.__file__, run_name="__main__")
            window.return_value.mainloop.assert_called_once()
            spawn.assert_not_called()

class BranchTests(unittest.TestCase):
    def test_compare(self):
        with tempfile.TemporaryDirectory() as temp:
            origin = Path(temp) / "origin"
            local = Path(temp) / "work"
            origin.mkdir()
            git = server.git
            def commit(repo, msg):
                git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-m", msg)
            git(origin, "init", "-b", "main")
            commit(origin, "base")
            self.assertIn("No upstream", assistant.branch_report(origin, "Branch check"))
            git(temp, "clone", str(origin), str(local))
            report = lambda name: assistant.branch_report(local, name)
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
    def test_large_single_request(self):
        text = "a" * 30000 + "last change"
        with patch("assistant.ask", return_value="draft") as ask:
            assistant.commit_draft(".", text, list(assistant.diff_pages(text)), lambda _: None)
            self.assertEqual(ask.call_args.args[3], text)

    def test_multiple_requests(self):
        text = "diff --git a/file b/file\n" + "x" * 144000 + "\ndiff --git a/end b/end\n+final"
        calls = []
        def reply(repo, prompt, history, context):
            calls.append(context)
            return "summary" + str(len(calls))
        with patch("assistant.ask", side_effect=reply):
            pages = list(assistant.diff_pages(text))
            assistant.commit_draft(".", text, pages, lambda _: None)
            self.assertEqual("".join(calls[:-1]), text)
            self.assertIn("summary" + str(len(pages)), calls[-1])
