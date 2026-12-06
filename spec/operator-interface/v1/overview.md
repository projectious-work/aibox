# Operator interface: overview (version 1, draft)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-09, "Expand guarded MCP and thin CLI". Every owner decision of `OWNER-QUESTIONS.md` is written into the contract with the recommended option applied and marked **(recommended, applied)** below.

## Goal

Finish the pairing of the Go CLI and the MCP server: one catalog of operations, each reachable through both transports and implemented once as a use case; read-only guide and template resources that are on by default; operator authority that is off by default and is granted only by the host-owned policy of `environment-lifecycle@v2`; cancellation, time limits and partial results that behave the same on both transports; and a stated, tested claim of which MCP protocol versions and clients work.

## What exists and what is new

| Area | Before V1-09 | This version |
|---|---|---|
| MCP contexts | `local` (one tool) and `operator` (seven tools) | `knowledge` (default), `local`, `operator`, each with a golden registry |
| Operations | `inspect_workspace`, seven lifecycle operations | adds `read_logs` (CLI `logs`) and local `inspect_operation` |
| Resources | none | product, guide index and topics, template index and templates, and the compatibility tools `get_guide`, `get_template` |
| Cancellation | CLI signals; MCP SDK context only | MCP `notifications/cancelled`, shutdown on end of input and on signals, progress notifications |
| Protocol | SDK default | three claimed versions, tested offline with an SDK client and raw transcripts, and on a host with Codex and Claude |
| CLI | commands grew per phase | one recorded style (ADR 0004), a grammar fixture, a thin-adapter rule checked by import graph |
| Docs | lifecycle pages | six interface pages, generated resource indexes, response examples taken from fixtures |

## Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | One approval model: the policy and grants of environment-lifecycle@v2; no new member, path or code for approval. | One validator, one threat model (the lifecycle baseline names this as V1-09's starting point). |
| D2 | `mcp serve` defaults to `knowledge` **(recommended, applied)**. | Product chapter 18: default is the read-only knowledge mode. The explicit `--context local` of the V1-03 demo is unchanged. |
| D3 | The registry is fixed at start and lists all tools of its context whatever the policy holds **(recommended, applied)**. | Stable capability snapshot; a typed refusal teaches the operator what is missing. |
| D4 | `get_guide` and `get_template` are always registered **(recommended, applied)**. | Deterministic registry; resource support is not uniform across clients; no dependency on future host evidence. |
| D5 | Guides and templates are resources of one embedded store, version line `v1` in the URI, product version in `_meta` and the index. | URIs stay stable across releases; a store layout change is `v2`. |
| D6 | V1-09 ships the mechanism and the content that exists: guides `start`, `operations`, `authority`, `lifecycle` and templates `minimal`, `curated` **(recommended, applied)**. | The roadmap gives guidance generation, `feature` template and Adapt a Feature to V1-16. |
| D7 | `read_logs` reads two sources: `aibox` (local) and `runtime` (operator). `session` waits for V1-11; `aibox` in the operator context is refused **(recommended, applied)**. | An operator-side aibox log mixes events of every project and client. |
| D8 | Logs are data: `untrusted` is always true, text is redacted, stripped of control characters and bounded. | Prompt injection through logs. |
| D9 | MCP protocol claims: 2025-06-18, 2025-11-25, 2026-07-28 **(recommended, applied)**. | Structured tool output exists from 2025-06-18; the two older versions of the pinned SDK are not claimed. |
| D10 | MCP cancellation cancels the use case; the reply is best effort; recovery is by `inspect_operation`. | A client that gives up cannot be relied on to read the reply; the record is the evidence. |
| D11 | Host hooks stay refused; the read-only snapshot of host-executed code that environment-lifecycle@v2 assigned to V1-09 is not delivered **(recommended, applied)**. | A snapshot is a new host-code path and belongs with the trust-boundary phase; see below. |
| D12 | CLI style A (Git-style subcommands) is recorded; `--dry-run`, completion and short options are recorded deviations **(recommended, applied)**. | The commands exist and follow chapter 10; renaming would break the frozen lifecycle documents. |
| D13 | Resources and the compatibility tools are registered in every context. | The same how-to is next to the tools it explains. |

## Scope

In: the catalog and registries; parity rules and cases; the authorization matrix; the knowledge store and its generator; `read_logs`; cancellation, shutdown, time limits, progress; protocol claims and tests; the CLI grammar and ADR; redaction and events for the new surfaces; documentation.

Out (with owner phase): `doctor` and `check_*`, guidance generated from public documentation, `feature` template and Adapt a Feature (V1-16); `refresh` (V1-11, V1-12, V1-13); `migrate` (V1-20); in-container denial (V1-21); platform and client matrix beyond the evidence (V1-22); schema resources, a search tool, shell completion, remote transport (not scheduled).

## Places where the product description and the roadmap disagree

- Chapter 10 lists as "initial" the guide topics `features`, `tools`, `themes` and others and the template `feature`; the roadmap gives the `features` guide, the Adapt a Feature recipe and the `feature` template to V1-16. This version follows the roadmap and keeps those ids reserved.
- Chapter 10 names `get_guide(topic, version)` without saying what `version` is; the URIs carry `v1`. This version defines `version` as the store line.
- Chapters 3 and 10 list `doctor`, `check_*` and `refresh` among the operations; their phases are V1-16 and V1-11. They are absent here and named in `notIncluded`.
- `environment-lifecycle@v2` gives the host-hook snapshot to V1-09; the roadmap text of V1-09 does not mention it.
- The V1-09 docs deliverable says "complete CLI/MCP operations"; complete is read as complete for the operations that exist at V1-09.
- Chapter 3 maps both `status` and `inspect` to `inspect_environment`; the shipped CLI uses `status` for it and `inspect` for `inspect_workspace`.
- The ai-agent-accessibility standard expects the baseline resources to include configuration schemas, a changelog and licence; chapter 10 lists none of them. Not delivered (owner question Q10).

## Risks for the implementation track

- The SDK validates tool arguments itself: `error.data.code` of OI-014 and OI-057 needs a receiving middleware that adds it.
- The SDK stdio transport may not bound message size: OI-174 may need a custom reader.
- MCP `notifications/cancelled` may or may not produce a reply in the SDK; the specification does not depend on it.
- `read_logs` uses a runtime command that the lifecycle gap proof does not list (`logs`); it is a read and is added to the fakes, not to the native effects of environment-lifecycle@v2.

## Sources

`docs/product/v1/03-interfaces.md`, `10-interfaces-and-guidance.md`, `16-configuration-and-logging.md`, `18-operational-contracts.md`; `operation-core@v1`, `settings-and-logging@v1`, `environment-lifecycle@v2`, `credential-transfer@v2`, `harness-state@v2`; the company standards for agent-native product interfaces, CLI design and accessibility; `roadmap.yaml` V1-09, V1-11, V1-16, V1-20, V1-21.
