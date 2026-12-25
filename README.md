# Plato's Engine MCP Server
> An MCP server is a front-end. It adds a dependency graph and a security surface, so it lives beside the core instead of inside it.
[Plato's Engine](https://github.com/SuperInstance/platos_engine) is a shared-state asynchronous multi-agent orchestrator: an authoritative `Blackboard`, a single-writer `Gatekeeper` that validates and atomically commits structured `DeltaProposal` objects, a deterministic `Router`, and four workers. Its core package stays dependency-light and offline-CI friendly.
This repository is the first sibling of the core. It serves Plato's Engine to MCP clients over stdio JSON-RPC. It depends on the core and on the MCP SDK; the core depends on neither.
## What this server does
- Publishes the **core SDK's own tool specifications** as MCP tools. The server does not re-derive names, descriptions, or JSON Schemas, and it does not add a tool of its own.
- Executes every tool through the core SDK, so all writes still pass through the core's `Gatekeeper`.
- Assigns the **agent identity on the server side**. A client can neither choose its identity nor supply provenance.
- Maps the core's **wire errors** onto MCP tool errors without losing the error code, the retryability, or the board sequence number.
## Install
```bash
git clone https://github.com/SuperInstance/platos-engine-mcp.git
cd platos-engine-mcp
python3 -m pip install -e ".[dev]"
```
The core is consumed from GitHub (`platos-engine @ git+https://github.com/SuperInstance/platos_engine.git`) because it is not published on PyPI yet. The dependency is pinned to a commit, `79af5f3`, so the core cannot change underneath this server without a pull request here. This server calls `platos_engine.sdk.PlatoSDK`, so it needs a core build that includes the SDK facade; against an older core the server refuses to start with an explicit message rather than degrading.
Only two runtime dependencies are declared: the MCP SDK and the core.
## Run
The server speaks stdio JSON-RPC, so it is launched by an MCP client rather than by hand. The configuration path points at the core's own configuration file, for example the `configs/thor_128gb.yaml` that ships with [the core repository](https://github.com/SuperInstance/platos_engine):
```bash
platos-engine-mcp --config configs/thor_128gb.yaml --goal "Answer MCP client requests."
```
| Option | Environment variable | Default | Purpose |
| --- | --- | --- | --- |
| `--config` | `PLATO_MCP_CONFIG` | `configs/thor_128gb.yaml` | Engine configuration. |
| `--goal` | `PLATO_MCP_GOAL` | `Answer MCP client requests.` | Mission goal. The mission frame is frozen, so set it deliberately. |
| `--session-id` | `PLATO_MCP_SESSION_ID` | `default` | Session the engine talks to. |
| `--agent-id` | `PLATO_MCP_AGENT_ID` | `mcp-agent` | Server-side agent identity. |
Example client configuration:
```json
{
  "mcpServers": {
    "platos-engine": {
      "command": "platos-engine-mcp",
      "args": ["--config", "/path/to/thor_128gb.yaml", "--goal", "Answer MCP client requests."],
      "env": { "PLATO_MCP_AGENT_ID": "mcp-agent" }
    }
  }
}
```
Everything the server writes to stdout is protocol traffic. Diagnostics belong on stderr.
## Tools
| Tool | Purpose | Arguments |
| --- | --- | --- |
| `submit_turn` | Submit one user turn and return the turn handle. | `text` (required), `idempotency_key` (optional) |
| `read_state` | Read the authoritative blackboard state. | none |
| `read_diff` | Read the bounded state projection and recent committed deltas. | `max_items_per_section`, `max_recent_deltas`, `max_chars` |
| `propose_delta` | Propose one structured delta for the gatekeeper to validate and commit. | `op`, `key`, `value`, `expected_seq` (required), `confidence`, `evidence_ref` |
| `read_turn` | Read the status, answer, and committed deltas of one turn. | `turn_id` (required) |
The schemas above are the core's. The server publishes what `PlatoSDK.tool_specs()` returns and forwards to the operation table the core's `dispatch` implements, so the contract has exactly one owner. The offline demo runs against a stub of the core, and the stub publishes the core's own specifications when the core is installed, so a client that reads the demo's tool list learns the same contract as one that reads this server's. When the core is not installed, the stub publishes `src/platos_engine_mcp/stub_specs.json`, which is generated from the core by `tools/generate_stub_specs.py` and held against the core by the test suite, so the fallback cannot drift from the contract.
## Identity and provenance
The agent identity comes from the server's own configuration (`--agent-id` or `PLATO_MCP_AGENT_ID`) and is placed on the request envelope. A client-supplied `agent_id` is refused with an `invalid_request` error.
Provenance is assigned by the core, not by the model and not by this server. The server refuses client-supplied `source` and `agent_id`, at the top level of a request and inside a proposal. The writer identity and the source of a committed delta are the core business, and the only write path here is `propose_delta` through the gatekeeper. 

Freshness is different, and the distinction matters. `expected_seq` is not provenance: it is the board sequence the caller read, and only the caller knows it. The core verifies it and rejects a proposal based on a stale sequence, so the server requires it rather than refusing it. A proposal without `expected_seq` is rejected by the core, which answers `validation_rejected` and carries the sequence a client needs to rebuild the proposal. This server does not refuse it first: a refusal of its own would carry a different code and no sequence, and a client would have two vocabularies for one fact.

A proposal may be given flat, as `op`, `key`, `value`, and `expected_seq` at the top level, or nested under a `proposal` key. The core accepts both.
## Errors
A failed tool call returns an MCP error result whose content is JSON. The payload keeps the core's wire error verbatim:
```json
{
  "error": {
    "code": "stale_seq",
    "retryable": "retryable",
    "message": "the proposal was based on a stale board sequence",
    "details": {},
    "current_seq": 11
  }
}
```
- `code` is the core's error code: `invalid_request`, `session_not_found`, `stale_seq`, `conflict`, `idempotency_conflict`, `validation_rejected`, `persistence_failed`, `commit_indeterminate`, `commit_unpublished`, `route_unavailable`, `inference_failed`, `transport_failed`, `not_found`, `unsupported_version`, or `internal`.
- `retryable` is the core's retryability: `retryable` or `terminal`. It tells the client whether another attempt can help.
- `current_seq` is the board sequence the core considers current, which is what a stale write needs in order to be rebuilt.
- `details` carries whatever structured context the core attached.
Errors are never replaced with free text. A rejected proposal is reported as a tool error with the gatekeeper's wire error, and the rejection itself is kept next to it under `result`. A turn that completed with worker errors is reported as a successful read whose `errors` array holds the same wire-error shape.
## Evidence boundary
**This server exposes deterministic Python behavior of the core: JSON-RPC framing, the tool surface, the argument rules, the identity rules, and the error mapping. It is not evidence of any live model request, cloud call, cache hit, latency measurement, or hardware validation.**
Concretely:
- The test suite runs against an in-process stub of the core SDK, and the conformance suite runs against the real core in the same process, checked against the corpus the core ships. No test contacts a model server, a cloud provider, a container, or the network.
- The stubbed demo (`platos-engine-mcp-demo`, or `python -m platos_engine_mcp.demo`) exercises the real stdio transport against deterministic stub responses. It proves transport behavior, not engine behavior.
- No latency, throughput, memory-residency, token-throughput, or cache-reuse measurement has been recorded, and none is claimed.
- A successful `submit_turn` over a real core means the engine accepted a turn. It does not mean a model was reached, a proposal was committed, or an answer was produced.
- The core's own guarantees apply here unchanged: the gatekeeper is the only writer, stale proposals are rejected rather than rebased, and a failed worker cannot invent state or an answer.
## Development
```bash
python3 -m pip install -e ".[dev]"
python3 -m ruff check .
python3 -m ruff format --check .
python3 -m mypy
python3 -m pytest -q
```
The tests need no services. CI runs the same commands on Python 3.11 and 3.12.
## Repository map
```text
platos-engine-mcp/
├── src/platos_engine_mcp/
│   ├── server.py       # stdio JSON-RPC MCP server; the only module that imports mcp
│   ├── tools.py        # tool surface, argument rules, and error mapping
│   ├── protocol.py     # access to the core's protocol envelope
│   ├── stub.py         # in-process stub of the core SDK facade
│   └── demo.py         # offline stdio demonstration against the stub
├── tests/              # tool-surface and transport tests
└── .github/workflows/ci.yml
```
## Contributing
Read [AGENTS.md](AGENTS.md) before changing the design. The core owns the contract, the core owns provenance, and the core owns the only write path.
## License
MIT — see [LICENSE](LICENSE).
