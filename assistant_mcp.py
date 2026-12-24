"""Expose only inspection operations for the assistant's current directory."""
from pathlib import Path
import sys
from typing import Literal
import server
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("sublime")
repo = Path(sys.argv[1]).resolve()


@mcp.tool()
def review(action: Literal["status", "diff", "staged", "log", "branches", "conflicts"]):
    """Inspect this repository with Sublime MCP."""
    return server.git_review(str(repo), action)


if __name__ == "__main__":
    mcp.run(transport="stdio")
