"""An in-process stub of the core's `PlatoSDK` surface.

The stub implements the same methods, request envelopes, response payloads, and
wire errors as the core SDK facade, without contacting a model, a cloud
provider, a container, or the network. It exists so this repository's
transport layer and tool surface can be tested and demonstrated offline while
the core is still developing the facade.

The stub answers the core's contract where the core's corpus states it: the
operations it refuses, the freshness it enforces, the provenance it assigns,
and the code it uses for each. It is a conformance target for the transport,
held against the corpus, not a second implementation of the core: it has no
persistence, no snapshots, no conflict policy, and a board that is a fixture.

The stub returns plain mappings and dataclasses where the core returns pydantic
models. The shapes are the same.
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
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


def fallback_tool_specs() -> list[dict[str, Any]]:
    """Return the specifications generated from the core when it was released.

    The file is written by ``tools/generate_stub_specs.py`` and held against
    the core by the test suite, so the fallback cannot drift from the
    contract without a build going red.
    """
    text = resources.files(__package__).joinpath("stub_specs.json").read_text(encoding="utf-8")
    return json.loads(text)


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
        "seq": 0,
        "mission": {"goal": "Answer MCP client requests."},
        "facts": {},
        "sim_results": {},
        "open_questions": {},
        "notes": {},
        "history": [],
        "complete": True,
    },
    "read_diff": {
        "seq": 0,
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


@lru_cache(maxsize=1)
def _proposal_operations() -> frozenset[str]:
    """Return the operations a proposal may name, as the core publishes them.

    The core's tool schema states the vocabulary. The stand-in reads it from
    the contract it publishes, so it cannot accept an operation the core
    would refuse.
    """
    specs = core_tool_specs() or fallback_tool_specs()
    for spec in specs:
        if spec.get("name") == "propose_delta":
            properties = spec.get("inputSchema", {}).get("properties", {})
            operations = properties.get("op", {}).get("enum") or ()
            return frozenset(str(operation) for operation in operations)
    return frozenset()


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
        #: The board's sequence. The stand-in is a fresh board, like the one
        #: the corpus runs against, so it starts at zero.
        self.seq = 0
        #: The idempotency keys this stand-in has seen, and the text each was
        #: first used with.
        self._idempotency: dict[str, str] = {}

    def tool_specs(self) -> list[dict[str, Any]]:
        """Return the core's tool specifications, or the ones generated from it.

        The stub stands in for the core. When the core is installed, the stub
        publishes the core's own specifications. When it is not, it publishes
        the specifications generated from the core at release time, which the
        test suite holds against the core. Either way a client learns the
        core's contract, never a copy of it that was written by hand.
        """
        specs = core_tool_specs()
        if specs is not None:
            return deepcopy(specs)
        return fallback_tool_specs()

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
        error = self.errors.get(op)
        if error is not None:
            return self._error(envelope, error)
        if op == "submit_turn":
            conflict = self._idempotency_conflict(envelope)
            if conflict is not None:
                return self._error(envelope, conflict)
        payload = self.results.get(op)
        if payload is None:
            payload = self._answer(envelope, op)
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

    def _answer(self, envelope: StubEnvelope, op: str) -> dict[str, Any]:
        """Return the answer for one operation, as the core would give it."""
        if op == "propose_delta":
            return self._proposal_answer(envelope)
        if op == "submit_turn":
            return self._submit_turn_answer(envelope)
        if op == "read_turn":
            return self._read_turn_answer(envelope)
        payload = dict(_RESULTS[op])
        if "seq" in payload:
            payload["seq"] = self.seq
        return payload

    def _proposal_answer(self, envelope: StubEnvelope) -> dict[str, Any]:
        """Return the answer for one proposal, as the core would give it.

        The core decides a proposal. It refuses a proposal that names an
        operation it does not have, refuses one that declares no sequence or
        a sequence other than the board's, and commits the rest with the
        provenance the core assigns rather than the client's.

        The stand-in answers the same way, so a test that runs against it
        sees the answer the corpus states for the core.
        """
        proposal = envelope.payload.get("proposal")
        if not isinstance(proposal, dict):
            proposal = envelope.payload
        op = proposal.get("op")
        if op not in _proposal_operations():
            return self._rejection(
                "invalid_request",
                "terminal",
                f"unknown operation: {op!r}",
                details={"op": op},
            )
        expected = proposal.get("expected_seq")
        if expected is None:
            return self._rejection(
                "validation_rejected",
                "terminal",
                (
                    f"Rejected delta {proposal.get('key')!r}: expected_seq is required, so "
                    "freshness is enforced rather than assumed."
                ),
                details={"reason": "freshness_required"},
            )
        if int(expected) != self.seq:
            return self._rejection(
                "stale_seq",
                "retryable",
                (
                    f"Rejected stale delta {proposal.get('key')!r}: expected board seq "
                    f"{expected}, current seq {self.seq}."
                ),
                details={"expected_seq": expected},
            )
        self.seq += 1
        delta = {
            "seq": self.seq,
            "op": op,
            "key": proposal.get("key"),
            "value": proposal.get("value"),
            "source": "agent",
        }
        return {
            "status": "committed",
            "seq": self.seq,
            "applied": True,
            "delta": delta,
            "error": None,
        }

    def _rejection(
        self,
        code: str,
        retryable: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return a rejected proposal's payload, with the core's wire error."""
        return {
            "status": "rejected",
            "seq": None,
            "applied": None,
            "delta": None,
            "error": {
                "code": code,
                "retryable": retryable,
                "message": message,
                "details": details or {},
                "current_seq": self.seq,
            },
        }

    def _submit_turn_answer(self, envelope: StubEnvelope) -> dict[str, Any]:
        """Return one turn's handle, as the core would give it.

        An idempotency key binds to the request that first used it: the same
        key with the same text returns the same turn, and the same key with
        different text is a conflict, which the core refuses.
        """
        payload = dict(_RESULTS["submit_turn"])
        payload["base_seq"] = self.seq
        key = envelope.idempotency_key or envelope.payload.get("idempotency_key")
        if key:
            self._idempotency.setdefault(str(key), str(envelope.payload.get("text", "")))
        return payload

    def _idempotency_conflict(self, envelope: StubEnvelope) -> StubWireError | None:
        """Return the error when a key is reused for a different request."""
        key = envelope.idempotency_key or envelope.payload.get("idempotency_key")
        if not key:
            return None
        bound = self._idempotency.get(str(key))
        if bound is None or bound == str(envelope.payload.get("text", "")):
            return None
        return StubWireError(
            code="idempotency_conflict",
            retryable="terminal",
            message=f"idempotency key {key!r} was already used for another request",
            details={"idempotency_key": str(key)},
            current_seq=self.seq,
        )

    def _read_turn_answer(self, envelope: StubEnvelope) -> dict[str, Any]:
        """Return one turn's outcome, as the core would give it.

        The core knows the turns it started. A turn it does not know is not
        an error: it is a read that says so, with the code the core uses.
        """
        turn_id = str(envelope.payload.get("turn_id", ""))
        if turn_id != _RESULTS["read_turn"]["turn_id"]:
            return {
                "turn_id": turn_id,
                "status": "unknown",
                "errors": [
                    {
                        "code": "not_found",
                        "retryable": "terminal",
                        "message": f"no turn with id {turn_id!r} is known to this session",
                        "details": {},
                        "current_seq": None,
                    }
                ],
                "final_seq": self.seq,
            }
        payload = dict(_RESULTS["read_turn"])
        payload["final_seq"] = self.seq
        return payload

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
        payload = dict(_RESULTS["read_state"])
        payload["seq"] = self.seq
        return ReadStateResponse(**payload)

    def read_diff(
        self,
        *,
        max_items_per_section: int = 20,
        max_recent_deltas: int = 5,
        max_chars: int = 12000,
    ) -> ReadDiffResponse:
        payload = dict(_RESULTS["read_diff"])
        payload["seq"] = self.seq
        return ReadDiffResponse(**payload)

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
