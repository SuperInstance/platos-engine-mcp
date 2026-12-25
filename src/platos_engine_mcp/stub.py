"""An in-process stub of the core's `PlatoSDK` surface.

The stub implements the same methods, request envelopes, response payloads, and
wire errors as the core SDK facade, without contacting a model, a cloud
provider, a container, or the network. It exists so this repository's
transport layer and tool surface can be tested and demonstrated offline while
the core is still developing the facade.

The stub returns plain mappings and dataclasses where the core returns pydantic
models. The shapes are the same.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from .protocol import PROTOCOL_VERSION, protocol_version


@dataclass
class StubWireError:
    """A wire error with the core's field names."""

    code: str
    retryable: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    current_seq: int | None = None


@dataclass
class StubEnvelope:
    """An envelope with the core's field names."""

    v: str = PROTOCOL_VERSION
    id: str = ""
    ts: str = ""
    kind: str = "request"
    op: str | None = None
    session_id: str | None = None
    agent_id: str | None = None
    causation_id: str | None = None
    idempotency_key: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    error: Any = None


@dataclass
class SubmitTurnResponse:
    turn_id: str
    status: str
    action: str
    rule: str
    base_seq: int
    filler_phrase: str | None = None


@dataclass
class ReadStateResponse:
    session_id: str
    seq: int
    mission: dict[str, Any]
    facts: dict[str, Any]
    sim_results: dict[str, Any]
    open_questions: dict[str, Any]
    notes: dict[str, Any]
    history: list[dict[str, Any]]
    complete: bool


@dataclass
class ReadDiffResponse:
    seq: int
    projected: dict[str, Any]
    recent_deltas: list[dict[str, Any]]
    omitted: dict[str, Any]
    complete: bool


@dataclass
class ProposeDeltaResponse:
    status: str
    seq: int | None = None
    applied: bool | None = None
    delta: dict[str, Any] | None = None
    error: StubWireError | None = None


@dataclass
class ReadTurnResponse:
    turn_id: str
    status: str
    answer: str | None = None
    committed: list[dict[str, Any]] = field(default_factory=list)
    errors: list[StubWireError] = field(default_factory=list)
    final_seq: int = 0


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "submit_turn",
        "description": "Submit one user turn to the engine and return the turn handle.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The user turn to submit."},
                "idempotency_key": {
                    "type": "string",
                    "description": "Optional key that makes a repeated submission idempotent.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_state",
        "description": "Read the authoritative blackboard state for the session.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_diff",
        "description": "Read the bounded state projection and recent committed deltas.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_items_per_section": {"type": "integer", "minimum": 0},
                "max_recent_deltas": {"type": "integer", "minimum": 0},
                "max_chars": {"type": "integer", "minimum": 128},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_delta",
        "description": (
            "Propose one structured delta for the gatekeeper to validate and commit. "
            "Provenance is assigned by the core."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "proposal": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string"},
                        "key": {"type": "string"},
                        "value": {},
                        "confidence": {"type": "number"},
                        "evidence_ref": {"type": "string"},
                    },
                    "additionalProperties": False,
                }
            },
            "required": ["proposal"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_turn",
        "description": "Read the status, answer, and committed deltas of one turn.",
        "inputSchema": {
            "type": "object",
            "properties": {"turn_id": {"type": "string"}},
            "required": ["turn_id"],
            "additionalProperties": False,
        },
    },
]

_RESULTS: dict[str, dict[str, Any]] = {
    "submit_turn": {
        "turn_id": "turn-0001",
        "status": "running",
        "action": "local",
        "rule": "default",
        "base_seq": 3,
        "filler_phrase": None,
    },
    "read_state": {
        "session_id": "default",
        "seq": 3,
        "mission": {"goal": "Answer MCP client requests."},
        "facts": {},
        "sim_results": {},
        "open_questions": {},
        "notes": {},
        "history": [],
        "complete": False,
    },
    "read_diff": {
        "seq": 3,
        "projected": {"mission": {"goal": "Answer MCP client requests."}, "facts": {}},
        "recent_deltas": [],
        "omitted": {"facts": 0, "history": 0},
        "complete": True,
    },
    "propose_delta": {
        "status": "committed",
        "seq": 4,
        "applied": True,
        "delta": {"seq": 4, "op": "record_fact", "key": "k"},
        "error": None,
    },
    "read_turn": {
        "turn_id": "turn-0001",
        "status": "completed",
        "answer": "Acknowledged.",
        "committed": [{"seq": 4, "op": "record_fact", "key": "k"}],
        "errors": [],
        "final_seq": 4,
    },
}


def core_tool_specs() -> list[dict[str, Any]] | None:
    """Return the core's tool specifications, or None when it is not installed.

    The core owns the contract. A stand-in that publishes a hand-written copy
    of it teaches a client something the core does not say.
    """
    try:
        from platos_engine.sdk import core_tool_specs as specs
    except Exception:  # pragma: no cover - depends on the installed core
        return None
    return specs()


class StubSDK:
    """A stub of the core's `PlatoSDK` facade.

    Every result is deterministic and local. The stub records the envelopes it
    receives so tests can assert what the server sent.
    """

    def __init__(
        self,
        *,
        results: dict[str, dict[str, Any]] | None = None,
        errors: dict[str, StubWireError] | None = None,
    ) -> None:
        self.results = deepcopy(results) if results else {}
        self.errors = dict(errors or {})
        self.calls: list[StubEnvelope] = []

    def tool_specs(self) -> list[dict[str, Any]]:
        """Return the core's tool specifications, or this stub's own copy.

        The stub stands in for the core. When the core is installed, the stub
        publishes the core's own specifications, so a client learns one
        contract rather than two, and the stub's schemas cannot drift from
        the core's.
        """
        specs = core_tool_specs()
        if specs is not None:
            return deepcopy(specs)
        return deepcopy(TOOL_SPECS)

    async def dispatch(self, envelope: StubEnvelope) -> StubEnvelope:
        self.calls.append(envelope)
        if envelope.kind != "request":
            return self._error(
                envelope,
                StubWireError(
                    code="invalid_request",
                    retryable="terminal",
                    message=f"only request envelopes are supported, got {envelope.kind!r}",
                ),
            )
        if envelope.v != protocol_version():
            return self._error(
                envelope,
                StubWireError(
                    code="unsupported_version",
                    retryable="terminal",
                    message=f"unsupported protocol version: {envelope.v!r}",
                ),
            )
        op = envelope.op or ""
        if op not in _RESULTS:
            return self._error(
                envelope,
                StubWireError(
                    code="invalid_request",
                    retryable="terminal",
                    message=f"unknown operation: {op!r}",
                ),
            )
        if op == "propose_delta":
            refusal = self._missing_freshness(envelope)
            if refusal is not None:
                return refusal
        error = self.errors.get(op)
        if error is not None:
            return self._error(envelope, error)
        payload = self.results.get(op, _RESULTS[op])
        return StubEnvelope(
            v=envelope.v,
            id=envelope.id,
            ts=envelope.ts,
            kind="response",
            op=op,
            session_id=envelope.session_id,
            agent_id=envelope.agent_id,
            causation_id=envelope.causation_id,
            payload=deepcopy(payload),
        )

    def _missing_freshness(self, envelope: StubEnvelope) -> StubEnvelope | None:
        """Refuse a proposal that does not declare the sequence it was based on.

        The core refuses such a proposal and answers "validation_rejected".
        The stub mirrors the core, so a test that runs against the stub sees
        the same answer as one that runs against the core.

        A null sequence is a missing sequence. The core reads a null sequence
        as no sequence at all, and refuses the proposal, so the stub refuses
        it too.
        """
        proposal = envelope.payload.get("proposal")
        if not isinstance(proposal, dict):
            proposal = envelope.payload
        if proposal.get("expected_seq") is not None:
            return None
        return self._error(
            envelope,
            StubWireError(
                code="validation_rejected",
                retryable="terminal",
                message=(
                    "Rejected delta: expected_seq is required, so freshness is enforced "
                    "rather than assumed."
                ),
                details={"reason": "freshness_required"},
            ),
        )

    async def submit_turn(
        self,
        text: str,
        *,
        agent_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> SubmitTurnResponse:
        payload = await self._dispatch_payload(
            "submit_turn",
            {"text": text, "idempotency_key": idempotency_key},
            agent_id=agent_id,
        )
        return SubmitTurnResponse(**payload)

    def read_state(self) -> ReadStateResponse:
        return ReadStateResponse(**_RESULTS["read_state"])

    def read_diff(
        self,
        *,
        max_items_per_section: int = 20,
        max_recent_deltas: int = 5,
        max_chars: int = 12000,
    ) -> ReadDiffResponse:
        return ReadDiffResponse(**_RESULTS["read_diff"])

    async def propose_delta(
        self, proposal: dict[str, Any], *, agent_id: str
    ) -> ProposeDeltaResponse:
        payload = await self._dispatch_payload(
            "propose_delta", {"proposal": proposal}, agent_id=agent_id
        )
        error = payload.get("error")
        return ProposeDeltaResponse(
            status=payload["status"],
            seq=payload.get("seq"),
            applied=payload.get("applied"),
            delta=payload.get("delta"),
            error=StubWireError(**error) if isinstance(error, dict) else None,
        )

    async def read_turn(self, turn_id: str) -> ReadTurnResponse:
        payload = await self._dispatch_payload("read_turn", {"turn_id": turn_id})
        errors = payload.get("errors") or []
        return ReadTurnResponse(
            turn_id=payload["turn_id"],
            status=payload["status"],
            answer=payload.get("answer"),
            committed=payload.get("committed") or [],
            errors=[StubWireError(**item) for item in errors],
            final_seq=payload.get("final_seq", 0),
        )

    async def _dispatch_payload(
        self,
        op: str,
        payload: dict[str, Any],
        *,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        envelope = StubEnvelope(
            v=protocol_version(),
            id="stub",
            ts="1970-01-01T00:00:00+00:00",
            kind="request",
            op=op,
            agent_id=agent_id,
            payload=payload,
        )
        response = await self.dispatch(envelope)
        if response.kind != "response":
            raise response.error
        return response.payload

    def _error(self, envelope: StubEnvelope, error: StubWireError) -> StubEnvelope:
        return StubEnvelope(
            v=envelope.v,
            id=envelope.id,
            ts=envelope.ts,
            kind="error",
            op=envelope.op,
            session_id=envelope.session_id,
            agent_id=envelope.agent_id,
            causation_id=envelope.causation_id,
            error=error,
        )
