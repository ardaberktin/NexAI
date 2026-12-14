"""Workspace MCP connections and tool execution."""


class MCPError(ValueError):
    """An operational error safe to show in the app or give to the model."""


class MCPAccessError(MCPError):
    """The server explicitly rejected the configured access."""
