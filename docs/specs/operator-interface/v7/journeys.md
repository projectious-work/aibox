# Operator interface: acceptance journeys (version 7)

Normative. `interfaces.json` prevails over this file. Journeys come in two kinds:

- **Offline** journeys run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox` executable, the Go SDK client of the pinned module, a raw JSON-RPC transcript runner and the fake `devcontainer` and runtime executables of `environment-lifecycle@v3` (`fakes`, `fixtures/scenarios`), extended by the scenarios `oi:logs-fixture`, `oi:logs-runtime` and `oi:logs-runtime-hang` of `fixtures/scenarios` (schema `schemas/oi-scenario.schema.json`, separate from the frozen fake-scenario schema; each names a lifecycle scenario as its `base`). A fake that receives an argument vector outside its scenario records it in `unexpected.log` and the journey fails.
- **Host** journeys run on a disposable `linux/amd64` Docker host with real clients that a human starts, and write evidence that holds only booleans, digests, counts, versions and fixed identifiers (`schemas/host-evidence.schema.json`). A human confirms that the host is disposable.

## Common setup (offline)

- `P` is a copy of `examples/minimal` in a new temporary directory, canonical; `POL` is a copy of `fixtures/policy/operator-policy.logs.json` (or, for grants, the lifecycle `operator-policy.grants.json`) written with mode 0600 outside `P`, `principal` the effective user, `allowedRoots` the temporary parent and the context `fake` with the fingerprint of the scenario's engine, as environment-lifecycle@v3 specifies.
- A CLI call is `aibox <command> --project P --policy POL --format json --log-format jsonl --request-id <ID>` with `--runtime-context fake` where the command needs one; an MCP call goes through the SDK client with the same values as members. `<ID>` is unique per call. Placeholders in `fixtures/parity/cases.json` and the transcripts (`<ROOT>`, `<ID>`, `<POLICY>`, `<DIGEST>`, `<STALE>`, `<C1>`, `<SWAPPED>`, `<PRIOR_ID>`, `<EXPIRED_POLICY>`, `<MISSING>`) are replaced by the test; for the scenario `oi:logs-fixture` `<ID>` is `CURRENT` (the request ID whose events the aibox log source excludes). Results are normalized as environment-lifecycle@v3 `results.normalization` says only where a result is compared with a fixture file; two transports are compared raw (`parity.equalRaw`).
- For the scenario `oi:logs-fixture` both calls of a pair use `CURRENT` (the one exception to a unique `<ID>`) and logging is off. The home directory, the state directory and the environment of every run are temporary; no developer settings, credentials or network are used.

## Journeys

### J-OI-01: Contract coherence

- **Kind:** offline.
- **Covers:** OI-041, OI-113, OI-322.
- **Steps:** Run `uv run --script scripts/spec/validate-contracts.py` and `node scripts/spec/validate.mjs` with the checks of this version registered, and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/docs/specs/operator-interface/v7/schemas/<name>`. Every fixture of `fixtures/INDEX.json` validates against its schema with format checks, and every `invalid` fixture is rejected. The error codes of `interfaces.json` equal the enum of the result schema, each code has the category, retryable flag and next action of its allOf rule and of operation-core@v1 `errors.codes`, and the five codes of `errors.differsFromLifecycle` differ from environment-lifecycle@v3 exactly as listed (category, retryable and next action all compared), the goldens of `fixtures/store/golden` and the log windows of `fixtures/logs/expected.json` equal what the reference generator and reader compute, the parity scenarios resolve against the outcomes of their scenarios, `check-specs --base origin/main` reports no error for a path under `spec/operator-interface/` (the 91 errors of environment-lifecycle@v3 and harness-state@v2 are upstream defects, recorded in `overview.md` and fixed in their v3), every requirement cites existing journeys, every journey is cited by a requirement, and tracked files equal files on disk with nothing ignored.

### J-OI-02: Registry per context

- **Kind:** offline.
- **Covers:** OI-001, OI-002, OI-003, OI-004, OI-005, OI-006, OI-031, OI-036, OI-039, OI-043, OI-051, OI-065, OI-101, OI-176, OI-254, OI-330, OI-333.
- **Steps:** Start the built binary as `mcp serve --context knowledge`, `--context local` and `--context operator --policy POL` (POL as in the common setup). With the Go SDK client call `tools/list`, `resources/list` and `resources/templates/list` in each; normalize them into `schemas/registry.schema.json` form. Call `tools/list` twice and after a call of every tool. Start the server in a project whose files hold text that looks like a tool definition. Start with an environment that makes two names collide (test seam). With the test seams that make `get_guide` exceed the size bound and that make `get_template` panic, call each tool.
- **Expected:** Each normalized list equals `fixtures/registry/<context>.json`: names, descriptions (exactly), annotations, member lists, absent names; the local registry lists `check_workspace`, `inspect_operation` and `refresh_workspace`, and the operator registry lists `migrate_apply`, `migrate_preview` and `migrate_rollback` that neither the local nor the knowledge registry lists. No context lists a name of `registry.absent` (which no longer holds `refresh_workspace`). The tools of a context are the same in every list, the project text changes nothing, no resource or tool takes a policy, requester or settings member, the operator registry lists all its tools although the policy lists fewer operations, and the collision start exits 5 with a bootstrap diagnostic. A server-side failure is a failed knowledge result with code `invalid_input`, next action `read_guide`, the member `kind` `guide` or `template` and a message that says it is not an error of the request; the session continues (OI-176).

### J-OI-03: One core, two adapters

- **Kind:** offline.
- **Covers:** OI-001, OI-008, OI-009, OI-010, OI-216, OI-342.
- **Steps:** Run `go list -deps` for every package and check `architecture.rules`; run the table test over `operations` and `knowledgeSurface`; run the adapters against a recording use case.
- **Expected:** A1 to A5 hold, with `cmd/aibox` as the CLI adapter and composition root. Each operation of `operations` has one entry point that both adapters call, each of `cliOnlyOperations` one that only the CLI calls, each resource of `knowledgeSurface` one entry point that the MCP adapter calls by name with an equal normalized request value; the recording use case receives equal values from the CLI and from MCP for each parity case; no adapter starts a process of the aibox binary.

### J-OI-04: Knowledge store generation and drift

- **Kind:** offline.
- **Covers:** OI-050, OI-054, OI-055, OI-056, OI-059, OI-066, OI-068, OI-341.
- **Steps:** Run the generator on `fixtures/store/source.json` twice; compare with `fixtures/store/golden` (nine files) and verify that the committed set equals the complete generator output. For each case of `fixtures/store/drift.json` apply its mutation to a copy of the fixture store and run the generation or its verification. Load the fixture store with a guide whose `appliesTo` does not parse, with a template whose range excludes the product version, with a non-semver product version (a test build) and with the product version `1.2.3+build5`; run the generator with a non-semver product version.
- **Expected:** The two runs are byte-identical and equal the goldens (guide index, template index, the bodies of `alpha` and `beta`, the schema copy, its metadata and `schema-list.json`, the template files of `gamma`) under `store.serialization` and `store.body` (the blank line after the front matter is removed); each digest equals the recomputation by the stated rule. When a mutation causes two reasons, the first of `store.driftOrder` is reported. Each mutation fails with exactly its `expectFailure` reason and no output is written. A guide, a template or an index with a shortcode, a secret-shaped string or an oversize file is never embedded. The first two fail the load with the store error; the non-semver product version is not checked; build metadata is accepted; the generator fails the non-semver version (OI-341).

### J-OI-05: Guide, template and product resources

- **Kind:** offline.
- **Covers:** OI-030, OI-037, OI-050, OI-051, OI-052, OI-053, OI-057, OI-058, OI-059, OI-060, OI-062, OI-063, OI-065, OI-067, OI-334.
- **Steps:** With the Go SDK client on the fixture store (test seam) and then raw transcripts t10 to t20: read the product resource, both indexes, a guide, a template, each template file URI, an undeclared topic, an undeclared template, an undeclared schema, `aibox://guides/v2/start`, a schema by name, and the malformed URIs of t12 to t20 and t34. Run it from a directory that holds a symbolic link named like a topic and with a different environment.
- **Expected:** Each success is valid against its schema with the media type of `resources.mimeTypes` and the `_meta` members; the indexes are at most 16384 bytes; the template files equal the sources byte for byte; reads give equal bytes in the two directories. The errors are exactly those of `resources.errors` with `error.data.code`. No file outside the store is opened (a file-access recorder shows none), nothing is written, reserved ids are not found, and reading never touches a project.

### J-OI-06: The compatibility tools equal the resources

- **Kind:** offline.
- **Covers:** OI-064, OI-177.
- **Steps:** With a tools-only client profile that never calls `resources/*`, call `get_guide` and `get_template` for every shipped id, for an undeclared id, with `version` `v1` and `v2`, with an extra member and with an invalid id; compare with the resource reads.
- **Expected:** Each success result is valid against `schemas/knowledge-result.schema.json` and its `text`, files and `sourceDigest` equal the resource bytes. Each failure has `isError` true and the code of OI-057 (fixtures/knowledge). An extra member and an invalid id are protocol errors -32602 with `invalid_input`.

### J-OI-07: The shipped store equals the shipped documentation

- **Kind:** offline.
- **Covers:** OI-052, OI-054, OI-061, OI-302.
- **Steps:** Generate the real store from `docs-site/content/docs/guides`, `templates/src`, `templates/knowledge` and the schema files of `store.shipped` and run the verification that the committed generated files are current.
- **Expected:** The generated index lists the topics and templates of `store.shipped` only; each topic body equals its own guide page without front matter, the level-2 sections of each guide are exactly `store.guideSections`, except the guides of `store.guideSectionExempt`, which keep their own sections, the interface pages and the V1-08 lifecycle page are unchanged and are not guide sources, sizes are within the limits, the template files equal the sources, the schema copies equal their files, and the generated tables of `resources.md` equal the indexes.

### J-OI-08: CLI grammar and exit codes

- **Kind:** offline.
- **Covers:** OI-002, OI-006, OI-102, OI-103, OI-175, OI-211, OI-212, OI-213, OI-214, OI-215, OI-217, OI-331, OI-336, OI-347.
- **Steps:** Run each case of `fixtures/cli/grammar.json` with the built binary in a clean temporary home; add `aibox --version`, `aibox help logs` and `aibox status --help`. Run g34 (`operation status --context local --policy P`) and the migrate cases g28 and g38 to g42.
- **Expected:** Each case has its exit code, its stream use (`stdout` empty, an envelope or text; `stderr` empty, bootstrap, events or text), the reason or the error code named, and the strings it must or must not hold. Help names only the commands of `cli.commands`, opens with examples, ignores the other arguments, and exits 0; `mcp serve` refuses `--format`, `--color`, plain logging, `--policy` outside the operator context, a missing policy in it, and `--migration-decisions` outside the operator context or with a relative path (g41, g42); help lists `migrate`; `migrate preview` with `--source`, `--destination` or an operand, and `migrate apply --yes` without `--plan-id` and `--digest`, are `usage_error` (g28, g38 to g40). `--` may stand before the operand of `target verify` (g50). Usage errors are also `target` without `verify`, `target verify` without its operand or `--target-policy`, with two operands or with `--policy`, and `--target-policy` on another command (g43 to g48). g34 is a `usage_error` with exit 2 (OI-331).

### J-OI-09: Read parity

- **Kind:** offline.
- **Covers:** OI-009, OI-010, OI-011, OI-015, OI-016, OI-036, OI-216, OI-331, OI-336.
- **Steps:** Run the cases p01 to p04, p10 to p12, p31, p45 and p51 of `fixtures/parity/cases.json` through the built CLI and through the Go SDK client with equal policy and fakes. Compare as `parity.compare` (raw, `parity.equalRaw`). Record an operation with the CLI and read it with the MCP `inspect_operation`; run the grammar case g31.
- **Expected:** Each pair equals in every compared member, `isError` equals (exit code not 0), `structuredContent` equals the JSON text of `content[0]`, and the MCP result equals the fixture where one is named. The record of the CLI call is readable through MCP; the local `inspect_operation` over the local store is covered by J-OI-37 and p35 and p36; `operation status --context local` for an unknown ID gives `unknown_operation` (g31).

### J-OI-10: Mutation parity

- **Kind:** offline.
- **Covers:** OI-011, OI-012, OI-016, OI-033.
- **Steps:** Run p13 to p18, p28, p29, p47 to p50 and p52 through the CLI with `--yes`, the IDs and the digest (or the invocation) and through MCP with the matching grants, on equal fakes; compare the result, `calls.log`, `unexpected.log` and the saved record.
- **Expected:** The results equal as `parity.compare` states; the child argument vectors and their order are equal; `unexpected.log` is empty; the records differ only in the members that `parity.record` names (`operationId`, `grantId`, `createdAt`, `updatedAt` and inside `result`: `requestId`, `actors.initiator`, the `operation-record:` evidence entry, `data.observedAt`). The fake state, the record directory and the lock directory are reset between the CLI run and the MCP run.

### J-OI-11: Refusals, invalid input and denial before effects

- **Kind:** offline.
- **Covers:** OI-011, OI-013, OI-014, OI-016, OI-033, OI-034, OI-042, OI-344.
- **Steps:** Run p02, p05, p07 to p09, p19, p21, p32, p46, p48, p50, p51, the MCP-only case p20 (an expired grant: the CLI is authorized by the invocation and ignores grants), the transcript t22 and the grammar cases g25, g30 and g40: no policy, an operation not in the policy, no grant, an expired grant, a wrong root, a stale digest, a schema violation, a swapped container.
- **Expected:** Each refusal has the code, outcome and exit of its case in both transports (a closed-schema violation is -32602 with `invalid_input` over MCP and exit 2 with an `invalid_request` result over the CLI). `calls.log` holds no child call for a refusal that precedes the probe, no record exists for `not_authorized`, and no container changed.

### J-OI-12: read_logs: the aibox source

- **Kind:** offline.
- **Covers:** OI-035, OI-100, OI-101, OI-102, OI-103, OI-104, OI-105, OI-108, OI-109, OI-112, OI-113, OI-332, OI-340, OI-344.
- **Steps:** Run the windows of `fixtures/logs/expected.json` through CLI and MCP, with `logging.file` set to the fixture rotation set, in the local context (the windows are recomputed by the reference reader, not read from a typed list), and the cut-boundary file of `fixtures/logs/cut`; then with no `logging.file`, with a `logging.file` outside the permitted root and with a symbolic link as the file; then with `--source runtime` in the local context, `--source aibox` and `--source session` in the operator context; put the canary in the environment as `OI_V109_TEST_TOKEN` (a name that settings-and-logging@v1 does not register and that matches the secret name pattern) (the fixture log holds it in the returned event req-7). Make the record store unavailable (a directory that cannot be created) and call `read_logs` with a valid policy and `inspect_operation`.
- **Expected:** Each window returns the entries, `truncated`, `truncatedBy` and `skippedLines` of its case, oldest first, never the events of the call's own request ID, with the canary of req-7 replaced by `[redacted]`, the canary across the 4096 cut also replaced, and no escape sequence; results are valid against the result schema and equal r01 and r02 (p03, p31); a `logging.file` outside the permitted root, directly or through a symbolic link, is refused at settings resolution with `path_escape` and exit 2 and the server does not start, while a symbolic link whose target is inside the root is not read (`source_unavailable`, exit 4); the cut-boundary case shows `truncatedBy` `line_length`. No logging.file gives r03 (exit 4). The rejected combinations (runtime in local, aibox and session in operator, runtime without `resourceId`) are `invalid_request` with `invalid_input`, exit 2. No file is created or modified, no lock is taken and no record is saved. `read_logs` is served and `inspect_operation` returns `operation_record_unavailable` in the operator context; the local reads are unaffected (OI-340).

### J-OI-13: read_logs: the runtime source

- **Kind:** offline.
- **Covers:** OI-034, OI-100, OI-101, OI-103, OI-106, OI-107, OI-108, OI-109, OI-110, OI-112, OI-113, OI-338.
- **Steps:** With the scenario `oi:logs-runtime` (a fake runtime that answers `logs`) and the policy of `fixtures/policy/operator-policy.logs.json`: read with `resourceId` and without it (the CLI and the schema refuse the absence: p32, g30); with a stale digest; with a swapped container (s07); with a policy that does not list `read_logs`; with a child that fails; with a log of 600 KiB, a 5000 character line, control characters and a prompt-injection text.
- **Expected:** The argument vector is exactly `readLogs.sources.runtime.argv` with `--tail tailLines+1` and nothing else is called beyond the discovery; `truncatedBy` `lines` is set only where more lines than `tailLines` came back; entries are in the order of `readLogs.sources.runtime.order`; results equal r04, r05, r06, r07, r12; the output is cut at 256 KiB per stream (the first line of a truncated stream always dropped, `child_tail`), 1000 entries, 4096 characters and the 262144-byte envelope with the matching `truncatedBy`; a canary that crosses the 4096 cut or is split by an escape sequence is redacted (scenario `oi-logs-runtime-split`, r15); control characters are gone; the injection text appears only as an entry's `text`, `untrusted` is true and no error message or next action holds it; no lock, no record.

### J-OI-14: Default off and the authorization matrix

- **Kind:** offline.
- **Covers:** OI-030, OI-031, OI-032, OI-033, OI-034, OI-035, OI-038, OI-039, OI-041, OI-043, OI-060, OI-335, OI-347.
- **Steps:** For every row of `authorization.defaultOff` and every operation of `operations`, in each context, call the tool or command with no policy, with a policy that lacks the operation, with a policy without grant, and with the matching grant; start `mcp serve` with `--policy` in the local and knowledge contexts and without it in the operator context; start with an invalid policy. Start with an invalid policy once for each reason of `authorization.policyRejectedReasons` (`path`, `unreadable`, `not_regular`, `changed`, `owner`, `writable`, `parent`, `too_large`, `schema`, `principal`).
- **Expected:** Only the rows that the table lists as on work without enabling; each mutation without a grant is `not_authorized` with no effect; reads need no grant; a grant authorizes only its own request (environment-lifecycle@v3 J-LC-10 rules); `--policy` outside the operator context and a missing policy are `usage_error`; an invalid policy gives `policy.rejected` once and `not_authorized` for every operator call; no tool, resource or prompt changes policy or approves. Each start emits one `policy.rejected` whose `reason` is the expected token (OI-335).

### J-OI-15: CLI cancellation

- **Kind:** offline.
- **Covers:** OI-111, OI-140.
- **Steps:** Run p22, p23, p25 through the CLI: send SIGINT or SIGTERM at the step of the scenario; add a read that is cancelled before the runtime answers.
- **Expected:** The envelope is the case's, the exit code is 130, a mutating call that left an effect is `partial` and one that left none is `cancelled`, a read is `cancelled`; the child process group received SIGTERM and, where it ignored it, SIGKILL after 5 seconds; the record is saved; no child survives.

### J-OI-16: MCP cancellation

- **Kind:** offline.
- **Covers:** OI-036, OI-111, OI-141, OI-142, OI-146, OI-147, OI-340.
- **Steps:** Run the cancel cases p22, p23, p25 through the Go SDK client with `notifications/cancelled` at the same step; run the transcripts t26, t27, t28; read the record with `inspect_operation` from MCP and from the CLI. Send `notifications/cancelled` with `requestId` 1.5 for a call whose id is 1, with `"1"` for a call whose id is 1, and with 1.
- **Expected:** The record, the effects and the events equal those of J-OI-15; a reply that arrives is the CLI's envelope and its absence is accepted; `request.cancel_received` and `operation.cancelled` are emitted; a cancel of an unknown id and of `initialize` has no effect and no reply; the session continues; `inspect_operation` returns the record to both transports. 1.5 and 1 cancel the call with id 1 (float64 then int64 matching), the string `"1"` does not (OI-141).

### J-OI-17: Shutdown with a call in flight

- **Kind:** offline.
- **Covers:** OI-143, OI-146, OI-147.
- **Steps:** Start `mcp serve --context operator` with a hanging fake `up`; call `start_environment`; then (a) close standard input, (b) in a second run send SIGTERM, (c) in a third SIGINT. Read the record afterwards with the CLI.
- **Expected:** In each run the call is cancelled as in J-OI-16, the server exits within 5 + 10 + 2 seconds, with 0 for (a) and 130 for (b) and (c), emits `process.shutdown` and `process.finished`, leaves no child and no half-written record, and the record is `partial` or `cancelled` as the effect says.

### J-OI-18: Time limits and partial results

- **Kind:** offline.
- **Covers:** OI-111, OI-144, OI-145.
- **Steps:** Run p24, p26 and the cancel case of s11 with `--timeout 1` (CLI) and with a server started with `execution.timeoutSeconds` 1 (MCP); a read that exceeds its limit; a tool call that tries to set a limit.
- **Expected:** A mutating call with no effect is `timed_out` with exit 124; with an effect it is `partial` with `completedEffects` or `unknownEffects`; a read is `timed_out`, never `partial`; both are normal tool results with `isError` true; a limit member in a tool input is a protocol error; the default limits are 30 and 3600 seconds (component test).

### J-OI-19: Progress notifications

- **Kind:** offline.
- **Covers:** OI-148.
- **Steps:** Run transcript t29, and the same calls through the Go SDK client with and without a progress token, for a mutating call, a read and a resource read.
- **Expected:** With a token, a mutating call sends `notifications/progress` with increasing integer `progress`, no `total`, and a `message` in `validated`, `authorized`, `executing`, `inspected` as `progress.mapping` says (one per matching record save; the count is 3 + the executing saves), none after the result; without a token, for a read and for a resource read none is sent; the results are unchanged.

### J-OI-20: Protocol negotiation and capabilities

- **Kind:** offline.
- **Covers:** OI-038, OI-063, OI-170, OI-171, OI-172, OI-173, OI-177, OI-180, OI-252, OI-320.
- **Steps:** Run the transcripts t01 to t09, t30 to t33 and t35, and the SDK client's own initialize (the pinned client tries `server/discover` first and falls back).
- **Expected:** A request for 2025-06-18 or 2025-11-25 is answered with it, any other (2026-07-28, 2025-03-26, 2024-11-05, 1999-01-01) with 2025-11-25; a request with the stateless `_meta` of 2026-07-28 is -32022 with `{supported: [2025-11-25, 2025-06-18], requested}`, `server/discover` without it -32601, and the SDK client connects with 2025-11-25; `serverInfo` is `aibox` with the binary version; the capabilities are exactly `tools` and `resources` as empty objects (no `logging`, no `listChanged`, no `subscribe`); `instructions` is the fixed text of at most 1024 characters with no path or secret; `resources/subscribe` is -32601; no elicitation, sampling or roots request is sent in a full session; the product resource names the same versions.

### J-OI-21: Protocol robustness

- **Kind:** offline.
- **Covers:** OI-004, OI-014, OI-057, OI-173, OI-174, OI-177, OI-255, OI-280.
- **Steps:** Run the transcripts t08 to t25, t34 and t36 against each context (the unmatched URI of t34 and the oversize id-last line of t36 included).
- **Expected:** Each reply has the code and `error.data.code` of its transcript; the stream stays framed and the session continues after each; no use case, record or child call happened for any of them; standard output holds only protocol messages.

### J-OI-22: A protocol client session (the V1-09 demo, offline)

- **Kind:** offline.
- **Covers:** OI-007, OI-015, OI-017, OI-176, OI-177.
- **Steps:** With the Go SDK client of the pinned module: `aibox mcp serve --context knowledge` (guides and templates only), then `aibox mcp serve --context local`; initialize; list tools and resources; call `inspect_workspace` for `examples/minimal` with a request ID; read `aibox://guides/v1/start`; call `get_guide`; then `aibox inspect --context local --project examples/minimal --format json` through the CLI. Repeat with `--context operator --policy POL` against the fakes for `inspect_environment` and `read_logs`. Repeat the guide read with the test seam that makes `get_guide` fail inside the server (too large; then a panic).
- **Expected:** The MCP and CLI results of `inspect_workspace` are equal apart from `observedAt` and the request ID, validate against the schema in force, and `isError` is false; the guide read equals `get_guide`; the operator session lists its tools and the two reads equal the CLI. The commands of this journey are the examples of `docs.examples`. Both failures are the failed knowledge result of `store.knowledgeFallback`, with `kind` `guide`, and the client session continues (OI-176).

### J-OI-23: Redaction, channels and logging

- **Kind:** offline.
- **Covers:** OI-108, OI-175, OI-215, OI-250, OI-251, OI-252, OI-253, OI-254, OI-255, OI-337, OI-339, OI-343.
- **Steps:** Run one call of every tool and resource and every CLI command with the canary (in the environment under the name `OI_V109_TEST_TOKEN`), in the project files read by the call, in a log line, in `clientInfo`, in a URI and in a tool input; run with `logging.required` true and no sink; with level `off`.
- **Expected:** The canary is in no standard output, standard error, result, protocol error, resource, record or log file. Standard output holds only the result (CLI) or protocol messages (MCP); every log event is valid against the log-event schema and is one of `logging.events` or `logging.reused`; `session.initialized` holds the bounded `clientInfo`; with no sink a mutating call is refused `operation_record_unavailable`, a read, a resource and a compatibility tool succeed, and a `log_sink_degraded` warning is present where the result has a `warnings` member.

### J-OI-24: Limits and concurrency

- **Kind:** offline.
- **Covers:** OI-112, OI-174, OI-280, OI-281, OI-337.
- **Steps:** Send a line of 1 MiB + 1 byte (id first, then t36 with the id last), a path of 4097 characters, an identifier of 129 characters; read a log whose envelope would pass 262144 bytes and check the largest outgoing message; start 40 reads at once against a fake runtime that waits.
- **Expected:** Each excess is `invalid_input` (t24 and t36: -32600 with id null) before any allocation or child call and the session lives; no outgoing message exceeds 1 MiB and the log read stops at the envelope bound with `truncatedBy` `bytes`; at most 4 reads run at once, 32 wait, and the rest return `busy` (r11) with exit 5; no mutation runs twice on one environment.

### J-OI-25: Documentation

- **Kind:** offline.
- **Covers:** OI-035, OI-179, OI-210, OI-300, OI-301, OI-302, OI-303, OI-304, OI-345.
- **Steps:** Run `./scripts/build-docs.sh --destination <dir>` and the documentation checks: the pages and sections of `docs.pages` (the guide pages included), the commands, the response examples, the generated tables, the mentions, the ADR and the applicability row, all local links.
- **Expected:** Every page and section exists with the anchors of `docs.sections`; every command is an example of `docs.examples`; each response example equals its fixture after normalization; the generated tables equal the indexes; each `docs.mustMention` term is present; the pages name no client as tested, name 2025-06-18 and 2025-11-25 as supported and 2026-07-28 as not supported, say that the local context is not a security boundary and that `logging.file` must be set for the `aibox` log source; the ADR of `cli.adr` holds the style, reason, command table and deviations; the site builds with no broken link.

### J-OI-26: Boundaries and absent operations

- **Kind:** offline.
- **Covers:** OI-006, OI-040, OI-062, OI-149, OI-170, OI-212, OI-320, OI-321, OI-322.
- **Steps:** Check the registries, the help, the flags and the documentation against `registry.absent`, `notIncluded` and OI-040, OI-149, OI-170, OI-320, OI-321; copy `fixtures/hooks/devcontainer.json` into `P` and, with the digest of `P` in place of the placeholder digest of the grants, call `start_environment` with `fixtures/policy/operator-policy.hook-refused.json` and then, from the same start state, with `fixtures/policy/operator-policy.hook-allowed.json` (the two differ in `allowHostHooks` only); run `up --no-input` and then `up --yes --expected-input-digest` with that digest in the CLI.
- **Expected:** None of the absent names, commands, flags or listeners exists (`refresh`, `operation status --context local` and, in the context operator, `migrate preview`, `migrate apply` and `migrate rollback` are present from this version, so g28 and g38 refuse only the flags `--source` and `--destination`: g27 is `unsupported_definition`, exit 4, outside a container, and g31 is `unknown_operation`); the grant without `allowHostHooks` and `up --no-input` are refused `not_authorized` with no effect; the grant with it and the confirmed `up` succeed and the fake `devcontainer` receives one `up`; no call opens a network socket (a socket recorder shows none); there is no background job; the documentation states what is not available.

### J-OI-27: Schema resources

- **Kind:** offline.
- **Covers:** OI-067, OI-068.
- **Steps:** With the Go SDK client on the fixture store (test seam) and then on the real store: list resources and templates, read every schema of `store.shipped.schemas` and the fixture schema `sample`, read an undeclared name, `aibox://schemas/v1/index` and `aibox://schemas/v2/sample`, and run the transcript t34. Generate the store with a schema source that is not JSON and with one that would make a read result exceed 1 MiB.
- **Expected:** Each schema is listed, sorted by URI, with the media type `application/schema+json`; a read returns one contents entry whose `text` is the file bytes verbatim, at most 65536 bytes, with `_meta` `productVersion`, `storeVersion` and the digest of those bytes (equal to `fixtures/store/golden/schema-sample.meta.json` for the fixture); the three templates of `resources/templates/list` are `guides`, `templates` and `schemas`; the undeclared name is -32002 `unknown_schema`, `index` is -32602, a foreign line is -32002 `unknown_version`; the two generation failures are `invalid_schema` and `oversize`; the schema names equal the files they name.

### J-OI-38: Start with a rejected user settings file

- **Kind:** offline.
- **Covers:** OI-346.
- **Steps:** In a temporary home whose `~/.config/aibox/settings.json` holds an unknown key, start `mcp serve --context knowledge`, `--context local` and `--context operator --policy POL`; with the Go SDK client list the tools and call every tool of the context (the operator server with a grant that matches `build_environment` and `migrate_apply`); run the CLI `doctor --context local --project P --format json` against the same home. Then start `mcp serve` with `logging.format` `plain` in the file (CFG-054), with `--settings-file` naming a missing file and with a relative `--env-file`.
- **Expected:** The first three servers start; stderr holds one `settings.rejected` event each; `tools/list` equals the registry golden; the resources, `get_guide` and `get_template` answer as without the fault; `check_workspace` (local) and `check_environment` (operator) return the failed finding `settings.resolve` that names the layer `user`, the key and the reason `unknown_key`, equal to the CLI doctor in `parity.compare`; every other tool returns the failed `invalid_request` envelope with `invalid_input` and `isError` true, starts no child and writes no record; the operator server evaluates no grant and takes no policy location from the file; the other three starts exit 2 with a bootstrap diagnostic and nothing on standard output.

### J-OI-37: Local additions of V1-11

- **Kind:** offline.
- **Covers:** OI-330, OI-331, OI-332, OI-333, OI-334, OI-345.
- **Steps:** With the built binary and the scenarios `tw:refresh-workspace` and `tw:session-log` of `terminal-workspace@v2` (a fake tmux, a temporary home; the scenario files `fixtures/scenarios/refresh-workspace.json` and `session-log.json` of terminal-workspace@v2, selected by the prefix `tw:`): run the cases p33 to p38 of `fixtures/parity/cases.json` through the CLI and through the Go SDK client; run the grammar cases g03, g10, g27, g31, g33 and g34; list the local registry and compare it with `fixtures/registry/local.json`; read the advertised schema `aibox://schemas/v1/read-logs-result` and validate the result of p37 with it; place a record by hand in the operator store and read it through the local `inspect_operation`.
- **Expected:** Each pair equals as `parity.compare` states, the results are the fixtures of `terminal-workspace@v2` that the cases name, `refresh_workspace` and the local `inspect_operation` are registered in the context `local` only, the local `inspect_operation` returns `unknown_operation` for the record in the operator store and the reverse, the schema resource accepts the `session` result, the theme scope is a `usage_error`, and the behaviour journeys J-TW-16, J-TW-19, J-TW-20 and J-TW-21 of `terminal-workspace@v2` pass on the same binary.

### J-OI-30: Latency record

- **Kind:** host.
- **Covers:** OI-282.
- **Steps:** On the recorded 2-core 4 GiB Linux VM, 30 warm runs of `aibox help`, `aibox version` and a guide resource read through a client.
- **Expected:** p95 of each is at most 500 ms; the evidence holds `samples` and `p95Millis` (OI-282).

### J-OI-31: The demo on the host

- **Kind:** host.
- **Covers:** OI-017, OI-323.
- **Steps:** On the disposable host: build the binary; run `aibox inspect --context local --project examples/minimal --format json`; start `aibox mcp serve --context local` with the SDK client and call `inspect_workspace` for the same project; start the documented operator command `aibox mcp serve --context operator --policy /etc/aibox/operator-policy.json` with a disposable policy at that path (or its test equivalent); then run `aibox logs --context local --source aibox --tail 20 --project examples/minimal --log-file demo.log --format json` and `aibox status --project examples/minimal --format json` with a disposable operator policy.
- **Expected:** The MCP and CLI results are equal as `parity.compare` states and validate against the schemas; the evidence records `parity.cases` and `mismatches` 0.

### J-OI-32: A real client: Codex

- **Kind:** host.
- **Covers:** OI-178.
- **Steps:** A human starts a current Codex client with the documented `mcp serve --context knowledge` and `--context local` commands and asks it to list the guide topics, read one guide, read a template and call `inspect_workspace` for `examples/minimal`.
- **Expected:** The evidence holds a client entry `codex` with its version, the negotiated protocol version, and the booleans of `host-evidence.schema.json`. Where `modelReadGuide` is false, `compatToolNeeded` is true and the guide was read with `get_guide`.

### J-OI-33: A real client: Claude

- **Kind:** host.
- **Covers:** OI-178.
- **Steps:** The same as J-OI-32 with a current Claude client.
- **Expected:** The evidence holds a client entry `claude` with the same members.

### J-OI-34: Guarded lifecycle through MCP on a real engine

- **Kind:** host.
- **Covers:** OI-323.
- **Steps:** On the disposable linux/amd64 Docker host, with the pinned Dev Container CLI and a policy with grants: through the SDK client call `inspect_environment`, `build_environment`, `start_environment`, `stop_environment`, `remove_environment` with matching grants; call each once without a grant and once with a swapped container ID; repeat `up` and `stop` through the CLI and compare; cancel an `up` through `notifications/cancelled`.
- **Expected:** Granted calls succeed and equal the CLI; ungranted and swapped calls are refused with no effect; decoy containers are untouched; the cancelled `up` leaves a `partial` or `cancelled` record that `inspect_operation` reads; cleanup removes only what the run created by full ID (environment-lifecycle@v3 D21).

### J-OI-35: Runtime logs on a real engine

- **Kind:** host.
- **Covers:** OI-114.
- **Steps:** On the same host read the log of a started container through `read_logs` (MCP) and `aibox logs` (CLI) with a container that writes to standard output and standard error.
- **Expected:** Both return equal entries with `stream` and `timestamp`, `untrusted` true, bounded; a container that wrote a canary shows it redacted.

### J-OI-36: Host evidence hygiene

- **Kind:** host.
- **Covers:** OI-178, OI-179, OI-323, OI-324.
- **Steps:** Validate the evidence of J-OI-30 to J-OI-35 against `schemas/host-evidence.schema.json` and scan it for a path, a name, a log line, a prompt or a client output.
- **Expected:** The evidence is valid, holds only booleans, digests, counts, versions and fixed identifiers, and the documentation's client table is exactly the clients with `passed` true.
