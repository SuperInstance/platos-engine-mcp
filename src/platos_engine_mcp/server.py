"""stdio JSON-RPC Model Context Protocol server for Plato's Engine.

This module is the only place in the repository that imports the `mcp`
package. Everything above it - the tool surface, the argument rules, and the
error mapping - lives in `platos_engine_mcp.tools` and has no MCP dependency,
so the core's contract can be tested without an MCP client.

The server exposes the core SDK's own tool specifications. It does not re-derive
names, descriptions, or JSON Schemas, and it does not add a write path of its
own: the only way to change state is the core's `propose_delta`, which the
gatekeeper validates and commits.

Everything the server prints on stdout is protocol traffic. Diagnostics go to
stderr.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import mcp.types as types
from mcp.server import stdio
from mcp.server.lowlevel import Server

from . import __version__
from .tools import ToolError, call_tool, tool_specs

SERVER_NAME = "platos-engine-mcp"

#: The identity used when the operator configures none. It is a server-side
#: value; a client can never choose it.
DEFAULT_IDENTITY = "mcp-agent"

#: The default session the engine talks to.
DEFAULT_SESSION_ID = "default"

#: The default mission goal. Operators should set a real goal.
DEFAULT_GOAL = "Answer MCP client requests."

DEFAULT_INSTRUCTIONS = (
    "Plato's Engine exposes one authoritative blackboard. Read state before "
    "reasoning about it, propose structured deltas instead of editing state, "
    "and read a turn's committed deltas before repeating work."
)


def resolve_identity(value: str | None) -> str:
    """Return the server-side agent identity.

    The identity comes from the operator's configuration or the environment,
    never from a tool argument sent by the client.
    """
    identity = value or os.environ.get("PLATO_MCP_AGENT_ID") or DEFAULT_IDENTITY
    if not identity.strip():
        raise SystemExit("the agent identity must not be empty")
    return identity


def resolve_session_id(value: str | None) -> str:
    """Return the session the server talks to."""
    session_id = value or os.environ.get("PLATO_MCP_SESSION_ID") or DEFAULT_SESSION_ID
    if not session_id.strip():
        raise SystemExit("the session id must not be empty")
    return session_id


def resolve_goal(value: str | None) -> str:
    """Return the mission goal for the engine."""
    goal = value or os.environ.get("PLATO_MCP_GOAL") or DEFAULT_GOAL
    if not goal.strip():
        raise SystemExit("the mission goal must not be empty")
    return goal


def _to_tool(spec: dict[str, Any]) -> types.Tool:
    """Convert one core tool specification into an MCP tool."""
    return types.Tool(
        name=spec["name"],
        description=spec["description"],
        input_schema=spec["inputSchema"],
    )


def _dumps(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, default=str)


def create_server(
    sdk: Any,
    *,
    identity: str,
    session_id: str = DEFAULT_SESSION_ID,
    instructions: str = DEFAULT_INSTRUCTIONS,
) -> Server:
    """Create the MCP server for one core SDK instance."""
    specs = tool_specs(sdk)

    async def on_list_tools(
        ctx: Any, params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[_to_tool(spec) for spec in specs])

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            result = await call_tool(
                sdk,
                params.name,
                params.arguments or {},
                identity=identity,
                session_id=session_id,
            )
        except ToolError as exc:
            payload = exc.payload()
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=_dumps(payload))],
                is_error=True,
            )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_dumps(result))],
        )

    return Server(
        SERVER_NAME,
        version=__version__,
        instructions=instructions,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def _serve(runtime: Any, server: Server) -> None:
    """Serve over stdio, then release the engine's transports."""
    try:
        await serve_stdio(server)
    finally:
        await runtime.aclose()


async def serve_stdio(server: Server) -> None:
    """Run the server over stdio until the client disconnects."""
    async with stdio.stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def build_sdk(
    *,
    config_path: str,
    goal: str,
    session_id: str,
) -> tuple[Any, Any]:
    """Build the core runtime and wrap it in the core SDK facade.

    The core is imported here, lazily, so importing this module does not
    require an installed core.
    """
    try:
        from platos_engine.cli import build_runtime, load_config
    except ImportError as exc:
        raise SystemExit(
            "Plato's Engine is not importable. Install it with "
            "'pip install platos-engine-mcp' and make sure the core package "
            "is on the import path."
        ) from exc

    try:
        from platos_engine.sdk import PlatoSDK
    except ImportError as exc:
        raise SystemExit(
            "The installed Plato's Engine does not provide "
            "'platos_engine.sdk.PlatoSDK'. This server needs a core build that "
            "includes the SDK facade."
        ) from exc

    config = load_config(Path(config_path))
    runtime = build_runtime(config, goal=goal)
    sdk = PlatoSDK(
        engine=runtime.engine,
        gatekeeper=runtime.engine.gatekeeper,
        board=runtime.engine.board,
        session_id=session_id,
    )
    return runtime, sdk


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="platos-engine-mcp",
        description=(
            "Serve Plato's Engine to MCP clients over stdio. The server uses the "
            "core's own tool specifications and assigns agent identity on the "
            "server side."
        ),
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("PLATO_MCP_CONFIG", "configs/thor_128gb.yaml"),
        help="Path to the core's engine configuration file.",
    )
    parser.add_argument(
        "--goal",
        default=None,
        help="Mission goal for the engine (env: PLATO_MCP_GOAL).",
    )
    parser.add_argument(
        "--session-id",
        default=None,
        help="Session the engine talks to (env: PLATO_MCP_SESSION_ID).",
    )
    parser.add_argument(
        "--agent-id",
        default=None,
        help=(
            "Server-side agent identity (env: PLATO_MCP_AGENT_ID). Clients cannot "
            "supply this value."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for the stdio server."""
    args = build_parser().parse_args(argv)
    identity = resolve_identity(args.agent_id)
    session_id = resolve_session_id(args.session_id)
    goal = resolve_goal(args.goal)
    runtime, sdk = build_sdk(config_path=args.config, goal=goal, session_id=session_id)
    server = create_server(sdk, identity=identity, session_id=session_id)
    try:
        asyncio.run(_serve(runtime, server))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
