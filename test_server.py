import asyncio
from pathlib import Path
import sys
import tempfile
import unittest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import server
from server import git, safe_checkout


class Tests(unittest.TestCase):
    def test_checkout(self):
        with tempfile.TemporaryDirectory() as d:
            source, local = Path(d)/"origin", Path(d)/"work"
            source.mkdir()
            git(source,"init","-b","main")
            def commit(repo, name):
                (repo/name).write_text(name)
                git(repo,"add",name)
                git(repo,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-m",name)
            commit(source,"base")
            git(d,"clone",str(source),str(local))
            git(local,"branch","feature/demo")
            git(source,"switch","-c","feature/demo")
            commit(source,"remote")
            self.assertEqual(safe_checkout(local,"feature/demo")["behind"],1)
            safe_checkout(local,"feature/demo",True)
            self.assertEqual(git(local,"rev-parse","@{u}"),git(source,"rev-parse","HEAD"))
            commit(local,"mine")
            commit(source,"theirs")
            self.assertRaises(ValueError,safe_checkout,local,"feature/demo",True)
            self.assertTrue((local/"mine").exists())
            git(source,"branch","newbranch")
            (local/"dirty").touch()
            self.assertRaises(ValueError,safe_checkout,local,"newbranch",True)
            (local/"dirty").unlink()
            safe_checkout(local,"newbranch",True)
            self.assertEqual(git(local,"branch","--show-current"),"newbranch")

    @unittest.skipUnless(__import__("os").getenv("SUBLIME_MCP_LIVE"), "requires Sublime Text")
    def test_live(self):
        async def smoke(repo):
            params = StdioServerParameters(command=sys.executable,args=[str(Path(server.__file__).resolve())])
            async with stdio_client(params) as (r,w):
                async with ClientSession(r,w) as c:
                    await c.initialize()
                    tools = await c.list_tools()
                    print([t.name for t in tools.tools])
                    for name, args in [("editor_tabs",{}),("git_review",{"repo":str(repo)})]:
                        result = await c.call_tool(name,args)
                        self.assertFalse(result.isError, str(result.content) if result.isError else "")
        with tempfile.TemporaryDirectory() as repo:
            git(repo, "init", "-b", "main")
            asyncio.run(smoke(repo))


if __name__ == "__main__":
    unittest.main()

