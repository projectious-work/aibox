# Operator interface: overview (version 7)

Version 7 is version 6 plus one command, `aibox target verify` of `target-handover@v1`; see `CHANGES.md`. Its status is in `SPEC.toml`. The command has no MCP tool, because the target policy decides whom the user trusts and an agent must not choose it. The text below is that of version 6 and earlier and is kept.

Version 6 is **frozen** (2026-12-22) for roadmap phase V1-21; see Approval (version 6). It is version 5 plus the changes that `trust-boundary@v1` lists under `operator-interface@v6`; see `CHANGES.md` and `## Version 6`. The text below that is that of earlier versions and is kept for the parts that did not change. Where it says that host hooks stay refused (Q9, D11), version 6 replaces it.

## Version 6

| Change | Why |
|---|---|
| A host hook runs after an approval bound to the input digest; over MCP the grant member `allowHostHooks` gives it (OI-040). | The owner answered on 2026-12-22 that aibox shall not simply refuse host hooks (`trust-boundary@v1`, Answers of the owner). That aibox asks first is a decision of the integration owner, not part of that answer. |
| The context `local` is no security boundary on a host, without a date (OI-035). | TR-002; a delegated decision of the integration owner. |
| Composition with `environment-lifecycle@v3` and `credential-transfer@v3`. | Both carry the trust boundary. |
| `read_logs` redacts a secret that a format character splits (OI-108). | `trust-boundary@v1` TR-052. |
| The result schema of `inspect_workspace` is `schemas/inspect-result.schema.json`. | The entries of `credential-transfer@v3` fail the schema of `harness-state@v2`; so `harness-state` needs no new version (delegated decision of the integration owner). |

Open points:

- `store.shipped.schemas.operator-policy` names the file of `environment-lifecycle@v3`, which differs from that of version 2 in `$id` and title only.
- The new result schema is not a shipped schema resource.
- J-OI-26 needs a fake engine scenario with a hook; it belongs to `environment-lifecycle@v3`.
- No implementation exists and no journey has run.

## Text of version 5 and earlier

Version 5 is **frozen** (2026-12-20) for roadmap phase V1-20 (V1-16 stays on version 4 and implements none of it): it registers the migrate operations of `v0-migration@v1`, adopts the guide set of `guidance@v3`, states the reduced start of `mcp serve` with a rejected user settings file and carries the corrections that the verification of V1-16 asked for; see `CHANGES.md` for its deltas against version 4 and `## Decisions` below. The text below is that of earlier versions and is kept for the parts that did not change.

Version 4 was **frozen** (2026-12-15), the minimal companion of `doctor@v1` and `guidance@v1` (roadmap V1-16); see `CHANGES.md` for its deltas against version 3. The text below is that of earlier versions and is kept for the parts that did not change.

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version 2 is **frozen** (2026-12-12) and supersedes version 1, which is frozen (2026-12-06). Version 1 text follows where it is unchanged; the changes are in `CHANGES.md`. Version 1 was frozen (2026-12-06) for roadmap phase V1-09, "Expand guarded MCP and thin CLI", after two independent review rounds (sage) and the integration owner's check of the round-2 fixes. Every owner decision (questions Q1 to Q14, table below) is written into the contract as answered; Q1 is corrected to (D) by integration-owner decision B1 (option (A) is infeasible with the pinned SDK) and Q14 moves the local `inspect_operation` to V1-11.

## Goal

Finish the pairing of the Go CLI and the MCP server: one catalog of operations, each reachable through both transports and implemented once as a use case; read-only guide and template resources that are on by default; operator authority that is off by default and is granted only by the host-owned policy of `environment-lifecycle@v2`; cancellation, time limits and partial results that behave the same on both transports; and a stated, tested claim of which MCP protocol versions and clients work.

## What exists and what is new

| Area | Before V1-09 | This version |
|---|---|---|
| MCP contexts | `local` (one tool) and `operator` (seven tools) | `knowledge` (default), `local`, `operator`, each with a golden registry |
| Operations | `inspect_workspace`, seven lifecycle operations | adds `read_logs` (CLI `logs`); `inspect_operation` stays operator-only |
| Resources | none | product, guide index and topics, template index and templates, schemas by name, and the compatibility tools `get_guide`, `get_template` |
| Cancellation | CLI signals; MCP SDK context only | MCP `notifications/cancelled`, shutdown on end of input and on signals, progress notifications |
| Protocol | SDK default | two claimed versions (2025-06-18, 2025-11-25), the stateless 2026-07-28 refused with -32022, tested offline with an SDK client and raw transcripts, and on a host with Codex and Claude |
| CLI | commands grew per phase | one recorded style (ADR 0005), a grammar fixture, a thin-adapter rule checked by import graph |
| Docs | lifecycle pages | six interface pages, four guide pages, generated resource indexes, response examples taken from fixtures |

## Owner decisions

| Q | Question | Answer |
|---|---|---|
| Q1 | MCP protocol versions claimed | (D) 2025-06-18 and 2025-11-25 only (corrected from (A): infeasible with go-sdk v1.8.0) |
| Q2 | Default context of `mcp serve` | (A) `knowledge` |
| Q3 | `get_guide` and `get_template` | (A) always registered |
| Q4 | Operator registry | (A) fixed, the policy refuses at call time |
| Q5 | Shipped content | (A) guides `start`, `operations`, `authority`, `lifecycle`; templates `minimal`, `curated` |
| Q6 | Shell completion | (A) not provided, a recorded deviation |
| Q7 | `--dry-run` | (A) not offered, a recorded deviation |
| Q8 | Source `aibox` in the operator context | (A) refused with `invalid_input` |
| Q9 | Host-hook snapshot | (A) not delivered; moved to V1-21 |
| Q10 | Schema resources, search, `llms.txt` | (B) schema resources `aibox://schemas/v1/{name}`; no search tool, no `llms.txt` |
| Q11 | CLI style | (A) Git-style verbs as shipped |
| Q12 | Resources in every context | (A) every context |
| Q13 | Real clients on the host phase | (A) Codex and Claude, started by a human |
| Q14 | Local `inspect_operation` | (A) moved to V1-11 with its own record store; carried out in version 2 (OI-331) |

## Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | One approval model: the policy and grants of environment-lifecycle@v2; no new member, path or code for approval. | One validator, one threat model (the lifecycle baseline names this as V1-09's starting point). |
| D2 | `mcp serve` defaults to `knowledge` (Q2 (A)). | Product chapter 18: default is the read-only knowledge mode. The explicit `--context local` of the V1-03 demo is unchanged. |
| D3 | The registry is fixed at start and lists all tools of its context whatever the policy holds (Q4 (A)). | Stable capability snapshot; a typed refusal teaches the operator what is missing. |
| D4 | `get_guide` and `get_template` are always registered (Q3 (A)). | Deterministic registry; resource support is not uniform across clients; no dependency on future host evidence. |
| D5 | Guides and templates are resources of one embedded store, version line `v1` in the URI, product version in `_meta` and the index. | URIs stay stable across releases; a store layout change is `v2`. |
| D6 | V1-09 ships the mechanism and the content that exists: guides `start`, `operations`, `authority`, `lifecycle`, templates `minimal`, `curated` and six schemas (Q5 (A), Q10 (B)). Each guide has its own public how-to page under `docs-site/content/docs/guides/`; the interface reference pages and the V1-08 lifecycle page are not guide sources. | The roadmap gives task-sized guidance, the `feature` template and Adapt a Feature to V1-16; V1-09 delivers the generator and this content. |
| D7 | `read_logs` reads three sources: `aibox` and `session` (local, `session` added in version 2) and `runtime` (operator, `resourceId` required as in the frozen request); `aibox` in the operator context is refused (Q8 (A)). The context `local` is not a security boundary until V1-21. | An operator-side aibox log mixes events of every project and client; a host that starts `local` reads the host log. |
| D8 | Logs are data: `untrusted` is always true, text is redacted, stripped of control characters and bounded. | Prompt injection through logs. |
| D9 | MCP protocol claims: 2025-06-18 and 2025-11-25 only (Q1 (D), corrected from (A) by decision B1). Any other `initialize` is answered 2025-11-25; a request of the stateless 2026-07-28 protocol is refused with -32022. | In go-sdk v1.8.0 2026-07-28 is the stateless protocol (`server/discover`, per-request `_meta`, no `initialize`) and `initialize` never negotiates it; claiming it needs its own specification and host evidence, a later version. |
| D10 | MCP cancellation cancels the use case; the reply is best effort; recovery is by `inspect_operation`. | A client that gives up cannot be relied on to read the reply; the record is the evidence. |
| D11 | Host hooks stay refused; the read-only snapshot of host-executed code that environment-lifecycle@v2 assigned to V1-09 is not delivered, and its follow-up moves to V1-21 (Q9 (A)). (Version 6 replaces this: see OI-040.) | A snapshot is a new host-code path and belongs with the trust-boundary phase. The frozen LC text is not edited; `baseline.relation` records the move. |
| D12 | CLI style A (Git-style subcommands) is recorded; `--dry-run`, completion and short options are recorded deviations (Q6, Q7, Q11 (A)). | The commands exist and follow chapter 10; renaming would break the frozen lifecycle documents. |
| D13 | Resources and the compatibility tools are registered in every context (Q12 (A)). | The same how-to is next to the tools it explains. |
| D14 | Schema resources `aibox://schemas/v1/{name}` for six schemas, read by name; no index, no search, no `llms.txt` (Q10 (B)). | The accessibility standard expects configuration schemas as resources; the policy schema is the configuration schema that an operator needs. |
| D15 | `inspect_operation` is an operator-context tool; version 2 adds the local variant over its own record store (OI-331, Q14). | No local operation saves a record before V1-11, and the operator store is the same directory as a host-local store, so a local reader would bypass LC-088 on a host. |
| D16 | The 1 MiB bound is a bound on the JSON-RPC message on the wire, in both directions, enforced by aibox's own stdio transport (`protocol.messageLimit.transport`); the `read_logs` envelope is bounded at 262144 bytes so that its message (which carries the envelope twice) stays below it. | The SDK ends the session on an oversize frame and nothing measured the outbound message; chapter 18's bound is on application input and result, a different thing. |
| D17 | Parity compares raw values; only the initiator, the request ID and `data.observedAt` are ignored. | Digests, roots and identifiers are the values most likely to diverge between adapters. |

## Scope

In: the catalog and registries; parity rules and cases; the authorization matrix; the knowledge store (guides, templates, schemas) and its generator; `read_logs`; cancellation, shutdown, time limits, progress; protocol claims and tests; the CLI grammar and ADR; redaction and events for the new surfaces; documentation.

Out (with owner phase): `doctor` and `check_*`, task-sized guidance and its synchronization with public documentation, the `feature` template and Adapt a Feature (V1-16); the refresh scope `theme` (V1-12) and the beta features of V1-13; the host-hook snapshot, in-container denial and the policy-expansion deferral (V1-21); the 2026-07-28 stateless protocol (a later version with host evidence); platform and client matrix beyond the evidence (V1-22); a schema index, a search tool, shell completion, remote transport (not scheduled).

## Places where the product description and the roadmap disagree

- Chapter 10 lists as "initial" the guide topics `features`, `tools`, `themes` and others and the template `feature`; the roadmap gives the `features` guide, the Adapt a Feature recipe and the `feature` template to V1-16. This version follows the roadmap and keeps those ids reserved, each with the phase that owns its subject (`latex` V1-13, `processkit` V1-15, `migration` V1-20, the others V1-16).
- Chapter 10 names `get_guide(topic, version)` without saying what `version` is; the URIs carry `v1`. This version defines `version` as the store line.
- Chapters 3 and 10 list `doctor`, `check_*` and `refresh` among the operations; `refresh` is registered in the context `local` by this version (V1-11, OI-330); `doctor` and `check_*` (V1-16) are absent and named in `notIncluded`.
- `environment-lifecycle@v2` gives the host-hook snapshot to V1-09 (and defers the expansion of operator policy to it); the roadmap text of V1-09 mentions neither. The owner moved both to V1-21 (Q9 (A)).
- The V1-09 docs deliverable says "complete CLI/MCP operations"; complete is read as complete for the operations that exist at V1-09.
- Chapter 3 maps both `status` and `inspect` to `inspect_environment`; the shipped CLI uses `status` for it and `inspect` for `inspect_workspace`.
- The ai-agent-accessibility standard expects the baseline resources to include configuration schemas, a changelog and licence; chapter 10 lists none of them. Configuration schemas are delivered as `aibox://schemas/v1/{name}` (Q10 (B)); a changelog and licence resource are not.
- Chapter 18 limits the "application input and result" at 1 MiB, not the protocol message. This version bounds both: the message at 1 MiB on the wire and the `read_logs` envelope lower (D16).
- Chapter 18 says that local operation record inspection cannot address the host store; the local record directory and the operator record directory are the same path (settings-and-logging `operationRecordDirectory`), so the sentence is only true if the local store is separate. The local `inspect_operation` is therefore not delivered here (D15).
- Chapter 10 says not to implement JSON-RPC by hand; the bound on the message needs a byte-bounded line reader in front of the SDK transport. This is honoured: only a frame reader bounds the bytes, and the SDK does all parsing and dispatch.

## Risks for the implementation track

Each behaviour below was read in the source of go-sdk v1.8.0 (the pinned module); the contract is the behaviour of this version, not the SDK default, and each needs a receiving middleware or own code.

- **Argument validation.** A typed `AddTool` reports a schema violation as an `isError` tool result (`mcp/server.go` `toolForErr`); OI-014 needs -32602 with `error.data.code`.
- **Message size.** The SDK bounds an inbound frame (`StdioTransport.MaxLineLength`, default 16 MiB) and ends the session on overflow; OI-174 needs a bounded frame reader that discards the line and answers with id null. The outbound bound is a rule of aibox (D16).
- **Before initialize.** A request before `initialize` gets JSON-RPC code 0; OI-173 needs -32600.
- **Prompts and log level.** `prompts/list` answers an empty list and `logging/setLevel` succeeds; both must be -32601.
- **Unmatched resource URI.** `resources/read` for a URI that matches no registered resource or template gets -32002 with no `data`; OI-057 needs `data.code`.
- **Capabilities.** Without `ServerOptions.Capabilities` the SDK declares `logging` and `listChanged: true`; the server sets the capabilities explicitly (`tools` and `resources` as empty objects).
- **Protocol versions.** `SupportedProtocolVersions` narrows the list; `initialize` never negotiates 2026-07-28; a stateless request at an excluded version gets -32022 from the SDK itself (`mcp/server.go` handle).
- **Cancellation and shutdown.** `notifications/cancelled` cancels the handler context (`mcp/transport.go`); the reply of a cancelled request is dropped. End of input does not wait for the handlers: aibox waits for its own in-flight calls (OI-143). The inspection after a cancel runs on a detached context (OI-146).
- **MCP 2025-11-25 recommends tool execution errors for input validation.** OI-014 departs from it knowingly (LC-243); the ADR records this.
- **`read_logs` runtime command.** `logs` is not in the lifecycle gap proof; the scenarios of `fixtures/scenarios` add it to the fakes (not to the native effects of environment-lifecycle@v2), under a separate scenario schema.

## Known upstream defects

`python3 .standards/standards.py check-specs --base origin/main` reports 91 errors ("CHANGES.md does not list changed file") in `environment-lifecycle/v2` (88) and `harness-state/v2` (3): the frozen `CHANGES.md` files omit changed fixtures and schemas. They are not edited here (frozen); the owner decided (2026-12-06) that they are recorded now and fixed in the v3 of those specifications. J-OI-01 requires no error for a path under `spec/operator-interface/`.

## Sources

`docs/product/v1/03-interfaces.md`, `10-interfaces-and-guidance.md`, `16-configuration-and-logging.md`, `18-operational-contracts.md`; `operation-core@v1`, `settings-and-logging@v1`, `environment-lifecycle@v2`, `credential-transfer@v2`, `harness-state@v2`; the company standards for agent-native product interfaces, CLI design and accessibility; `roadmap.yaml` V1-09, V1-11, V1-16, V1-20, V1-21.

## Decisions (version 5)

Decisions of the integration owner under the owner's delegated approval of 2026-12-04 (version 5); they are not answers of the owner, and the owner may veto them.

- **V5-1 (G1 of `v0-migration@v1`).** `migrate_preview` (read only), `migrate_apply` and `migrate_rollback` are registered in the context `operator` only; the command `migrate preview|apply|rollback` is listed; the process option `--migration-decisions` is the only way for the operator context to read a decisions file; the guide `migration` leaves the reserved topics (G2, `guidance@v3`).
- **V5-2 (F23, OI-346).** `mcp serve` starts with a rejected user settings file in a reduced form: the resources, `get_guide`, `get_template` and the doctor tool serve; every other tool answers with the settings error; no policy comes from the rejected layer and nothing is authorized. The supersession is declared in `baseline.supersededDeclarations` for `mcp serve` only and leaves CFG-054, the command line, the selection of files and `no_home` as failures of the start.
- **V5-3 (OI-S1).** The `--runtime-context` of a real Docker engine is the name of the Docker context that aibox derives from `docker context` (`default`); the fixtures keep `fake`.
- **V5-4 (OI-S2).** J-OI-02 lists `check_workspace` for the local registry, as the fixture does.
- **V5-5 (OI-S4).** Every `$id`, `store.shipped.schemas` path and doctor path carries `docs/specs`; the result schema of doctor is that of `doctor@v3`.

## Version 3

Version 3 changes only the owner of the behaviour of the V1-11 operations: `terminal-workspace@v2`, which is frozen with it, replaces `terminal-workspace@v1` in OI-330 to OI-332, OI-345, `interfaces.json` and the journeys, and the `tw:` parity scenarios resolve to the fixtures of `terminal-workspace@v2`. `CHANGES.md` lists the changes and the candidates that are left for a later version.

## Version 2

Version 2 carries out owner question Q14 (A): the local context gains `refresh_workspace`, the local `inspect_operation` over its own record store and the log source `session`, all owned in behaviour by `terminal-workspace@v2` (V1-11), and it folds in the readings that the V1-09 implementation recorded for v2 (policy rejection reasons, child tail, `inspect --request-id`, the JSON-RPC id echo, the outbound bound, the knowledge fallback, request-ID redaction, the read without a store, the composition root, A4 for the knowledge surface, the log-file path rule, the complete store golden and the fixture corrections). `CHANGES.md` lists every changed file and requirement.

## Approval

- Version 3 is **frozen** (2026-12-13) together with terminal-workspace@v2 and workspace-theme@v1 in one commit (V1-12), under the owner's delegated approval; version 2 stays frozen and unchanged.
- Frozen 2026-12-12 for V1-11 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `dc357e93`. Owner answers of 2026-12-12 are recorded in SPEC.toml `decisions`. Frozen together with terminal-workspace@v2 in one commit (owner answer Q14 A).

## Approval

- Frozen 2026-12-13 for V1-12 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `ae09c2f8`. Owner answers of 2026-12-13 are recorded in SPEC.toml `decisions`. Co-frozen with operator-interface@v3, terminal-workspace@v2 and workspace-theme@v1 in one commit (V1-12). Q17 realized as login shells and tmux panes, never the recovery shell.

## Approval

- Frozen 2026-12-15 for V1-16 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `a58c46a3`. Owner answers of 2026-12-15 are recorded in SPEC.toml `decisions`. Co-frozen with operator-interface@v4, doctor@v1 and guidance@v1 in one commit (V1-16). Owner answers of 2026-12-15, all A.

## Approval (version 6)

- Frozen 2026-12-22 by the integration owner under the owner's delegated approval of 2026-12-04; the owner may veto. Frozen together with `trust-boundary@v1`, `credential-transfer@v3` and `environment-lifecycle@v3`.
- Independent reviews v121-spec-r1 and r2 (trust boundary) and v121-contracts-r1 and r2 (all four versions): the last one found them ready after listed text corrections; the integration owner checked those corrections.
- Not run: no implementation exists, no attack case has run, and nothing was run on a real engine or against a real registry.

## Approval (version 5)

- Version 5 is **frozen** (2026-12-20) by the integration owner under the owner's delegated approval of 2026-12-04, not an answer of the owner; the owner may veto. The decisions are listed under Decisions (version 5); versions 1 to 4 stay frozen and unchanged.
