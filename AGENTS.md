# AGENTS.md

Rules for any agent or contributor modifying **Plato's Engine MCP**:

1. **The core owns the contract.** Tool names, descriptions, and JSON Schemas come from `PlatoSDK.tool_specs()`. Never re-derive them, never hand-write a schema, and never add a tool that the core does not implement. The stub publishes the core's own specifications when the core is installed, and the specifications generated from the core (`tools/generate_stub_specs.py`) when it is not. Never write a schema by hand: regenerate the file and let the test suite hold it against the core.
2. **Preserve the one-writer rule.** This server adds no write path. The only way to change state is the core's `propose_delta`, which the `Gatekeeper` validates and commits. A tool must never mutate the board, the gatekeeper, or a snapshot directly.
3. **Provenance is not the model's to assign.** The core sets the source and the writer identity. Refuse client-supplied `source` and `agent_id`, at the top level and inside a proposal. Freshness is not provenance: `expected_seq` is the board sequence the client read, so the client supplies it and the core verifies it. Do not refuse it here, and do not invent it.
4. **The identity is the server's.** `agent_id` comes from the server's own configuration. A client-supplied identity is an `invalid_request`, not an override.
5. **Never swallow an error.** The core's wire error keeps its `code`, its `retryability`, its `message`, and its `current_seq` in the MCP error payload. Do not replace a failure with free text, and do not retry on the client's behalf.
6. **Keep the dependency boundary.** The `mcp` package belongs in `server.py` and nowhere else. The core must not gain an MCP dependency, and this repository must not grow a dependency graph the core does not need.
7. **The MCP SDK is a sibling, not a fork.** Do not modify the core checkout from this repository, and do not vendor core code. The core's repository is read-only from here.
8. **Separate target from measurement.** This server proves transport, the tool surface, and error mapping. It does not prove a live model request, a cloud call, a cache hit, a latency number, or hardware behavior. Do not claim any of those from a mocked or stubbed test.
9. **Do not expose secrets or trigger unapproved cost.** Never commit `.env` files, credentials, or traces. Cloud escalation stays disabled by default in the core configuration; obtain owner approval before real paid requests.
10. **Validate every change.** Run `ruff check`, `ruff format --check`, and `pytest`. Keep CI independent of model servers, cloud providers, and Docker.
