"""Tests for the tool surface.

The stub SDK implements the core's SDK surface, so these tests exercise the
server's own behavior - argument rules, identity handling, and error mapping -
without a model, a network, or Docker.
"""

from __future__ import annotations

import pytest

from platos_engine_mcp.stub import StubSDK, StubWireError
from platos_engine_mcp.tools import ToolError, build_payload, call_tool, tool_specs, validate_specs

IDENTITY = "server-agent"


async def test_submit_turn_forwards_text_and_the_server_identity() -> None:
    sdk = StubSDK()

    result = await call_tool(sdk, "submit_turn", {"text": "hello"}, identity=IDENTITY)

    assert result["turn_id"] == "turn-0001"
    assert result["status"] == "running"
    envelope = sdk.calls[-1]
    assert envelope.op == "submit_turn"
    assert envelope.payload == {"text": "hello"}
    assert envelope.agent_id == IDENTITY
    assert envelope.kind == "request"


async def test_read_state_returns_the_authoritative_snapshot() -> None:
    sdk = StubSDK()

    result = await call_tool(sdk, "read_state", {}, identity=IDENTITY)

    assert result["seq"] == 3
    assert result["session_id"] == "default"
    assert sdk.calls[-1].op == "read_state"


async def test_read_diff_forwards_its_bounds() -> None:
    sdk = StubSDK()

    result = await call_tool(
        sdk,
        "read_diff",
        {"max_items_per_section": 5, "max_recent_deltas": 2, "max_chars": 4096},
        identity=IDENTITY,
    )

    assert result["complete"] is True
    assert sdk.calls[-1].payload == {
        "max_items_per_section": 5,
        "max_recent_deltas": 2,
        "max_chars": 4096,
    }


async def test_propose_delta_forwards_the_proposal() -> None:
    sdk = StubSDK()
    proposal = {
        "op": "record_fact",
        "key": "k",
        "value": 1,
        "confidence": 0.9,
        "evidence_ref": "turn-0001",
        "expected_seq": 0,
    }

    result = await call_tool(sdk, "propose_delta", {"proposal": proposal}, identity=IDENTITY)

    assert result["status"] == "committed"
    assert result["applied"] is True
    envelope = sdk.calls[-1]
    # A nested proposal is flattened into the payload, exactly as the server
    # flattens it when the core's own schema is the contract.
    assert envelope.payload == proposal
    assert envelope.agent_id == IDENTITY


async def test_read_turn_returns_the_turn_outcome() -> None:
    sdk = StubSDK()

    result = await call_tool(sdk, "read_turn", {"turn_id": "turn-0001"}, identity=IDENTITY)

    assert result["status"] == "completed"
    assert result["final_seq"] == 4
    assert sdk.calls[-1].payload == {"turn_id": "turn-0001"}


async def test_a_retryable_wire_error_keeps_its_code_and_current_seq() -> None:
    error = StubWireError(
        code="stale_seq",
        retryable="retryable",
        message="the proposal was based on a stale board sequence",
        current_seq=7,
    )
    sdk = StubSDK(errors={"submit_turn": error})

    with pytest.raises(ToolError) as excinfo:
        await call_tool(sdk, "submit_turn", {"text": "hello"}, identity=IDENTITY)

    payload = excinfo.value.payload()["error"]
    assert payload["code"] == "stale_seq"
    assert payload["retryable"] == "retryable"
    assert payload["message"] == "the proposal was based on a stale board sequence"
    assert payload["current_seq"] == 7


async def test_a_rejected_proposal_is_reported_as_a_tool_error() -> None:
    rejection = {
        "status": "rejected",
        "seq": None,
        "applied": False,
        "delta": None,
        "error": {
            "code": "validation_rejected",
            "retryable": "terminal",
            "message": "the proposal was rejected by the gatekeeper",
            "details": {"reason": "unknown op"},
            "current_seq": 3,
        },
    }
    sdk = StubSDK(results={"propose_delta": rejection})

    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {"proposal": {"op": "nope", "key": "k", "value": 1, "expected_seq": 0}},
            identity=IDENTITY,
        )

    payload = excinfo.value.payload()
    assert payload["error"]["code"] == "validation_rejected"
    assert payload["error"]["retryable"] == "terminal"
    assert payload["error"]["current_seq"] == 3
    assert payload["result"]["status"] == "rejected"


async def test_a_client_cannot_supply_the_agent_identity() -> None:
    sdk = StubSDK()

    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "submit_turn",
            {"text": "hello", "agent_id": "impostor"},
            identity=IDENTITY,
        )

    error = excinfo.value.payload()["error"]
    assert error["code"] == "invalid_request"
    assert error["details"]["refused"] == ["agent_id"]
    assert sdk.calls == []


@pytest.mark.parametrize("field", ["source", "agent_id"])
async def test_a_client_cannot_supply_provenance(field: str) -> None:
    sdk = StubSDK()

    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {"proposal": {"op": "record_fact", "key": "k", "value": 1, field: "x"}},
            identity=IDENTITY,
        )

    assert excinfo.value.payload()["error"]["details"]["refused"] == [field]
    assert sdk.calls == []


async def test_an_unknown_argument_is_rejected() -> None:
    sdk = StubSDK()

    with pytest.raises(ToolError) as excinfo:
        await call_tool(sdk, "submit_turn", {"text": "hello", "nope": 1}, identity=IDENTITY)

    error = excinfo.value.payload()["error"]
    assert error["code"] == "invalid_request"
    assert error["details"]["unknown"] == ["nope"]


async def test_an_unknown_tool_is_rejected() -> None:
    sdk = StubSDK()

    with pytest.raises(ToolError) as excinfo:
        await call_tool(sdk, "not_a_tool", {}, identity=IDENTITY)

    assert excinfo.value.payload()["error"]["code"] == "invalid_request"


def test_the_tool_specs_are_unique_and_complete() -> None:
    specs = tool_specs(StubSDK())

    names = [spec["name"] for spec in specs]
    assert len(names) == len(set(names))
    assert set(names) == {"submit_turn", "read_state", "read_diff", "propose_delta", "read_turn"}
    for spec in specs:
        assert isinstance(spec["name"], str) and spec["name"]
        assert isinstance(spec["description"], str) and spec["description"]
        assert isinstance(spec["inputSchema"], dict)
        assert spec["inputSchema"]["type"] == "object"


def test_duplicate_tool_specs_are_rejected() -> None:
    spec = {"name": "x", "description": "d", "inputSchema": {"type": "object"}}

    with pytest.raises(ValueError):
        validate_specs([spec, dict(spec)])


def test_a_tool_spec_without_a_schema_is_rejected() -> None:
    with pytest.raises(ValueError):
        validate_specs([{"name": "x", "description": "d"}])


def test_the_payload_only_carries_declared_properties() -> None:
    spec = {
        "name": "read_turn",
        "description": "d",
        "inputSchema": {"type": "object", "properties": {"turn_id": {"type": "string"}}},
    }

    payload = build_payload(spec, {"turn_id": "turn-0001"})

    assert payload == {"turn_id": "turn-0001"}


async def test_a_proposal_must_declare_the_sequence_it_was_based_on() -> None:
    sdk = StubSDK()

    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {"proposal": {"op": "record_fact", "key": "k", "value": 1}},
            identity=IDENTITY,
        )

    error = excinfo.value.payload()["error"]
    # The core owns this rule, and it answers "validation_rejected".
    assert error["code"] == "validation_rejected"
    assert error["details"]["reason"] == "freshness_required"


def test_the_stub_publishes_the_core_specifications_when_the_core_is_installed() -> None:
    """A client that reads the demo's tool list learns the core's contract.

    The stub carried its own hand-written copy of the schemas, and it had
    drifted: it advertised a different propose_delta than the core, so a
    client that read the demo learned a different contract from a client that
    read the real server.
    """
    from platos_engine.sdk import core_tool_specs

    assert StubSDK().tool_specs() == core_tool_specs()


async def test_a_proposal_with_a_null_sequence_is_refused_as_the_core_refuses_it() -> None:
    """A null sequence is a missing sequence.

    The core reads a null sequence as no sequence, and refuses the proposal
    with "validation_rejected". The stub refuses it for the same reason, so a
    test that runs against the stub sees the answer the corpus states for the
    real core.
    """
    sdk = StubSDK()

    with pytest.raises(ToolError) as excinfo:
        await call_tool(
            sdk,
            "propose_delta",
            {"proposal": {"op": "record_fact", "key": "k", "value": 1, "expected_seq": None}},
            identity=IDENTITY,
        )

    error = excinfo.value.payload()["error"]
    assert error["code"] == "validation_rejected"
    assert error["details"]["reason"] == "freshness_required"
    assert len(sdk.calls) == 1


async def test_a_proposal_may_carry_the_sequence_it_was_based_on() -> None:
    sdk = StubSDK()

    result = await call_tool(
        sdk,
        "propose_delta",
        {"proposal": {"op": "record_fact", "key": "k", "value": 1, "expected_seq": 3}},
        identity=IDENTITY,
    )

    assert result is not None
    assert sdk.calls
