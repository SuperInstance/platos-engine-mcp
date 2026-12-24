"""Model Context Protocol server for Plato's Engine.

This package is a sibling of `platos-engine`: it depends on the core and adds
the MCP SDK dependency to it. The core stays dependency-light and offline-CI
friendly; the MCP dependency lives only in `platos_engine_mcp.server`.
"""

from __future__ import annotations

from .tools import ToolError, call_tool, tool_specs, validate_specs

__all__ = [
    "ToolError",
    "call_tool",
    "tool_specs",
    "validate_specs",
]

__version__ = "0.1.0"
