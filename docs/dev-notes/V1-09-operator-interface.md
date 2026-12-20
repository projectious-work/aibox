# V1-09 expand guarded MCP and thin CLI

V1-09 implements the frozen specification `operator-interface@v1`
([`spec/operator-interface/v1/`](../specs/operator-interface/v1/)). Pull
requests carry `Spec: operator-interface@v1` and never change `spec/`.

## 2026-12-09 What was built

- `internal/mcpserver/transport.go`: the stdio transport on the SDK's
  `jsonrpc.DecodeMessage` and `EncodeMessage`; protocol versions 2025-06-18
  and 2025-11-25; the -32022 check; the message limit.
- Three registries (`knowledge` is the default of `mcp serve`, `local`,
  `operator`) matching `fixtures/registry/*.json`; explicit capabilities
  `{Tools:{}, Resources:{}}`.
- `internal/knowledge`: the store, its generator (`go run
  ./internal/knowledge/cmd/storegen`), the committed output
  `internal/knowledge/generated` embedded in the binary, `get_guide`,
  `get_template` and the resources.
- `read_logs`: `internal/logread`, `internal/usecase/readlogs.go`,
  `internal/lifecycle/ops_logs.go`; CLI `aibox logs`.
- Docs: four guide pages, six interface pages, ADR 0005, a row of
  `docs/engineering/standards-applicability.md`.
- Tests: architecture rules A1 to A5 (`internal/architecture`), CLI grammar
  goldens g01 to g31, parity of the local cases, transcripts t01 to t27 and
  t31 to t36, progress mapping.
- Test seams under the build tag `aibox_testseams` only: fixture store,
  registry collision, file-access and socket recorders. The shipped binary
  refuses the variable names like any unknown `AIBOX_` name.

## 2026-12-09 Implementation readings

| Reading | Requirement | Fixture | Decision |
|---|---|---|---|
| R-OI-store-version | store.version | `fixtures/store` | The product version is re-rendered into the stored text at load, so one generated store serves any `--product-version`. |
| R-OI-r03-empty-digest | read_logs digest | `r03` | The digest of an empty path list is the digest of the empty sequence. |
| R-OI-child-tail | read_logs runtime | `r04` to `r09` | The first line of a truncated child stream is always dropped, because it may be cut. |
| R-OI-output-schema | tools | registry fixtures | Every tool declares its `outputSchema`: the knowledge tools and `read_logs` from the store, `inspect_workspace` from the frozen credential-transfer@v2 file (harness-state@v2 since V1-10 merged, as `schemaInForce` says), the lifecycle tools from the frozen environment-lifecycle@v2 file. The embedded copies are byte-compared with the frozen files by a test. |
| R-OI-generator-layout | store.generator | coordinator | The generator CLI and output layout (`guide-index.json`, `guide-<id>.md`, `schema-<id>.json`, `schema-<id>.meta.json`, `template-<id>/<path>`) were set by the coordinator; the earlier `tools/genstore` plan is dropped. |
| R-OI-seams | test seams | coordinator | The seam names are read in the tagged `cmd/aibox` file and accepted by the settings layer only in the tagged build. The file-access recorder wraps the settings file system (best effort); the socket recorder creates its log and records nothing, because aibox has no network entry point. |
| R-OI-inspect-request-id | cli.commands inspect | `p01` | `--request-id` is accepted by `inspect`, as the parity argv requires. |
| R-OI-logs-validation | cli.commands logs | `g09` to `g15`, `g30` | A bad value of `logs` (source, tail, since, context mismatch, missing resource ID) is an `invalid_request` result with exit 2; a malformed command line is a bootstrap usage error. |
| R-OI-A4-knowledge | architecture A4 | none | `Store.ReadProduct`, `ReadGuideIndex`, `ReadGuide`, `ReadTemplateIndex`, `ReadTemplate` and `ReadSchema` exist as named entry points over `Read`; the MCP resource handler dispatches through `Read` with the URI. The lifecycle operations share `Service.Execute`. |
| R-OI-parity-scope | parity cases | `fixtures/parity` | The product's own parity test runs the CLI side of the scenario-free local cases; the operator cases need the scenario fakes and are covered by the lifecycle goldens. |
| R-OI-policy-reason | OI-032, `logging.events` policy.rejected | none | The spec says `reason` is a closed set of LC-080 reasons but defines no tokens. The product's set is `path`, `unreadable`, `not_regular`, `changed`, `owner`, `writable`, `parent`, `too_large`, `schema`, `principal` (documented in `interfaces/authorization.md`). Record for operator-interface@v2: specify the tokens. |
| R-OI-child-tail-open | OI-107 | none | The first line of a truncated child stream is always dropped; the runner does not report whether the byte before the tail was an LF. The reading is conservative for redaction. Record for operator-interface@v2. |
| R-OI-schema-list | store.generator | `fixtures/store/golden` | `schema-list.json` is generated in addition to the stated layout; it lists the schemas of the store and is checked by `--check`. |
| R-OI-inspect-request-id-v2 | OI-211, parity p01 | `p01` | `inspect` accepts `--request-id` because the parity argv uses it, although `cli.commands` lists no such flag for it. Record for v2. |
| R-OI-jsonrpc-id-echo | OI-250 | none | A secret-shaped JSON-RPC `id` is echoed, as JSON-RPC requires; the canary rule covers the tool `requestId` only. Record for v2. |
| R-OI-oversize-tool-message | `protocol.messageLimit.outbound` | none | The generator bounds each guide and template; a get_template result whose escaped form still exceeds 1 MiB becomes a failed knowledge result at run time. |
| R-OI-outbound-bound | `protocol.messageLimit.outbound`, OI-280 | none | The 1 MiB bound counts the JSON-RPC id and every other member echoed from the client. A tools/call result that is too large with its id is made smaller with the id counted (data and warnings dropped, the outcome of a mutation kept, a read becomes failed internal_error). If it still does not fit, -32603 internal_error with the same id; if even that does not fit because of the id, a minimal -32600 invalid_input error with id null, which JSON-RPC allows where the id cannot be read. An oversize notification or request (a progress notification with a huge progressToken) is dropped, never written and never an error of the connection. Every replacement is measured again. Record for operator-interface@v2. |
| R-OI-knowledge-fallback | OI-176, OI-253 | none | The frozen knowledge-result schema has no internal error code, category or next action. A server-side failure of get_guide or get_template (too large, not valid, panic) uses code invalid_input, category invalid_input and next action read_guide, with a message that says it is not an error of the request, and the kind of the tool (guide or template). Record for operator-interface@v2. |
| R-OI-cancel-keys | OI-141 | none | A cancellation matches a call as the SDK does: the id is decoded to float64 and truncated to int64 (MakeID), so 1.5 matches 1, and numbers beyond 2^53 lose precision on both sides alike. A string id never matches a number id. |
| R-OI-read-without-store | readLogs.record, readLogs.lock | none | read_logs keeps no record and takes no lock, so an unavailable record store (Unavailable) does not refuse it: authorization results come first, and a read with a valid policy is served without the store. The other reads and the mutations keep operation_record_unavailable. |
| R-OI-appliesto | OI-055 | none | An `appliesTo` that does not parse, or a product version it excludes, fails the load of a store item when the product version is a semantic version; a product version that is not semver (a test build) is not checked. Build metadata (`+meta`) is accepted. |


## 2026-12-09 Not covered by the product tests

- Operator transcripts t28 to t30 are not driven end to end; `shutdown_test.go`
  and the lifecycle goldens cover their behaviour.

## 2026-12-09 Host evidence

The host journeys J-OI-30 to J-OI-36 ran on debian-13-amd64 under OrbStack (translated amd64; Docker 26.1.5; pinned
buildx 0.39.1, compose 5.8.1, devcontainer 0.89.0). The evidence is in
[`evidence/v1/V1-09-046cbad8/`](../../evidence/v1/V1-09-046cbad8/).

| Journey | Run 2 (`f55a4f40`, 2026-12-08) | Run 3 (`046cbad8`, 2026-12-08) |
|---|---|---|
| J-OI-30 latency (p95 141.6 ms, then 128.7 ms) | passed | passed |
| J-OI-31 demo on the host | passed | passed |
| J-OI-32 Codex 0.174.0 | not started in this run | every relay fact passed; the human's answer was `no` to a question that still named "the two commands printed above", which the new in-terminal start no longer prints |
| J-OI-33 Claude Code 2.1.197 | tools and resources listed, guide and template read; `inspect_workspace` not called (Claude defers MCP tools behind ToolSearch, which the helper did not allow) | no MCP server connected (the helper's `timeout` without `--foreground`) |
| J-OI-34 guarded lifecycle | 25 of 26; W2's CLI build reused W1's image, so `changedResources` differed (a harness fault) | stopped by the operator during the journey |
| J-OI-35 runtime logs | passed | not run |
| J-OI-36 evidence hygiene | passed | not run |

In both runs nothing was left behind, no decoy was touched, and aibox made no forbidden or prune call.

**Owner decision, 2026-12-09:** "Let's call it final." Runs 2 and 3 together are the host evidence of V1-09. Three
open items are accepted, and the next host run that exercises operator-interface reruns them:

- **H1, J-OI-33:** a Claude Code call to `inspect_workspace` through the relay has not been shown on the host. Run 2
  showed Claude listing the tools and reading the resources. Codex showed the same tool call succeeding (run 3).
- **H2, J-OI-34 build parity:** the harness fault is fixed in `3a0f3229` (V1-08 J-LC-38: one image per workspace) and
  in this branch. It has not run on a host since.
- **H3, the helper:** the fixes after run 3 have not run on a host. They change the wording of the start question,
  use `timeout --foreground`, keep tool search on and allow `ToolSearch`.
