"""Stable entry point for existing Codex MCP registrations."""

from sublime_mcp.server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
