# V1-09 expand guarded MCP and thin CLI

V1-09 implements the frozen specification `operator-interface@v1`
([`spec/operator-interface/v1/`](../spec/operator-interface/v1/)). Pull
requests carry `Spec: operator-interface@v1` and never change `spec/`.

## What was built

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

## Implementation readings

| Reading | Requirement | Fixture | Decision |
|---|---|---|---|
| R-OI-store-version | store.version | `fixtures/store` | The product version is re-rendered into the stored text at load, so one generated store serves any `--product-version`. |
| R-OI-r03-empty-digest | read_logs digest | `r03` | The digest of an empty path list is the digest of the empty sequence. |
| R-OI-child-tail | read_logs runtime | `r04` to `r09` | The first line of a truncated child stream is always dropped, because it may be cut. |
| R-OI-output-schema | tools | registry fixtures | Every tool declares its `outputSchema`: the knowledge tools and `read_logs` from the store, `inspect_workspace` from the frozen credential-transfer@v2 file, the lifecycle tools from the frozen environment-lifecycle@v2 file. The embedded copies are byte-compared with the frozen files by a test. |
| R-OI-generator-layout | store.generator | coordinator | The generator CLI and output layout (`guide-index.json`, `guide-<id>.md`, `schema-<id>.json`, `schema-<id>.meta.json`, `template-<id>/<path>`) were set by the coordinator; the earlier `tools/genstore` plan is dropped. |
| R-OI-seams | test seams | coordinator | The seam names are read in the tagged `cmd/aibox` file and accepted by the settings layer only in the tagged build. The file-access recorder wraps the settings file system (best effort); the socket recorder creates its log and records nothing, because aibox has no network entry point. |
| R-OI-inspect-request-id | cli.commands inspect | `p01` | `--request-id` is accepted by `inspect`, as the parity argv requires. |
| R-OI-logs-validation | cli.commands logs | `g09` to `g15`, `g30` | A bad value of `logs` (source, tail, since, context mismatch, missing resource ID) is an `invalid_request` result with exit 2; a malformed command line is a bootstrap usage error. |
| R-OI-A4-knowledge | architecture A4 | none | `Store.ReadProduct`, `ReadGuideIndex`, `ReadGuide`, `ReadTemplateIndex`, `ReadTemplate` and `ReadSchema` exist as named entry points over `Read`; the MCP resource handler dispatches through `Read` with the URI. The lifecycle operations share `Service.Execute`. |
| R-OI-parity-scope | parity cases | `fixtures/parity` | The product's own parity test runs the CLI side of the scenario-free local cases; the operator cases need the scenario fakes and are covered by the lifecycle goldens. |
| R-OI-policy-reason | OI-032, `logging.events` policy.rejected | none | The spec says `reason` is a closed set of LC-080 reasons but defines no tokens. The product's set is `path`, `unreadable`, `not_regular`, `changed`, `owner`, `writable`, `parent`, `too_large`, `schema`, `principal` (documented in `interfaces/authorization.md`). Record for operator-interface@v2: specify the tokens. |
| R-OI-child-tail-open | OI-107 | none | The first line of a truncated child stream is always dropped; the runner does not report whether the byte before the tail was an LF. The reading is conservative for redaction. |
| R-OI-schema-list | store.generator | `fixtures/store/golden` | `schema-list.json` is generated in addition to the stated layout; it lists the schemas of the store and is checked by `--check`. |
| R-OI-inspect-request-id-v2 | OI-211, parity p01 | `p01` | `inspect` accepts `--request-id` because the parity argv uses it, although `cli.commands` lists no such flag for it. Record for v2. |
| R-OI-jsonrpc-id-echo | OI-250 | none | A secret-shaped JSON-RPC `id` is echoed, as JSON-RPC requires; the canary rule covers the tool `requestId` only. Record for v2. |
| R-OI-oversize-tool-message | `protocol.messageLimit.outbound` | none | The generator bounds each guide and template; a get_template result whose escaped form still exceeds 1 MiB becomes a failed knowledge result at run time. |
| R-OI-appliesto | OI-055 | none | An `appliesTo` that does not parse, or a product version it excludes, fails the load of a store item when the product version is a semantic version; a product version that is not semver (a test build) is not checked. Build metadata (`+meta`) is accepted. |

| R-OI-admission-digest | OI-144, OI-145, r08, r09 | `r09` | A `read_logs` that ends in the read queue carries `target` and `inputDigest` from the validated request: the target from its members, the digest from `expectedInputDigest` where given, otherwise the SHA-256 of the compact JSON array `[projectRoot, configPath, source, runtimeContext, resourceId]`, because the input set is computed only after admission. |

## Not covered by the product tests

- Operator transcripts t28 to t30 are not driven end to end; `shutdown_test.go`
  and the lifecycle goldens cover their behaviour.
