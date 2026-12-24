"""Integration tests against the real Plato's Engine SDK.

These run only when the core package is importable and provides the SDK
facade. They are the tests that catch a disagreement between the two
repositories, which unit tests against a stub cannot.
"""

from __future__ import annotations

import pytest

sdk_module = pytest.importorskip("platos_engine.sdk", reason="the core SDK is not installed")

from platos_engine.engine import Engine  # noqa: E402
from platos_engine.gatekeeper import Gatekeeper  # noqa: E402
from platos_engine.router import (  # noqa: E402
    RouteAction,
    RouterAssessment,
    RoutingDecision,
)
from platos_engine.sdk import PlatoSDK  # noqa: E402
from platos_engine.state import Blackboard, MissionFrame  # noqa: E402

from platos_engine_mcp.tools import ToolError, call_tool  # noqa: E402

IDENTITY = "peer-1"


class _Router:
    async def route(self, turn: str, board: Blackboard) -> RoutingDecision:
        return RoutingDecision(
            action=RouteAction.LOCAL,
            assessment=RouterAssessment(
                confidence=0.9,
                ambiguity=0.1,
                quantitative=False,
                rationale="integration stub",
            ),
            base_seq=board.seq,
            rule="stub_rule",
        )


class _Responder:
    async def respond(self, turn: str, board: Blackboard) -> str:
        return f"answer at seq {board.seq}"


def make_sdk() -> tuple[PlatoSDK, Blackboard]:
    board = Blackboard(mission=MissionFrame(goal="integration"))
    engine = Engine(
        board=board,
        gatekeeper=Gatekeeper(),
        router=_Router(),
        responder=_Responder(),
    )
    return PlatoSDK(engine=engine, gatekeeper=engine.gatekeeper, board=board), board


async def test_a_turn_reaches_the_core_and_comes_back() -> None:
    sdk, _ = make_sdk()
    started = await call_tool(sdk, "submit_turn", {"text": "hello"}, identity=IDENTITY)
    assert started["status"] == "running"
    assert started["action"] == "local"

    settled = await call_tool(sdk, "read_turn", {"turn_id": started["turn_id"]}, identity=IDENTITY)
    assert settled["status"] == "completed"
    assert settled["answer"] == "answer at seq 0"


async def test_a_flat_proposal_commits_with_core_assigned_provenance() -> None:
    sdk, board = make_sdk()
    result = await call_tool(
        sdk,
        "propose_delta",
        {"op": "set_fact", "key": "k", "value": 1, "expected_seq": 0},
        identity=IDENTITY,
    )
    assert result["status"] == "committed"
    assert result["delta"]["source"] == "agent"
    assert result["delta"]["agent_id"] == IDENTITY
    assert board.facts["k"] == 1


async def test_a_nested_proposal_commits_too() -> None:
    sdk, board = make_sdk()
    result = await call_tool(
        sdk,
        "propose_delta",
        {"proposal": {"op": "set_fact", "key": "k", "value": 1, "expected_seq": 0}},
        identity=IDENTITY,
    )
    assert result["status"] == "committed"
    assert board.facts["k"] == 1


async def test_a_stale_proposal_keeps_the_code_and_the_current_sequence() -> None:
    sdk, board = make_sdk()
    await call_tool(
        sdk,
        "propose_delta",
        {"op": "set_fact", "key": "first", "value": 1, "expected_seq": 0},
        identity=IDENTITY,
    )
    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {"op": "set_fact", "key": "second", "value": 2, "expected_seq": 0},
            identity=IDENTITY,
        )
    error = excinfo.value.payload()["error"]
    assert error["code"] == "stale_seq"
    assert error["retryable"] == "retryable"
    assert error["current_seq"] == board.seq == 1


async def test_a_client_cannot_forge_the_source() -> None:
    sdk, board = make_sdk()
    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {
                "op": "set_fact",
                "key": "k",
                "value": 1,
                "expected_seq": 0,
                "source": "cloud",
            },
            identity=IDENTITY,
        )
    assert excinfo.value.payload()["error"]["code"] == "invalid_request"
    assert board.facts == {}


async def test_the_state_and_diff_tools_read_the_core_board() -> None:
    sdk, _ = make_sdk()
    state = await call_tool(sdk, "read_state", {}, identity=IDENTITY)
    assert state["seq"] == 0
    assert state["mission"]["goal"] == "integration"

    diff = await call_tool(sdk, "read_diff", {}, identity=IDENTITY)
    assert diff["seq"] == 0
    assert diff["complete"] is True


async def test_a_nested_proposal_carrying_provenance_is_refused_before_the_core() -> None:
    """The nested spelling refused provenance only by accident.

    The server's own stub lists the source and the writer identity among
    the schema properties, so the nested proposal survived the filter and the
    guard saw it. The core's real schema does not list them, so against the
    real core the nested provenance was dropped silently and the proposal
    committed. The guard now reads the arguments as the client sent them.
    """
    sdk, board = make_sdk()
    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {
                "proposal": {
                    "op": "set_fact",
                    "key": "k",
                    "value": 1,
                    "expected_seq": 0,
                    "source": "cloud",
                }
            },
            identity=IDENTITY,
        )
    assert excinfo.value.payload()["error"]["details"]["refused"] == ["source"]
    assert board.facts == {}
