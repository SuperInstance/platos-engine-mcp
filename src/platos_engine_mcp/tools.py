"""Tool surface for the Plato's Engine MCP server.

The core SDK owns the contract. `PlatoSDK.tool_specs()` returns the tool names
and JSON Schemas, and `PlatoSDK.dispatch(envelope)` executes one operation for
a request envelope. This module forwards client arguments to the SDK and maps
the SDK's wire errors onto MCP tool errors without losing the error code, the
retryability, or the board sequence number.

Two rules are enforced here rather than in the transport:

* The agent identity comes from the server, never from a client argument.
* Provenance (source, writer identity, and freshness) is assigned by the core,
  so a client cannot supply it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .protocol import build_envelope

#: Fields that carry provenance. The core assigns the source and the writer
#: identity; a client may never supply them.
ASSIGNED_PROVENANCE_KEYS = frozenset({"source", "agent_id"})

#: The freshness declaration a client must supply: the board sequence it read.
#: The core verifies it and rejects the proposal if the board has advanced.
#: The server never invents it, because only the reader knows it, and it does
#: not refuse it either: the core owns that rule, and it answers with the
#: sequence a client needs to rebuild the proposal.
#: The operation that carries a client-authored proposal.
PROPOSE_OP = "propose_delta"

#: The error code used for requests rejected before they reach the core.
INVALID_REQUEST = "invalid_request"

#: The error code used when the SDK fails without a wire error.
INTERNAL = "internal"


@dataclass(frozen=True)
class WireErrorInfo:
    """A locally generated stand-in for the core's `WireError`."""

    code: str
    retryable: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    current_seq: int | None = None


class ToolError(Exception):
    """An MCP tool error that carries the core's wire error verbatim.

    The payload keeps `code`, `retryable`, `message`, `details`, and
    `current_seq` so a client can decide whether the call is worth retrying.
    """

    def __init__(self, error: Any, *, extra: dict[str, Any] | None = None) -> None:
        self.error = error
        self.extra = dict(extra or {})
        super().__init__(str(_field(error, "message", "unknown error")))

    def payload(self) -> dict[str, Any]:
        """Return the JSON-serializable error payload for an MCP tool error."""
        payload: dict[str, Any] = {
            "error": {
                "code": str(_field(self.error, "code", INTERNAL)),
                "retryable": str(_field(self.error, "retryable", "terminal")),
                "message": str(_field(self.error, "message", "unknown error")),
                "details": dict(_field(self.error, "details", {}) or {}),
                "current_seq": _field(self.error, "current_seq", None),
            }
        }
        payload.update(self.extra)
        return payload


def _field(error: Any, name: str, default: Any = None) -> Any:
    """Read one field from a wire error, whether it is a model or a mapping."""
    if isinstance(error, dict):
        value = error.get(name)
    else:
        value = getattr(error, name, None)
    return default if value is None else value


def _invalid_request(message: str, *, details: dict[str, Any] | None = None) -> ToolError:
    return ToolError(
        WireErrorInfo(
            code=INVALID_REQUEST,
            retryable="terminal",
            message=message,
            details=details or {},
        )
    )


def tool_specs(sdk: Any) -> list[dict[str, Any]]:
    """Return the SDK's tool specifications after validating their shape."""
    specs = list(sdk.tool_specs())
    validate_specs(specs)
    return specs


def validate_specs(specs: list[dict[str, Any]]) -> None:
    """Fail closed when the SDK's tool specifications are unusable.

    Every specification must carry a unique name, a description, and an
    `inputSchema`. A malformed specification is a server configuration error,
    not something to paper over at request time.
    """
    seen: set[str] = set()
    for spec in specs:
        if not isinstance(spec, dict):
            raise ValueError("tool specification must be a mapping")
        name = spec.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("tool specification is missing a name")
        if name in seen:
            raise ValueError(f"duplicate tool specification: {name}")
        seen.add(name)
        description = spec.get("description")
        if not isinstance(description, str) or not description:
            raise ValueError(f"tool specification {name!r} is missing a description")
        schema = spec.get("inputSchema")
        if not isinstance(schema, dict) or "type" not in schema:
            raise ValueError(f"tool specification {name!r} is missing an inputSchema")


def build_payload(spec: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate client arguments against the SDK's schema and build the payload.

    Unknown arguments are rejected rather than forwarded: the SDK owns the
    contract, and a silent drop would hide a client's mistake.
    """
    if not isinstance(arguments, dict):
        raise _invalid_request("tool arguments must be an object")

    provenance = sorted(set(arguments) & ASSIGNED_PROVENANCE_KEYS)
    if provenance:
        raise _invalid_request(
            "the core assigns the source and the writer identity; "
            f"the server refuses client-supplied field(s): {', '.join(provenance)}",
            details={"refused": provenance},
        )

    properties = spec.get("inputSchema", {}).get("properties") or {}
    allowed = set(properties)
    if spec["name"] == PROPOSE_OP:
        # A proposal may be given flat or nested under a "proposal" key.
        allowed.add("proposal")
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        raise _invalid_request(
            f"unknown argument(s) for tool {spec['name']!r}: {', '.join(unknown)}",
            details={"unknown": unknown},
        )

    # The guard reads the arguments as the client sent them, before the
    # nested proposal is flattened into the payload. Guarding the flattened
    # payload could not see a nested proposal at all, because the flattening
    # had already dropped it.
    _guard_proposal(spec, arguments)

    payload = {key: value for key, value in arguments.items() if key in properties}
    if spec["name"] == PROPOSE_OP:
        nested = arguments.get("proposal")
        if isinstance(nested, dict):
            payload.update({key: value for key, value in nested.items() if key in properties})
    return payload


def _guard_proposal(spec: dict[str, Any], payload: dict[str, Any]) -> None:
    """Refuse forged provenance.

    A proposal may be nested under a "proposal" key or carried directly in
    the payload, so both shapes are checked. The source and the writer
    identity are assigned by the core and must not be supplied.

    The freshness declaration is deliberately not checked here. The core
    refuses a proposal that does not say which board sequence it was based on,
    and it answers "validation_rejected" with the sequence a client needs to
    rebuild the proposal. A refusal of this server's own would carry a
    different code and no sequence, and a client would then have two
    vocabularies for one fact.
    """
    op = spec.get("op") or spec["name"]
    if op != PROPOSE_OP:
        return
    nested = payload.get("proposal")
    bodies = [body for body in (nested, payload) if isinstance(body, dict)]
    for body in bodies:
        offending = sorted(set(body) & ASSIGNED_PROVENANCE_KEYS)
        if offending:
            raise _invalid_request(
                "a proposal may not carry provenance; the core assigns the source "
                f"and the writer identity: {', '.join(offending)}",
                details={"refused": offending},
            )


def _unwrap(envelope: Any) -> dict[str, Any]:
    """Turn an SDK response envelope into a tool result, or raise a tool error."""
    kind = getattr(envelope, "kind", None)
    if kind == "response":
        payload = getattr(envelope, "payload", None) or {}
        if not isinstance(payload, dict):
            return {"result": payload}
        if set(payload) == {"result"} and isinstance(payload["result"], dict):
            return dict(payload["result"])
        return dict(payload)
    if kind == "error":
        error = getattr(envelope, "error", None)
        if error is None:
            raise ToolError(
                WireErrorInfo(
                    code=INTERNAL,
                    retryable="terminal",
                    message="the core returned an error envelope without a wire error",
                )
            )
        raise ToolError(error)
    raise ToolError(
        WireErrorInfo(
            code=INVALID_REQUEST,
            retryable="terminal",
            message=f"the core returned an unexpected envelope kind: {kind!r}",
        )
    )


async def call_tool(
    sdk: Any,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    identity: str,
    session_id: str = "default",
) -> dict[str, Any]:
    """Execute one tool through the core SDK.

    The call is routed through `dispatch`, so the SDK's own operation table
    decides what an operation does. A rejected proposal is reported as a tool
    error, and the rejection is preserved next to the wire error.
    """
    specs = {spec["name"]: spec for spec in tool_specs(sdk)}
    spec = specs.get(name)
    if spec is None:
        raise _invalid_request(f"unknown tool: {name}")

    payload = build_payload(spec, arguments or {})
    envelope = build_envelope(
        op=str(spec.get("op") or name),
        payload=payload,
        session_id=session_id,
        agent_id=identity,
    )

    try:
        response = await sdk.dispatch(envelope)
    except ToolError:
        raise
    except Exception as exc:  # pragma: no cover - defensive; depends on the core
        raise ToolError(
            WireErrorInfo(
                code=INTERNAL,
                retryable="terminal",
                message=f"the core SDK failed without a wire error: {exc}",
            )
        ) from exc

    result = _unwrap(response)
    wire_error = result.get("error") if isinstance(result, dict) else None
    if wire_error:
        raise ToolError(wire_error, extra={"result": result})
    return result
