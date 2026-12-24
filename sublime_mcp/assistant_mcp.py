"""Expose only inspection operations for the assistant's current directory."""
from pathlib import Path
from typing import Literal
from sublime_mcp import server
from mcp.server.fastmcp import FastMCP

def serve(directory):
    mcp = FastMCP("sublime")
    repo = Path(directory).resolve()

    @mcp.tool()
    def review(action: Literal["status", "diff", "staged", "log", "branches", "conflicts"]):
        """Inspect this repository with Sublime MCP."""
        return server.git_review(str(repo), action)

    mcp.run(transport="stdio")
