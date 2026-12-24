"""Offline stdio demonstration of the MCP server.

This runs the real JSON-RPC transport against the in-process stub SDK. It
contacts no model, no cloud provider, no container, and no network service, it
writes no state, and it proves nothing about a live engine.
"""

from __future__ import annotations

import asyncio
import sys

from .server import create_server, serve_stdio
from .stub import StubSDK


async def _serve() -> None:
    server = create_server(StubSDK(), identity="demo-agent", session_id="demo")
    await serve_stdio(server)


def main(argv: list[str] | None = None) -> int:
    """Serve the stub-backed server over stdio."""
    try:
        asyncio.run(_serve())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
