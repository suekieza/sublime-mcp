"""Expose only inspection operations for the assistant's current directory."""

from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

from sublime_mcp import server


def serve(directory):
    """Serve read-only Git review tools for one working directory.

    Args:
        directory: Repository directory available to the review server.
    """
    mcp = FastMCP("sublime")
    repo = Path(directory).resolve()

    @mcp.tool()
    def review(
        action: Literal["status", "diff", "staged", "log", "branches", "conflicts"]
    ):
        """Inspect this repository with Sublime MCP.

        Args:
            action: Operation selected by the user.

        Returns:
            Read-only Git report for the bound repository.
        """
        return server.git_review(str(repo), action)

    mcp.run(transport="stdio")
