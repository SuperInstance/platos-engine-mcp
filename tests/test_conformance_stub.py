"""The stand-in answers the corpus the way the core does.

The corpus states the answer each request must get, and the core is what
decides. The stub stands in for the core when the core is not installed, so
the stand-in's answers are held against the same corpus: a stand-in that
committed a stale proposal, or answered an unknown operation as if it were
fine, would teach a client something the core does not say.

This is the fidelity number as a test. It was seven disagreements out of
thirteen; it is zero now, and the next change that breaks it says so.
"""

from __future__ import annotations

import pytest
from platos_engine.conformance import cases, check, from_tool_result

from platos_engine_mcp.stub import StubSDK
from platos_engine_mcp.tools import ToolError, call_tool

IDENTITY = "peer-1"


async def _run(entry: dict) -> list[dict]:
    """Run one corpus case through this server against the stand-in."""
    sdk = StubSDK()
    for step in entry.get("prelude", []):
        try:
            await call_tool(sdk, step["op"], step.get("arguments", {}), identity=IDENTITY)
        except ToolError:
            pass
    count = int((entry.get("expect", {}).get("repeat") or {}).get("count", 1))
    replies: list[dict] = []
    for _ in range(count):
        try:
            result = await call_tool(
                sdk, entry["op"], entry.get("arguments", {}), identity=IDENTITY
            )
        except ToolError as error:
            replies.append(from_tool_result(error, op=entry["op"]))
        else:
            replies.append(from_tool_result(result, op=entry["op"]))
    return replies


@pytest.mark.parametrize("entry", cases(), ids=lambda entry: entry["name"])
async def test_the_stand_in_answers_the_corpus_the_way_the_core_does(entry: dict) -> None:
    failures = check(await _run(entry), entry, transport="mcp")
    assert not failures, f"{entry['name']}: " + "; ".join(failures)
