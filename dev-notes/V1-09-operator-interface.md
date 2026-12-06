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
| R-OI-output-schema | tools | registry fixtures | Only the knowledge tools and `read_logs` declare an `outputSchema`; the lifecycle tools keep the schemas of environment-lifecycle@v2. |
| R-OI-generator-layout | store.generator | coordinator | The generator CLI and output layout (`guide-index.json`, `guide-<id>.md`, `schema-<id>.json`, `schema-<id>.meta.json`, `template-<id>/<path>`) were set by the coordinator; the earlier `tools/genstore` plan is dropped. |
| R-OI-seams | test seams | coordinator | The seam names are read in the tagged `cmd/aibox` file and accepted by the settings layer only in the tagged build. The file-access recorder wraps the settings file system (best effort); the socket recorder creates its log and records nothing, because aibox has no network entry point. |
| R-OI-inspect-request-id | cli.commands inspect | `p01` | `--request-id` is accepted by `inspect`, as the parity argv requires. |
| R-OI-logs-validation | cli.commands logs | `g09` to `g15`, `g30` | A bad value of `logs` (source, tail, since, context mismatch, missing resource ID) is an `invalid_request` result with exit 2; a malformed command line is a bootstrap usage error. |
| R-OI-A4-knowledge | architecture A4 | none | `Store.ReadProduct`, `ReadGuideIndex`, `ReadGuide`, `ReadTemplateIndex`, `ReadTemplate` and `ReadSchema` exist as named entry points over `Read`; the MCP resource handler dispatches through `Read` with the URI. The lifecycle operations share `Service.Execute`. |
| R-OI-parity-scope | parity cases | `fixtures/parity` | The product's own parity test runs the CLI side of the scenario-free local cases; the operator cases need the scenario fakes and are covered by the lifecycle goldens. |

## Not covered by the product tests

- Operator transcripts t28 to t30 are not driven end to end; `shutdown_test.go`
  and the lifecycle goldens cover their behaviour.
