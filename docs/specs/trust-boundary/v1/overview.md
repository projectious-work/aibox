# Trust boundary: overview (version 1, draft)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-21, "Harden the two-actor trust boundary". One independent review round found it not ready; this text answers it. It is not approved.

## Goal

Say exactly what aibox protects against a workspace agent, make the code keep that, and prove it by attack.

## Where the current code does not yet meet the requirements

Read from the code; the review reproduced most of these in tests with a fake engine. None was run on a real engine.

| Area | Requirement |
|---|---|
| The pinned CLI chooses the workspace mount through Git | TR-021 |
| Build options, cache sources and build contexts are not limited | TR-022, TR-015 |
| Local Features and image metadata are neither bound nor classified | TR-011 to TR-014 |
| Native bind sources are judged by their text | TR-015, TR-016, TR-024 |
| Operator policy and records are approvable mount sources | TR-017 |
| Namespaces of other containers and restart policies in `runArgs` | TR-023 |
| Files can change while the CLI reads them | TR-010, TR-018, TR-025 to TR-027 |
| A changed definition can run without a question | TR-019 |
| `stderrTail` redaction, multi-line secrets, format characters | TR-051 to TR-053 |
| The harness merge uses paths by name | TR-060 |
| `SECURITY.md` describes v0 only; the reporting route it names was disabled on 2026-12-22; no v1 security page | TR-070 to TR-072 |

TR-021 and TR-022 close ways to the host that need no approval today. They and the Feature gap should be fixed before any v1 release that offers `up`, whether or not this version is frozen by then.

## Decisions of the integration owner after review round 1

Delegated decisions, not answers of the owner; the owner may veto them.

| # | Decision |
|---|---|
| D1 | The context `local` is never a security boundary on a host; the boundary is where the process runs (TR-002). |
| D2 | The operator policy gets no new member. Evidence retention stays out, so chapter 13 has to change. |
| D3 | A changed input digest is confirmed; the first run is not (TR-019). |
| D4 | Running members are paused while the CLI reads the root; where that is not possible the operation is refused. Chapters 03, 09 and 18 keep their rules on `build` and `rebuild`. |
| D5 | Capabilities that Features or images ask for are refused like those of `devcontainer.json`. |
| D6 | New classifier rules go into a new version of `credential-transfer`. |

**What the pause gives:** while the CLI reads the root, no process in a paused member runs, so it cannot change what is read. **What it does not give:** nothing about containers started after the check, host processes, other machines on a shared file system, or `attach`. **Cost:** the workspace is frozen for the whole build or start, which can take as long as the operation time limit.

**Limit of D3:** records are kept 30 days, so after a removal and that time a run counts as first.

## Open question for the owner

**Q3. Host hooks: build the protected snapshot in v1?** The roadmap gives this phase the snapshot; option B narrows that text, so only the owner can decide it. The text currently applies B.

A. Build it: hooks accepted only in one directory, copied to a read-only operator-owned snapshot, approved by digest, and run by giving `up` a configuration copy (`--override-config`; fact F-4 says `up` supports it, `build` does not and runs no hook). It cannot meet the chapter 18 rule that a hook loading code from a writable workspace is refused: aibox cannot see what a program loads. It would add a policy member, a flag, a state directory and journeys.

B. Keep refusing host hooks in all of v1 (TR-030). No new host execution path.

*Recommendation: B.* No need for host hooks is recorded, it is the largest new way to run repository code on the host, and chapter 18 cannot be met under A.

Roadmap wording that B would need for the V1-21 `summary` (not applied; `roadmap.yaml` is unchanged):

> Prove in-container denial of host authority, untrusted project-input review, exact deletion scope, secret redaction, race safety and security-reporting paths. Host-executed hooks stay refused: the operator-controlled read-only snapshot (environment-lifecycle@v2 D31 follow-up) is not delivered in v1. The operator policy is not extended in this phase.

The last sentence records D2, which narrows the same summary.

## Action of the owner

Enable GitHub private vulnerability reporting for the repository (asked on 2026-12-22). `SECURITY.md` already names it, so it affects v0 now and need not wait for this phase. TR-071 checks it.

## Frozen contracts and product chapters that change

Nothing frozen is drafted here. The behaviour to copy into each new version is in `interfaces.json` and the requirements named.

### `environment-lifecycle@v3` (needed; cannot be avoided, LC-011 and LC-031 forbid the new calls)

| Statement | Exact change | From |
|---|---|---|
| LC-011, `delegation.devcontainer.argv` | `up` and `exec` carry `--mount-workspace-git-root false` at the position of `delegation.argv`. | TR-021 |
| LC-031, `delegation.runtime.argv` | Allow `pause <ID>`, `unpause <ID>` (full IDs) and listing running containers; remove `pause` from the forbidden list. | TR-018, TR-026 |
| `inspectMembers` | Add `delegation.inspectMembersAdded`. | TR-012 to TR-018 |
| LC-070, `inputSet` | Add local Feature directories including relative `dependsOn`; classification and digest from one read; per-file digests. | TR-010, TR-011, TR-019 |
| LC-072 | Apply to native and metadata bind sources, the Dockerfile and every build context: no link below the root, absent is refused. | TR-015, TR-016 |
| LC-076, `inputSet.approvalKinds`, `compose.classification` (LC-335) | `not_inspected` no longer stands alone for Features; local and image metadata rules; `protectedPaths`; `cache_from` as image reference; context links; the bind below a root that another service can write is sensitive. | TR-012, TR-013, TR-017, TR-022, TR-024 |
| LC-082, `approval.order`, `approval.summary` | Confirmation when the digest changed; `changedFiles`; visible escapes; re-check after pause. | TR-019, TR-027, TR-052 |
| LC-104 | Save `pausedContainers` before `pause`. | TR-025 |
| LC-120, LC-164 | Reconciliation may, and must, unpause a container a stale record lists; this is the one change it makes to a resource. | TR-025 |
| LC-132 | A `build` and the metadata check before an `up` that creates; the container check after it. | TR-013, TR-014 |
| LC-142, LC-143 | Pause for the preflight, metadata check before removal, unpause before stop; a later refusal is `partial` `postcondition_failed`. | TR-013, TR-018 |
| LC-203 | Order of redaction for `stderrTail`. | TR-053 |
| `schemas/operation-record.schema.json` | Optional `inputFiles`, `delegatedCall`, `pausedContainers`. An older binary does not know them. | TR-019, TR-025 |
| Fake scenarios, journeys | Argument vectors with TR-021; the added calls in J-LC-03, J-LC-05, J-LC-21, J-LC-28 and the Compose journeys; scenarios for the engine states of `fixtures/attacks.json`. | |

No change: LC-074, LC-075, D31, `errors`, the operator policy schema, the operation-result schema (failures reuse its codes; `pause` is not a result effect).

### `credential-transfer@v3` (decision D6; could be avoided)

In `inspection.credentialDelivery`, with no new kind and no schema change:

1. `otherMembers.buildOptions`: every element or flag outside `buildOptions.allowed` gives one entry of kind `privileged`, sensitive, target the flag as written.
2. `otherMembers`: `build.cacheFrom` (string or array) that is not an image reference gives one `privileged` entry, target `cacheFrom`.
3. `runArgs`: a namespace flag with a value starting `container:` gives `host_namespace`.
4. `runArgs`: `--restart` leaves the ignored set; a value other than `no` gives `unrecognized`, target `--restart`.
5. `fixtures/classification`: cases for 1 to 4 with their twins.

Using `privileged` means these are refused without approval (LC-074). Avoidable by writing the four rules as a gate in `environment-lifecycle@v3`; then `inspect --effective-config` would not show them.

### `operator-interface@v6` (small; needed only for format characters)

1. `readLogs.entry.controlCharacters` and `order`: also C1 replaced by a space and category Cf removed before the second redaction; adjust the goldens that hold such characters (TR-052).
2. OI-035 wording: "not a security boundary on a host" in place of "until V1-21". Not a contradiction, so alone it would not need a version.

Avoidable if `read_logs` is left out of TR-052; a secret split by a format character in a container log line would then pass.

### `settings-and-logging` next version (not needed; recommended: none)

TR-051 only redacts more than RED-001 asks, and TR-053 and the log event text rule are stated by this version and LC-203. Should a version be wanted: in `redaction.knownSecrets` add each line of at least 8 bytes of a value with line breaks; under `redaction` add the order of TR-053 and the rule `textRules` for child text.

### Unchanged

`harness-state@v2` (TR-060 adds to HS-048), `doctor@v3`, `architecture@v1`. Whether the text change of the `authority` guide needs a new `guidance` version was not established.

### Product chapters (owner approval)

| Chapter | Change | Why |
|---|---|---|
| 13 | The policy holds neither a hook approval mode nor evidence retention; no hook can be granted in v1 (B). | D2, Q3 |
| 18 | Host hooks: add that v1 grants none; the rule for a granted hook stays for a later version. | Q3 |
| 09 | The hook inventory before `build` or `up` ends in refusal in v1. | Q3 |
| 03 | none | |

Under A, chapter 18 would have to drop or weaken its refusal of hooks that load workspace code.

## Scope

Not here: platforms beyond `linux/amd64` with Docker (V1-22); supply-chain signing and scanning (release phases); a separate operating system account for the operator; network isolation of containers.

## Still to do before freeze

- The fake engine scenarios behind the `engine` values of `fixtures/attacks.json` are not written.
- F-6 (Compose `up` with a paused sidecar) and the Compose side of F-1 are not verified.
- A second review round.

## Sources

Chapters 03, 09, 13, 17 and 18 of the v1 product description; `architecture@v1`; `environment-lifecycle@v2`; `operator-interface@v5`; `credential-transfer@v2`; `harness-state@v2`; `roadmap.yaml` V1-21; `SECURITY.md`; the pinned CLI archive.
