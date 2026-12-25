"""Tests for the MCP server transport.

The tests use the MCP client against the server object and against a real
stdio subprocess. Neither path contacts a model, a cloud provider, a container,
or the network.
"""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import asynccontextmanager, suppress

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.lowlevel import Server
from mcp.shared.memory import create_client_server_memory_streams

from platos_engine_mcp.server import create_server, resolve_identity, resolve_session_id
from platos_engine_mcp.stub import StubSDK, StubWireError

IDENTITY = "server-agent"


@asynccontextmanager
async def client_session(server: Server):
    """Run one MCP client session against a server object."""
    async with create_client_server_memory_streams() as (client_streams, server_streams):
        task = asyncio.create_task(
            server.run(*server_streams, server.create_initialization_options())
        )
        try:
            async with ClientSession(*client_streams) as session:
                await session.initialize()
                yield session
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


async def test_the_server_lists_the_sdk_tool_specifications() -> None:
    server = create_server(StubSDK(), identity=IDENTITY)

    async with client_session(server) as session:
        listing = await session.list_tools()

    names = [tool.name for tool in listing.tools]
    assert set(names) == {"submit_turn", "read_state", "read_diff", "propose_delta", "read_turn"}
    for tool in listing.tools:
        assert tool.description
        assert tool.input_schema["type"] == "object"


async def test_a_tool_call_returns_the_result_as_json() -> None:
    server = create_server(StubSDK(), identity=IDENTITY)

    async with client_session(server) as session:
        result = await session.call_tool("read_state", {})

    assert not result.is_error
    payload = json.loads(result.content[0].text)
    assert payload["seq"] == 0
    assert payload["session_id"] == "default"


async def test_a_wire_error_is_reported_as_a_tool_error() -> None:
    error = StubWireError(
        code="stale_seq",
        retryable="retryable",
        message="the proposal was based on a stale board sequence",
        current_seq=11,
    )
    server = create_server(StubSDK(errors={"submit_turn": error}), identity=IDENTITY)

    async with client_session(server) as session:
        result = await session.call_tool("submit_turn", {"text": "hello"})

    assert result.is_error
    payload = json.loads(result.content[0].text)
    assert payload["error"]["code"] == "stale_seq"
    assert payload["error"]["retryable"] == "retryable"
    assert payload["error"]["current_seq"] == 11


async def test_the_stdio_transport_completes_a_round_trip() -> None:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "platos_engine_mcp.demo"],
    )

    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            listing = await session.list_tools()
            result = await session.call_tool("read_state", {})

    assert {tool.name for tool in listing.tools} >= {"read_state", "submit_turn"}
    assert not result.is_error
    assert json.loads(result.content[0].text)["seq"] == 0


def test_the_identity_is_server_side() -> None:
    assert resolve_identity("configured-agent") == "configured-agent"
    assert resolve_identity(None) == "mcp-agent"
    assert resolve_session_id("configured-session") == "configured-session"
    assert resolve_session_id(None) == "default"


@pytest.mark.parametrize("field", ["agent_id", "source", "expected_seq"])
def test_the_identity_and_provenance_are_not_client_arguments(field: str) -> None:
    spec = {
        "name": "submit_turn",
        "description": "d",
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
    }
    from platos_engine_mcp.tools import ToolError, build_payload

    with pytest.raises(ToolError) as excinfo:
        build_payload(spec, {"text": "hello", field: "x"})

    assert excinfo.value.payload()["error"]["code"] == "invalid_request"
