# Operator interface: requirements

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable (CLI and `mcp serve`). Names in `code` refer to `interfaces.json` unless a path is given. IDs are never reused.

## Precedence and reading rules

- The schemas under `schemas/` prevail over `interfaces.json`; `interfaces.json` prevails over this file, over `journeys.md` and over the fixtures. A difference is a specification defect fixed in `operator-interface@v2`. `overview.md` is not normative.
- Chapters 3, 10, 16 and 18 of the v1 product description, the company standards and the frozen specifications are provenance. Column **Source** names what a requirement restates or tightens; it adds nothing.
- Column **Verified by** names journeys of `journeys.md`. Every requirement is verified by at least one journey; offline journeys run in the gate image, host journeys on a disposable host.
- **Frozen contracts built on, not contradicted:** `operation-core@v1`, `settings-and-logging@v1`, `environment-lifecycle@v2` (with `credential-transfer@v2` and `harness-state@v2` through it), `native-starters@v1`. `interfaces.json` `baseline.relation` says which statements of them this version supersedes.
- The owner decisions of this version are in `OWNER-QUESTIONS.md` (outside this directory) and are applied here with the recommended option; `overview.md` lists them.
- Owner-visible scope: `check_environment`, `check_workspace` (V1-16), `refresh_workspace` (V1-11), `migrate_*` (V1-20), guide and template content beyond `store.shipped` (V1-16) and in-container denial (V1-21) are not part of this version (OI-321).

## Scope, contexts and registry

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-001 | aibox shall offer through the CLI and through MCP exactly the operations of `operations`, each with the CLI command, MCP tool, use case, class and contexts that the catalog states, and no other operation. | 03 Operation set; 10 Public command grammar | J-OI-02, J-OI-03 |
| OI-002 | aibox shall start `mcp serve` in the context `knowledge`, `local` or `operator` named by `--context`, shall take `knowledge` where the option is absent, and shall refuse any other value with `usage_error` and exit 2. | 18 Principal, capability and operation approval; 10 MCP server | J-OI-02, J-OI-08 |
| OI-003 | aibox shall register in each context exactly the tools, resources and resource templates of `registry` and of `fixtures/registry/<context>.json`, with the names, annotations and member lists those goldens hold, sorted as `registry.toolOrder` says. | 10 MCP server and capability isolation; PW-AGENT-020 | J-OI-02 |
| OI-004 | aibox shall fix the registry when `mcp serve` starts and shall keep the tool set, the tool schemas, the descriptions and the annotations unchanged while it runs; no project content, resource content, log text or client input shall add, rename or alter a tool, a description or an annotation. | PW-AGENT-022 to PW-AGENT-024; 18 (release assets) | J-OI-02, J-OI-21 |
| OI-005 | aibox shall refuse to start `mcp serve` with exit 5 and a bootstrap diagnostic where two tools of one registry have the same name or two resources the same URI. | 18 (checked for collisions at startup); PW-AGENT-023 | J-OI-02 |
| OI-006 | aibox shall register no tool, resource, command or flag for `check_environment`, `check_workspace`, `refresh_workspace`, `migrate_preview`, `migrate_apply`, `migrate_rollback`, `approve`, `grant`, `exec`, `shell`, `prune`, search or configuration editing, and its help shall list none of `doctor`, `refresh`, `migrate`, `completion`, `exec`, `config`. | 03 (unavailable operation is absent; no config setter, generic exec); 10 | J-OI-26, J-OI-08, J-OI-02 |
| OI-007 | aibox shall keep `aibox mcp serve --context local` and the tool `inspect_workspace` as environment-lifecycle@v2 and operation-core@v1 define them, apart from the additions of `registry.local`. | operation-core OPC-120; roadmap V1-03 demo | J-OI-22 |
| OI-008 | The packages of the CLI adapter and of the MCP adapter shall not import each other, no package outside the MCP adapter shall import the MCP SDK, the use-case packages shall import neither adapter nor the SDK, and no adapter shall run another aibox binary or parse its output (`architecture.rules` A1 to A3, A5). | 03 R-INTERFACES (do not wrap the CLI); 10 (one use-case layer); PW-AGENT-010, PW-AGENT-011 | J-OI-03 |
| OI-009 | Each operation of `operations` and each resource of `knowledgeSurface` shall have exactly one use-case entry point, named by `useCase`, that both adapters call with a normalized request value; an adapter shall only map its transport input to that value, set the initiator, and render the result (`architecture.rules` A4). | 10; PW-AGENT-010 | J-OI-03, J-OI-09 |

## Parity of the CLI and MCP

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-010 | Where aibox builds the normalized request, it shall apply `parity.cliNormalization` in the CLI and `parity.mcpNormalization` in MCP, and shall give neither adapter a default, a selector or a field that the other lacks, apart from `parity.adapterOnly`. | 18 Request and result specialization; 10 | J-OI-09, J-OI-03 |
| OI-011 | For the same logical request, policy and environment, the CLI and the MCP tool shall return results that are equal in every member of `parity.compare`, after `parity.ignored` is normalized. | 03 R-INTERFACES; 10 (parity tests compare normalized envelopes); roadmap V1-09 | J-OI-09, J-OI-10, J-OI-11 |
| OI-012 | For the same logical request the CLI and the MCP tool shall produce the same child argument vectors, working directories and environment variable names in the same order, and the same operation record apart from `parity.record`. | environment-lifecycle LC-244; PW-AGENT-010 | J-OI-10 |
| OI-013 | Where one adapter refuses a request before an effect, the other shall refuse the same request with the same error code, no child call and no record, except for the cases of `parity.adapterOnly`. | 03 R-POLICY (server-side enforcement); environment-lifecycle LC-087 | J-OI-11 |
| OI-014 | Where the closed schema of a tool rejects a request, MCP shall answer with the protocol error -32602 and `error.data.code` `invalid_input`, and the CLI shall answer the same input with an `invalid_request` result, error `invalid_input` and exit 2; neither shall run a use case. | 10 (protocol error that points to the same stable code); 18 (malformed protocol input uses SDK protocol errors) | J-OI-11, J-OI-21 |
| OI-015 | aibox shall set `isError` of a tool result if and only if the CLI would exit with a code other than 0 for the same outcome, and shall return the envelope as `structuredContent` and as the JSON text of `content[0]`. | 18 (MCP returns domain failures with isError=true); environment-lifecycle LC-243 | J-OI-09, J-OI-22 |
| OI-016 | aibox shall keep the cases of `fixtures/parity/cases.json` passing in both transports, and the cases shall cover every operation of `operations` as `parity.coverage` states. | 05 AC-CLI; PW-AGENT verification (adapter-equivalence tests) | J-OI-09, J-OI-10, J-OI-11 |
| OI-017 | The result of `inspect_workspace` for `examples/minimal` shall be the same through `aibox inspect --context local --project examples/minimal --format json` and through the MCP tool, apart from `observedAt`, the request ID and the initiator. | roadmap V1-09 demo; operation-core OPC-116 | J-OI-22, J-OI-31 |

## Authorization and default-off operations

Reuse of environment-lifecycle@v2: this version adds no approval path, grant member, policy member or confirmation form.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-030 | aibox shall, in the context `knowledge`, read no project, runtime, policy or settings value for a request, load no operator policy, and register no tool that does. | 03 R-POLICY (start in knowledge mode); 10 | J-OI-14, J-OI-05 |
| OI-031 | aibox shall, in the context `local`, register no runtime client, load no operator policy, refuse `--policy` and `--requester` with `usage_error`, and accept no runtime selector in a tool schema. | 03 R-POLICY (local lacks host credentials); 18 | J-OI-14, J-OI-02 |
| OI-032 | aibox shall start the context `operator` only with `--policy ABSOLUTE_PATH`, shall refuse its absence with `usage_error`, and shall load the policy once as environment-lifecycle@v2 LC-080 requires; where the policy is invalid, the server shall start, shall emit one `policy.rejected` event, and shall refuse every operator tool call with `not_authorized`. | 18 (policy outside project root, loaded once); environment-lifecycle LC-080 | J-OI-14 |
| OI-033 | aibox shall authorize each operation by the path that `operations[].approval` names, with the checks of environment-lifecycle@v2 (LC-080 to LC-088) unchanged, and shall add no approval path. | 18; environment-lifecycle D17 | J-OI-14, J-OI-10, J-OI-11 |
| OI-034 | Where `read_logs` runs with the source `runtime`, aibox shall require that the policy lists `read_logs` in `operations`, that the root is under `allowedRoots` after symbolic links are resolved, and that the policy names the runtime context, and shall otherwise refuse with `not_authorized` before any child call; it shall require no grant, take no lock and save no record. | environment-lifecycle LC-081, LC-088 | J-OI-13, J-OI-14, J-OI-11 |
| OI-035 | aibox shall run `read_logs` with the source `aibox`, `inspect_workspace` and the local `inspect_operation` with no policy and no grant. | 03 (Scoped operator or local); 18 | J-OI-14, J-OI-12 |
| OI-036 | The local `inspect_operation` shall read only the operation record store of the container-local state directory and shall not address the operator host store; the operator `inspect_operation` shall read the store of the policy principal as environment-lifecycle@v2 LC-088 and LC-106 define, so that a record that the CLI wrote is readable through MCP and the reverse. | 18 (local operation record inspection cannot address the host store); PW-AGENT-052 | J-OI-09, J-OI-16 |
| OI-037 | aibox shall return, for a resource read or a get_guide or get_template call, a value that depends only on the binary and the requested URI, and shall expose no project path, policy value, environment value or settings value through it, except the `context` and `tools` members of the product resource. | PW-AGENT-033; 10 (never crawls a repository) | J-OI-05 |
| OI-038 | aibox shall declare no elicitation, sampling or roots capability to the client, shall send no server request of any kind, shall return no multi-round-trip input request, and shall treat a client's own confirmation, a client's `clientInfo`, a tool annotation and a prompt as attribution or presentation and never as approval. | 18 (MCP never asks itself to approve); PW-AGENT-041, PW-AGENT-042; environment-lifecycle LC-085 | J-OI-20, J-OI-14 |
| OI-039 | aibox shall keep `--requester` a launch option of the operator context and shall take no actor, requester, policy, executable, grant, environment or settings value from a tool input or a resource URI. | environment-lifecycle LC-085; settings-and-logging CFG-055 | J-OI-14, J-OI-02 |
| OI-040 | aibox shall keep refusing every host-executed hook with `unsupported_definition` and shall give `allowHostHooks` no effect; this version delivers no snapshot of host-executed code. | 18 Input binding; environment-lifecycle D31 (owner question Q9) | J-OI-26 |
| OI-041 | aibox shall use the `operator-policy.schema.json` of environment-lifecycle@v2 unchanged, and its `operations` list shall accept `read_logs` and `inspect_operation`. | environment-lifecycle baseline.relation; 18 | J-OI-01, J-OI-14 |
| OI-042 | Every refusal rule of authorization shall be decided before a child call and, for a mutating operation, before the lock and the record, so that a refused request has no effect. | 18 Before effects; environment-lifecycle LC-087 | J-OI-11 |
| OI-043 | The operator registry shall list all of its tools whatever the policy's `operations` holds; a call of a tool that the policy does not list shall return `not_authorized`. | 18 (registering a tool does not authorize it); PW-AGENT-024 (owner question Q4) | J-OI-14, J-OI-02 |

## Knowledge store: guide, template and product resources

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-050 | aibox shall serve every resource and compatibility tool of the knowledge surface from data that is embedded in the binary and read into memory at start, shall need no network, secret, repository file or write access to do so, and shall start `mcp serve --context knowledge` without a project. | 10 Guide store; ai-agent-accessibility (starts without secrets or network) | J-OI-05, J-OI-04 |
| OI-051 | aibox shall serve exactly the URIs of `resources.uris`, with the media types of `resources.mimeTypes`, and shall answer `resources/list` and `resources/templates/list` as `resources.list` states. | 10 MCP server (aibox://guides/v1/index and others) | J-OI-05, J-OI-02 |
| OI-052 | The guide index shall be valid against `schemas/guide-index.schema.json`, shall list every shipped topic sorted by `id` with its title, summary, URI, `appliesTo`, source path, source digest, body size, public path and related topics, shall be at most 16384 bytes, and shall name the running product version. | 10 Guide store; 18 R-LIMITS (index <=16 KiB) | J-OI-05, J-OI-07 |
| OI-053 | A guide resource shall return one `text/markdown` contents entry that holds the body of its source as `store.body` defines, at most 65536 bytes, with `_meta` `productVersion`, `storeVersion` and `sourceDigest`. | 10; 18 R-LIMITS (topic <=64 KiB) | J-OI-05 |
| OI-054 | Every guide shall have the title and the level-2 sections of `store.guideSections` in that order, and shall state its applicability, prerequisites, procedure, validation, undo and related guides. | 10 Guide store (each guide states prerequisites, validation, undo) | J-OI-04, J-OI-07 |
| OI-055 | aibox shall generate the guide index, the topic bodies, the template index, the template files and the embedded store deterministically from `schemas/store-source.schema.json` and the source files, and the generation, or the verification that runs without it, shall fail with the reason of `store.driftReasons` for each case of `fixtures/store/drift.json`. | 10 (generate the embedded index; fail on drift); ai-agent-accessibility (generated projections are clean) | J-OI-04 |
| OI-056 | The generator shall give the same output bytes in two runs on the same inputs, and the fixture store `fixtures/store/source.json` shall generate exactly the files of `fixtures/store/golden`. | 10; compatibility standard (reproducible) | J-OI-04 |
| OI-057 | aibox shall answer a read of a URI with a valid shape whose id is not declared with the JSON-RPC error -32002 and `error.data.code` `unknown_topic` or `unknown_template`, a read of another store line with -32002 and `unknown_version`, and a malformed URI with -32602 and `invalid_input`, as `resources.errors` states, and shall never answer with another topic, a nearest match or a default. | 10 (typed not-found; never serve another release); PW-AGENT-032 | J-OI-05, J-OI-21 |
| OI-058 | aibox shall look a resource up by exact key in memory, shall touch no file, path or process to do so, and shall serve no path that is not in the declared set, whatever the URI holds (dot segments, encodings, symbolic links in the working directory). | 10 (no arbitrary path reads); ai-agent-accessibility (reject paths outside the declared set) | J-OI-05 |
| OI-059 | The template index shall be valid against `schemas/template-index.schema.json`; a template read shall return one contents entry per file, sorted by path, each with the URI `aibox://templates/v1/{template}/{path}`, a media type, the text of the file and `_meta` with the file's SHA-256; each file shall be text of at most 65536 bytes and a template at most 262144 bytes and 32 files. | 10 Guide store (template store) | J-OI-05, J-OI-04 |
| OI-060 | A template resource shall return the file content and shall write nothing to any project or other path; no tool of this version writes, copies or applies a template. | 10 (read-only; never writes to a project) | J-OI-05, J-OI-14 |
| OI-061 | The shipped store shall hold the guides and templates of `store.shipped`, the template files shall be byte-identical to the sources under `templates/src`, and the guide bodies shall be those of the public pages named there. | 10; roadmap V1-09 docs | J-OI-07 |
| OI-062 | The store shall hold no reserved topic or template of `store.reserved`; a request for one shall be answered as an undeclared id (OI-057), and no index shall list it. | roadmap V1-16 (guidance and templates generated from public documentation); 10 | J-OI-05, J-OI-26 |
| OI-063 | The product resource shall be valid against `schemas/product-resource.schema.json`, shall name the running product version, the claimed protocol versions, the context, the tool names of the registry and the resource URIs, and shall hold no other value. | ai-agent-accessibility (product identity and version); 10 (product/version metadata) | J-OI-05, J-OI-20 |
| OI-064 | aibox shall register `get_guide` and `get_template` in every context, shall return their result valid against `schemas/knowledge-result.schema.json`, shall return for a topic or template the same text, files and source digest as the matching resource, and shall mark a failed call `isError` with the code of OI-057. | 10 (compatibility get_guide backed by the identical store) (owner question Q3) | J-OI-06 |
| OI-065 | aibox shall register no search tool, no prompt, no completion and no tool that lists or reads other files, and shall register every resource in every context. | 10 (no fake document-retrieval tools); ai-agent-accessibility | J-OI-02, J-OI-05 |
| OI-066 | The text of a guide, a template or the product resource shall contain no secret-shaped string and no Hugo shortcode, and the generator shall fail where a source does. | security standard; 10 | J-OI-04 |

## Reading logs: read_logs and `aibox logs`

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-100 | aibox shall offer `read_logs` as the CLI command `logs` and the MCP tool `read_logs`, with class read, the time limit of the class read, no lock, no operation record and `evidence` `[]`, and shall return a result of `schemas/operation-result.schema.json`. | 03 Operation set (logs, read_logs); 18 | J-OI-12, J-OI-13 |
| OI-101 | The MCP input of `read_logs` shall be the closed object of `tools.read_logs` for its context: in the context `local` the source `aibox` and no `runtimeContext` or `resourceId`; in the context `operator` the source `runtime` and a required `runtimeContext`; `tailLines` from 1 to 1000; `since` an RFC 3339 date-time. | 18 (local read_logs excludes runtime selectors and the runtime source); operation-core OPC-033 | J-OI-12, J-OI-13, J-OI-02 |
| OI-102 | The CLI shall accept `--source aibox|runtime`, `--tail N` (default 100, from 1 to 1000), `--since RFC3339`, `--resource-id`, `--expected-input-digest`, `--context local|operator` (default `local`), and the selectors and common flags of `cli.commands`; a missing, repeated or out-of-range value shall be `usage_error` or an `invalid_request` result with `invalid_input` and exit 2, as `fixtures/cli/grammar.json` says. | 10; 16 (--tail, --since) | J-OI-08, J-OI-12 |
| OI-103 | Where the source does not belong to the context (`runtime` in `local`, `aibox` in `operator`) or the value is `session`, aibox shall return `invalid_request`, `invalid_input` and exit 2 before any read. | 18; owner question Q8 | J-OI-12, J-OI-13, J-OI-08 |
| OI-104 | The source `aibox` shall read the rotation set of the resolved `logging.file` and shall return `failed` with `source_unavailable` where no `logging.file` is resolved or none of the set exists; it shall create no file and take no lock. | 16 (aibox logs reads only declared sources); settings-and-logging logging.fileSink | J-OI-12 |
| OI-105 | The source `aibox` shall return the newest `tailLines` whole events at or after `since`, oldest first, shall skip and count in `skippedLines` every line that is not one whole event valid against the log-event schema, shall exclude the events of its own request ID, and shall set `truncated` and `truncatedBy` `lines` where more events matched. | 16 (partial JSON lines are ignored by readers); 18 | J-OI-12 |
| OI-106 | The source `runtime` shall discover the primary container by the identity rules of environment-lifecycle@v2, shall refuse with `identity_changed` a `resourceId` that is not the discovered primary, shall refuse with `unsupported_state` an environment without a container, and shall run only the argument vector of `readLogs.sources.runtime.argv`, with the executable and the closed environment that the policy and environment-lifecycle@v2 give. | 03 R-EXECUTION; environment-lifecycle LC-040 to LC-043, D19 | J-OI-13 |
| OI-107 | The source `runtime` shall map the child's standard output and standard error to `stream`, shall keep at most 256 KiB of child output, and shall return `child_failed` with outcome `failed` where the child exits with a failure. | 18 R-LIMITS; environment-lifecycle LC-014 | J-OI-13 |
| OI-108 | aibox shall redact every entry before it returns it, again where the source was redacted when it was written, shall remove escape sequences and control characters as `readLogs.entry` says, shall cut a line at 4096 characters with `truncatedBy` `line_length`, and shall stop at 1 MiB of result with `truncatedBy` `bytes`. | 16 R-LOGGING (redact child output before return); 03 | J-OI-12, J-OI-13, J-OI-23 |
| OI-109 | aibox shall set `data.untrusted` true, shall put no log text into an error message, a next action or a warning, and shall document the text as data. | PW-AGENT-022; threat model (prompt injection in logs) | J-OI-13, J-OI-12 |
| OI-110 | Where `expectedInputDigest` is given and differs from the digest that aibox computes, `read_logs` shall refuse with `input_changed` and read nothing; the result shall carry the computed digest as `readLogs.inputDigest` states. | 18 (reads return the digest needed for a mutation) | J-OI-13 |
| OI-111 | A `read_logs` call that is cancelled shall end `cancelled` with `operation_cancelled`, and one that exceeds its limit `timed_out` with `operation_timeout`; neither shall be `partial`, and a child that is running shall be terminated as operation-core OPC-074 says. | operation-core OPC-130, OPC-131 | J-OI-15, J-OI-16, J-OI-18 |
| OI-112 | `read_logs` shall emit the events `operation.started`, `operation.finished`, and for the source `runtime` `child.started` and `child.finished`, valid against the log-event schema, and shall return `busy` where the concurrency limit of `limits.readConcurrency` is exceeded. | 16 R-LOGGING; 18 R-LIMITS | J-OI-12, J-OI-13, J-OI-24 |
| OI-113 | The results of `read_logs` shall be valid against `schemas/operation-result.schema.json`, `returned` shall equal the number of entries, and each code shall have the category, retryable flag, next action and exit code of `errors.codes`. | 18 AC-CONTRACTS | J-OI-01, J-OI-12, J-OI-13 |
| OI-114 | On a real linux/amd64 Docker engine `read_logs` with the source `runtime` shall return the text, stream and timestamp of the primary container's own output, equal through the CLI and through MCP, with a canary that the container wrote redacted. | 03 Operation set (logs); roadmap V1-09 | J-OI-35 |

## Cancellation, time limits and partial results

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-140 | Where SIGINT or SIGTERM reaches a CLI command, aibox shall cancel its operation as `cancellation.cli` states, shall print the envelope and shall exit 130; for `logs` and `inspect` the outcome shall be `cancelled`. | 03 R-EXECUTION (propagate cancellation); environment-lifecycle LC-181 | J-OI-15 |
| OI-141 | Where an MCP client sends `notifications/cancelled` for a call that is in flight, aibox shall cancel the call's context at once, shall give the call the same cancellation, record and events as the CLI gives, shall emit `request.cancel_received`, and shall not depend on the delivery of a reply. | 03; 10 (cancellation follows chapter 9); MCP cancellation utility | J-OI-16 |
| OI-142 | aibox shall ignore without a reply or an error a cancellation of an unknown or finished request and of `initialize`. | MCP cancellation utility | J-OI-16 |
| OI-143 | Where the standard input of `mcp serve` ends, or SIGINT or SIGTERM reaches it, aibox shall stop reading requests, shall cancel every call in flight as OI-141 says, shall wait for each result for at most 5 + 10 seconds and the 2 second log flush, shall emit `process.shutdown` and `process.finished`, shall leave no child process, and shall exit 0 after end of input, 130 after a signal. | 03 (cancelling a client never undoes a completed effect); settings-and-logging LOG-032; PW-AGENT-051 | J-OI-17 |
| OI-144 | aibox shall limit a call to the time of its class from settings fixed at start (`timeouts`), counted from the start of the call including the lock wait; a tool caller shall be unable to change a limit. | 16 timeouts; settings-and-logging EXE-001 | J-OI-18 |
| OI-145 | Where a time limit ends, aibox shall return the result of `timeouts.outcomes` as a normal tool result with `isError` true, and for a mutating operation that left an effect or an uncertainty `partial` with `completedEffects` and `unknownEffects`. | environment-lifecycle LC-160, LC-161, LC-181; PW-AGENT-053 | J-OI-18 |
| OI-146 | aibox shall finish and save the operation record of a mutating call whether or not the client is still connected, and shall never rerun work because a result could not be written. | PW-AGENT-051; settings-and-logging LOG-032 | J-OI-16, J-OI-17 |
| OI-147 | After a cancellation, a time limit, a lost session or a crash, a client that knows the request ID shall be able to read the state of a mutating call through `inspect_operation` over either transport, and a retry shall reconcile the native state first and never resume a destructive step blindly. | 03 R-EXECUTION; 18 durable recovery; PW-AGENT-052 | J-OI-16, J-OI-17 |
| OI-148 | Where a request carries `_meta.progressToken`, aibox shall send for a mutating operation `notifications/progress` as `progress` states and shall send none otherwise, none for a read, and none after the result; the notifications shall not take part in a parity comparison. | 10 (progress notifications where the client supports them) | J-OI-19 |
| OI-149 | aibox shall keep every call synchronous: no background job, no polling tool and no daemon. | 03 (long builds remain synchronous calls) | J-OI-26 |

## MCP protocol and client compatibility

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-170 | aibox shall speak MCP only over the standard input and output as `protocol.transport` states, shall open no network listener, and shall offer no option that selects another transport. | 03 R-POLICY (default transport stdio); PW-AGENT transport | J-OI-20, J-OI-26 |
| OI-171 | aibox shall support the protocol versions of `protocol.claimed` and no other: it shall answer `initialize` as `protocol.negotiation` states, for each case of `fixtures/protocol/t01` to `t06`. | 10 (client compatibility tested before publishing) | J-OI-20 |
| OI-172 | aibox shall answer `initialize` with `serverInfo` `aibox` and the binary version, the capabilities of `protocol.capabilities` and the fixed `instructions`, and with nothing else. | 10 (product/version metadata) | J-OI-20 |
| OI-173 | aibox shall implement the methods of `protocol.methods.supported`, shall answer the others with -32601, and shall answer a request before `initialize` with -32600 and still accept an `initialize` afterwards. | MCP lifecycle | J-OI-20, J-OI-21 |
| OI-174 | aibox shall answer a malformed, oversized or unknown request as `errors.protocol` states, shall keep the stream framed and the session alive, and shall run no use case for it. | PW-AGENT verification (malformed and oversized request tests) | J-OI-21, J-OI-24 |
| OI-175 | aibox shall write only protocol messages to standard output and only log events to standard error in `mcp serve`, and shall reject `--format`, `--color` and `--log-format plain` there. | 03 (MCP stdout contains only protocol messages); 16 | J-OI-23, J-OI-08 |
| OI-176 | aibox shall give every tool an input schema that is closed and an output schema as `tools.outputSchema` states, and shall check each envelope before it returns it. | 18; PW-AGENT-020 | J-OI-02, J-OI-22 |
| OI-177 | The gate shall run the Go SDK client of the pinned module and the raw transcripts of `fixtures/protocol` against the built binary, offline, and shall run the tools-only profile of `compatibility.offline`. | 10 (protocol-level SDK client); PW-AGENT verification | J-OI-20, J-OI-21, J-OI-22, J-OI-06 |
| OI-178 | aibox shall be tested with a current Codex client and a current Claude client on a host phase, and the evidence shall record, per client, the members of `schemas/host-evidence.schema.json`. | 10 (test a current Codex client and a current Claude client) | J-OI-32, J-OI-33, J-OI-36 |
| OI-179 | The documentation shall claim a client and a version as compatible only under `compatibility.claimRule`, and shall name the protocol versions of `protocol.claimed` and no other. | 10 (resource support is not uniform); standards (docs agree with the binary) | J-OI-25, J-OI-36 |

## The thin CLI

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-210 | aibox shall record the CLI style of `cli.style` in `docs/adr/0004-cli-command-grammar.md` with its reason, the command table and `cli.deviations`, and shall record the decision in `docs/engineering/standards-applicability.md`. | CLI standard (one style, recorded in an ADR); environment-lifecycle (style ADR belongs to V1-09) | J-OI-25 |
| OI-211 | aibox shall offer exactly the commands of `cli.commands` with the flags, positional operands, context defaults and mappings they list, and shall reject an unknown command, an unknown flag, a repeated non-repeatable flag, a flag that the command does not list and an unlisted operand with `usage_error` and exit 2, as `fixtures/cli/grammar.json` says. | settings-and-logging CFG-056; 10 | J-OI-08 |
| OI-212 | aibox shall print help to standard output and exit 0 for `-h`, `--help` and `help [COMMAND]`, whatever other arguments follow; the help shall open with examples and shall name only the commands of `cli.commands`. | CLI standard baseline 1; 03 (unavailable operation absent from help) | J-OI-08, J-OI-26 |
| OI-213 | aibox shall print the version for `version` and `--version`, shall treat `--` as the end of options, and shall prompt only as `cli.prompts` states. | CLI standard baseline 2, 5, 8 | J-OI-08 |
| OI-214 | aibox shall accept no secret as the value of any flag. | CLI standard baseline 7; security standard | J-OI-08 |
| OI-215 | The CLI shall write the result alone to standard output (for `json` one envelope and a newline), diagnostics, logs and progress to standard error, and shall exit as `cli.exit` states. | 03; settings-and-logging OUT-001 to OUT-003 | J-OI-08, J-OI-23 |
| OI-216 | The CLI shall hold no business rule: it shall parse its arguments, call the use case of OI-009 with the normalized request, and render the result; this shall be checked by `architecture.rules` and by the parity cases. | 03 (thin CLI); PW-AGENT-010 | J-OI-03, J-OI-09 |
| OI-217 | aibox shall give each command the context default of `cli.commands[].contextDefault` and shall reject a context that the command does not list. | 10 (explicit context); 18 | J-OI-08 |

## Redaction, channels and logging

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-250 | aibox shall apply the redaction of settings-and-logging@v1 to every result, error message, protocol error, log event, `read_logs` entry and echoed URI of this version, before it reaches any sink, and the canary of `redaction.canary` shall appear in none. | 16 R-LOGGING; settings-and-logging RED-001 to RED-003 | J-OI-23 |
| OI-251 | aibox shall emit the events of `logging.events` and `logging.reused`, each valid against the log-event schema, with the component, severity and fields stated, and no event shall hold a secret, a log line, a file's content or a resource body. | 16; settings-and-logging LOG-001 to LOG-003 | J-OI-23 |
| OI-252 | aibox shall record the `clientInfo` of the client only in `session.initialized`, bounded and redacted, as attribution. | 18 (client name is attribution only) | J-OI-23, J-OI-20 |
| OI-253 | Where `logging.required` is true and the sink is not open, aibox shall refuse a mutating call as environment-lifecycle@v2 LC-205 says and shall serve reads, resources and compatibility tools, with the warning `log_sink_degraded` in the result where the result has a `warnings` member. | 16 (read-only guide calls continue with a visible warning); environment-lifecycle LC-205 | J-OI-23 |
| OI-254 | aibox shall add no settings key and no tool input that sets output or logging, and the MCP logging format shall stay JSON Lines. | settings-and-logging CFG-055; 16 | J-OI-23, J-OI-02 |
| OI-255 | The content of an error message and of a protocol error shall state in at most 4096 characters what happened and which closed next action applies, and shall echo no input value that was not redacted and bounded. | environment-lifecycle LC-221; PW-AGENT-032 | J-OI-21, J-OI-23 |

## Limits

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-280 | aibox shall reject an MCP message or a CLI result over 1 MiB, a path over 4096 characters and an identifier over 128 characters with `invalid_input`, before it allocates or delegates. | 18 R-LIMITS | J-OI-24, J-OI-21 |
| OI-281 | aibox shall run at most 4 read operations at once per `mcp serve` process, queue at most 32 more, and return `busy` for the rest; mutating operations shall be serialized by the environment lock. | 18 R-LIMITS | J-OI-24 |
| OI-282 | aibox shall give a guide read, a template read and `help` a p95 of at most 500 ms in 30 warm runs on the recorded test VM. | 18 R-LIMITS (p95 help/version/guide <= 500 ms) | J-OI-30 |

## Documentation

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-300 | The documentation site shall contain the pages and sections of `docs.pages` and `docs.sections`, and every command in them shall be one of `docs.examples`, which are byte-identical to the commands of the journeys J-OI-22 and J-OI-31. | roadmap V1-09 docs; environment-lifecycle LC-300 | J-OI-25 |
| OI-301 | Each response example of `docs.responseExamples` shall be, after normalization, the fixture named there, and the pages shall explain `isError`, the exit code and `inspect_operation` for a partial result. | roadmap V1-09 docs (response examples); 03 | J-OI-25 |
| OI-302 | The tables of the how-to index and of the template index in `resources.md` shall be generated from the guide index and the template index and shall fail the build where they differ, and the public pages that the guides come from shall work without an MCP client. | roadmap V1-09 docs (resource indexes); 10 (public docs work without an MCP client) | J-OI-25, J-OI-07 |
| OI-303 | The pages shall state that `doctor`, `refresh`, `migrate`, shell completion, search and the reserved guides are not available, shall name no client as tested without evidence, and shall hold the terms of `docs.mustMention`. | 03 (unsupported is absent, not implied); ai-agent-accessibility (no unreleased feature as available) | J-OI-25 |
| OI-304 | The v1 site shall build with every local link resolving, and the pages shall name the policy file, the grant and `--yes` as the only approval paths. | roadmap V1-09 docs; 03 R-POLICY | J-OI-25 |

## Boundaries

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| OI-320 | aibox shall offer no remote transport, OAuth flow, network proxy, daemon or listener, and no tool that changes policy, grants authority or runs a command. | 03 Security and permissions; PW-AGENT-021 | J-OI-26, J-OI-20 |
| OI-321 | This version shall not claim in-container denial of host authority (V1-21), `doctor` or guidance generation from public documentation beyond `store.shipped` (V1-16), tmux or `refresh` (V1-11), migration (V1-20), or a supported client or platform beyond the evidence (V1-22). | roadmap | J-OI-26 |
| OI-322 | This version shall add no settings key, no policy member, no request member and no change to the result schema of another operation. | settings-and-logging; operation-core | J-OI-01, J-OI-26 |
| OI-323 | The host journeys shall run on a disposable `linux/amd64` Docker host that a human confirmed and with clients that a human started, and their evidence shall hold only booleans, digests, counts, versions and fixed identifiers. | environment-lifecycle D20, D21; human-controlled host phase standard | J-OI-31, J-OI-34, J-OI-36 |
| OI-324 | The host evidence shall be valid against `schemas/host-evidence.schema.json`, and a scan shall find in it no path, name, log line, prompt or output of a client. | environment-lifecycle LC-1xx evidence rule | J-OI-36 |

## Retired and deferred

- No ID is retired in this version.
- Deferred and not required here: `doctor` and `check_*` (V1-16); `refresh` (V1-11); `migrate` (V1-20); guides and templates beyond `store.shipped` (V1-16); in-container denial tests (V1-21); host-hook snapshot (later phase, owner question Q9); shell completion, search and schema resources (owner questions Q6, Q10); remote transports (separate threat model).
