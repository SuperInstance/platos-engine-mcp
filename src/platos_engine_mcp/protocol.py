"""Wire-protocol access for the Plato's Engine MCP server.

The core owns `platos_engine.protocol`: it defines `PROTOCOL_VERSION`,
`Envelope`, `WireError`, and the error and retryability vocabularies. This
module re-exports the core's definitions when the installed core provides them
and otherwise falls back to a small local envelope with the same field names.

The fallback exists so the transport layer can be exercised against a stub
before the core publishes the SDK facade. It carries the same field names and
the same protocol version; it is not a second implementation of the contract.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

#: Protocol version used when the installed core does not expose one.
PROTOCOL_VERSION = "1"


@dataclass
class FallbackEnvelope:
    """A local stand-in for the core's `Envelope`.

    The field names, kinds, and defaults mirror `platos_engine.protocol`.
    """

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


def core_protocol() -> Any | None:
    """Return the core's protocol module, or `None` when it is unavailable."""
    try:
        import platos_engine.protocol as core
    except Exception:  # pragma: no cover - depends on the installed core
        return None
    return core


def protocol_version() -> str:
    """Return the protocol version the installed core speaks."""
    core = core_protocol()
    version = getattr(core, "PROTOCOL_VERSION", None) if core is not None else None
    return str(version) if version else PROTOCOL_VERSION


@lru_cache(maxsize=1)
def envelope_class() -> type:
    """Return the core's `Envelope` class, or the local fallback."""
    core = core_protocol()
    envelope = getattr(core, "Envelope", None) if core is not None else None
    return envelope if isinstance(envelope, type) else FallbackEnvelope


def new_envelope_id() -> str:
    """Return a fresh envelope identifier."""
    return uuid.uuid4().hex


def utc_timestamp() -> str:
    """Return the current time as an ISO-8601 UTC string."""
    return datetime.now(UTC).isoformat()


def build_envelope(
    *,
    op: str,
    payload: dict[str, Any] | None = None,
    session_id: str | None = None,
    agent_id: str | None = None,
    causation_id: str | None = None,
    idempotency_key: str | None = None,
    envelope_id: str | None = None,
) -> Any:
    """Build one request envelope for the core SDK.

    The envelope carries the server-side agent identity. A client never
    supplies it.
    """
    return envelope_class()(
        v=protocol_version(),
        id=envelope_id or new_envelope_id(),
        ts=utc_timestamp(),
        kind="request",
        op=op,
        session_id=session_id,
        agent_id=agent_id,
        causation_id=causation_id,
        idempotency_key=idempotency_key,
        payload=dict(payload or {}),
    )
