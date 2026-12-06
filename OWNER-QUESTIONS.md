# Owner questions for operator-interface@v1 (V1-09), one batch

The draft in `spec/operator-interface/v1` applies the owner answers (see the end of this file), so it is complete. Each question names what changes if another option is picked. Round 2 (after the sage review) corrects Q1 and adds Q14.

**Q1. Which MCP protocol versions does aibox claim?**
(A) 2025-06-18, 2025-11-25, 2026-07-28. (B) Only 2025-11-25 and 2026-07-28. (C) All five of the pinned SDK (adds 2025-03-26, 2024-11-05). **(D) 2025-06-18 and 2025-11-25 only; any other `initialize` is answered 2025-11-25; a request of the stateless 2026-07-28 protocol is refused with -32022 (recommended after review, applied; decision B1).**
Consequence: in go-sdk v1.8.0, 2026-07-28 is the stateless protocol (`server/discover`, per-request `_meta`, no `initialize`) and `initialize` never negotiates it, so A and B are infeasible as a claim and C only works for the old versions; D is what the SDK does with the list restricted to two versions, and the 2026-07-28 claim needs its own specification and host evidence in a later version. Changes `protocol.claimed`, OI-171, OI-180, t01 to t06, t31 to t33.

**Q2. Default context of `aibox mcp serve`?**
(A) `knowledge`, read-only, no project (recommended, applied; product chapter 18). (B) Keep `local`.
Consequence: A changes the bare command (OPC-120 superseded); B keeps V1-03 behavior but the default would read a project. Changes OI-002, `baseline.relation`.

**Q3. Register `get_guide` and `get_template` always?**
(A) Always, every context (recommended, applied). (B) Only if host evidence shows a client cannot read resources. (C) Never; resources only.
Consequence: B makes the registry depend on later evidence and needs two builds or a flag; C risks unusable guidance in clients without resource support. Changes OI-064, registries, J-OI-06.

**Q4. Operator registry: fixed, or filtered by the policy's `operations`?**
(A) Fixed; the policy refuses at call time (recommended, applied; stable snapshot, matches the lifecycle tool list). (B) Omit tools the policy does not list.
Consequence: B shows the model fewer tools but makes the registry depend on the policy file and changes the golden. Changes OI-043, `registry.operator`.

**Q5. Content shipped in V1-09.**
(A) Mechanism plus guides `start`, `operations`, `authority`, `lifecycle` and templates `minimal`, `curated` (recommended, applied). (B) Mechanism plus only `start` and `authority` (chapter 10 ids). (C) Also the `feature` template and `features` guide now.
Consequence: A adds two topic ids that chapter 10 does not list; C pulls V1-16 work forward and needs the Tool Feature interface docs. Changes `store.shipped`, OI-061, docs pages.

**Q6. Shell completion.**
(A) Not provided, recorded as a deviation (recommended, applied). (B) Provide `aibox completion bash|zsh|fish`.
Consequence: B adds a command, a grammar fixture and a registry-independent surface. Changes `cli.commands`, OI-211.

**Q7. `--dry-run` for destructive commands (CLI standard baseline 8).**
(A) Not offered; `status` plus the approval summary serve (recommended, applied, recorded in the ADR). (B) Add `--dry-run` to `remove` and `rebuild`.
Consequence: B needs a result shape for "would do" that the closed outcomes do not have. Changes `cli.deviations`, OI-210.

**Q8. Source `aibox` in the operator context.**
(A) Refused with `invalid_input`; operator reads only `runtime` (recommended, applied). (B) Allowed, filtered to the project's events. (C) Allowed unfiltered.
Consequence: B needs a project tag on every log event (a settings-and-logging change); C leaks other projects' request IDs and paths to one client. Changes OI-103, `readLogs`.

**Q9. Read-only snapshot for host hooks (assigned to V1-09 by environment-lifecycle@v2 D31).**
(A) Not delivered; hooks stay refused; move the follow-up to the trust-boundary phase V1-21 (recommended, applied). (B) Deliver it in V1-09: operator-controlled snapshot, reviewed mounts, a new grant member.
Consequence: B adds a host-code execution path and a policy-schema change to a phase about transports, and needs an operator-policy version. Changes OI-040, `baseline.relation`.

**Q10. Schema resources, a search tool, `llms.txt` (standard baseline).**
(A) None in V1-09 (recommended, applied). (B) Add `aibox://schemas/v1/{name}` resources. (C) Also a bounded search tool.
Consequence: the accessibility standard expects schemas as resources; B is cheap (embedded already) but widens the store and the docs; C is the fake-retrieval tool chapter 10 warns about. Changes OI-065, `resources.uris`.

**Q11. CLI style.**
(A) Style A, flat Git-style verbs as shipped (recommended, applied). (B) Verb-resource (`aibox environment up`). (C) Object-action.
Consequence: B or C rename every frozen lifecycle command and document, and need aliases for a release. Changes `cli.style`, ADR 0004.

**Q12. Resources in every context.**
(A) Every context registers the same resources (recommended, applied). (B) Only `knowledge`.
Consequence: B removes the how-to next to the tools. Changes OI-065 and the three registry goldens.

**Q13. Real clients on the host phase.**
(A) Codex and Claude (the two named in chapter 10), a human starts them (recommended, applied). (B) Add a third client. (C) Only the SDK client.
Consequence: C leaves the "tested clients" table empty and docs state "not tested". Changes OI-178, J-OI-32, J-OI-33.

**Q14 (new, from review B4). Local `inspect_operation`.**
(A) Remove it from V1-09; V1-11 delivers it with a separate local record store (recommended, applied). (B) Keep it in V1-09 with a distinct local store path now and an offline proof that the operator store is unreachable from the local context.
Consequence: the operator and the host-local record directory are the same path, so a local reader started on a host reads the operator's records with no policy (LC-088); no local operation writes a record before V1-11, so the local tool could only answer `unknown_operation`. B adds a store path and journey for a tool with nothing to read. Changes OI-035, OI-036, the local registry, p10, J-OI-09.

## Contradictions found in the product description

1. Chapter 10 "initial" guides and templates (`features`, `feature`) versus the roadmap giving them to V1-16.
2. `get_guide(topic, version)`: `version` is undefined; URIs carry `v1`.
3. `doctor`, `check_*`, `refresh` are in chapters 3 and 10 but belong to V1-16 and V1-11.
4. `environment-lifecycle@v2` hands the host-hook snapshot (and the expansion of operator policy) to V1-09; the V1-09 roadmap text omits both. Answered Q9 (A): both move to V1-21.
5. Chapter 3 maps `status` and `inspect` both to `inspect_environment`; the shipped CLI uses `inspect` for `inspect_workspace`.
6. The roadmap docs deliverable says "complete CLI/MCP operations"; complete is only possible for operations that exist.
7. The `read_logs` request enum (operation-core) has `session`, which has no meaning before V1-11.
8. The accessibility standard's baseline resources (schemas, changelog, licence) are not in chapter 10. Answered Q10 (B): schema resources are delivered.
9. Chapter 18 bounds the application input and result at 1 MiB, not the protocol message; the draft had conflated them. Resolved: both bounds, the message on the wire and a lower `read_logs` envelope bound.
10. Chapter 18 says local operation record inspection cannot address the host store, but the local and operator record directories are the same path. Resolved by Q14: no local `inspect_operation` in V1-09.
11. Chapter 10 says not to implement JSON-RPC by hand, while a real 1 MiB message bound needs a byte-bounded reader. Resolved: only a frame reader is added in front of the SDK.

## Owner answers (2026-12-06)
- Q2: (A) `knowledge`. Q9: (A) defer to V1-21 (the host-hook snapshot and the operator-policy expansion). **Q10: (B) add `aibox://schemas/v1/{name}` schema resources** (no search tool, no `llms.txt`).
- Q1, Q3-Q8, Q11-Q13: the recommended option (A), except that **Q1 is corrected to (D)** by integration-owner decision B1 (option (A) is infeasible with go-sdk v1.8.0).
- **Q14: (A)** the local `inspect_operation` moves to V1-11 with a separate local store (integration-owner decision B4).
