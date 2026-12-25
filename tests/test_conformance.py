"""This server against the core's conformance corpus.

The corpus lives in the core: it states the answer each request must get, and
the core is what decides. This server is one of the transports in front of the
core, so it runs the corpus through its own path and checks the answer.

A disagreement between the two repositories is invisible to either one's own
tests, because each of them talks to the core and never to the other. This is
the test that sees it.


The core is a hard dependency of this repository, so it is imported rather
than skipped: a suite that quietly checks nothing is the failure this
repository's tests exist to catch.
"""

from __future__ import annotations

import pytest
from platos_engine.conformance import (
    cases,
    check,
    from_tool_result,
    gatekeeper_options,
)
from platos_engine.engine import Engine
from platos_engine.gatekeeper import Gatekeeper
from platos_engine.router import (
    RouteAction,
    RouterAssessment,
    RoutingDecision,
)
from platos_engine.sdk import PlatoSDK
from platos_engine.state import Blackboard, MissionFrame

from platos_engine_mcp.tools import ToolError, call_tool

IDENTITY = "peer-1"


class _Router:
    """A router that decides locally. No model is contacted."""

    async def route(self, turn: str, board: Blackboard) -> RoutingDecision:
        return RoutingDecision(
            action=RouteAction.LOCAL,
            assessment=RouterAssessment(
                confidence=0.9,
                ambiguity=0.1,
                quantitative=False,
                rationale="conformance router",
            ),
            base_seq=board.seq,
            rule="conformance_rule",
        )


class _Responder:
    """A responder that answers from the board. No model is contacted."""

    async def respond(self, turn: str, board: Blackboard) -> str:
        return f"answer at seq {board.seq}"


def make_sdk(entry: dict) -> PlatoSDK:
    """Return an SDK over a fresh board, with the configuration the case states."""
    board = Blackboard(mission=MissionFrame(goal="conformance"))
    engine = Engine(
        board=board,
        gatekeeper=Gatekeeper(**gatekeeper_options(entry)),
        router=_Router(),
        responder=_Responder(),
    )
    return PlatoSDK(engine=engine, gatekeeper=engine.gatekeeper, board=board)


async def _run(entry: dict) -> list[dict]:
    """Run one corpus case through this server and normalize the answers."""
    sdk = make_sdk(entry)
    for step in entry.get("prelude", []):
        await call_tool(sdk, step["op"], step.get("arguments", {}), identity=IDENTITY)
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
async def test_the_server_gives_the_answer_the_corpus_states(entry: dict) -> None:
    failures = check(await _run(entry), entry, transport="mcp")
    assert not failures, f"{entry['name']}: " + "; ".join(failures)
