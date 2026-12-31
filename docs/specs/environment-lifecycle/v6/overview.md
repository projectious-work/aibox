# Environment lifecycle: overview (version 6)

This file is not normative. The contract is `requirements.md`,
`interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a
**frozen** version (2026-12-31) for roadmap phase V1-22 (host qualification).

## Version 6

Version 5 with one corrected rule: LC-351 accepts the name that the pinned CLI
0.89.0 really gives its `containerFeatures` override file (see `CHANGES.md`).
The text below describes versions 4 and 5.

## Version 4

A complete copy of v3 with the corrections that the independent review of the
V1-21 implementation (round 1) found necessary (see `CHANGES.md`). Version 3
stated a wrong rule for relative Compose paths, so that an implementation true
to it was unsafe, and it left open points where aibox reads a file differently
from the tool that executes it, or decides before the lock.

Checked against the real tool:

- The pinned CLI 0.89.0 ran `read-configuration` with a `docker` that creates
  nothing (`fixtures/cli-answers`), and `up` for Compose definitions, which
  showed the generated override file (`fixtures/cli-generated`).
- By its source, `up` and `read-configuration` read the configuration with one
  function: the same file, folder and environment, converted and substituted
  once. They differ where `configuration` does not show what the workspace mount
  was computed from (LC-382, LC-388), where an override file is passed (which is
  why the comparison passes none), and in `${devcontainerId}`, which only `up`
  substitutes.
- `up` passes a mount object without its `readOnly` member, so the mount is
  writable. LC-389 therefore refuses the member, also in the object form that
  `credential-transfer@v3` lists for a credential file; the string form with
  `readonly` works for a definition without `dockerComposeFile`.
- The mapping of `git` and `golang` to their registry names, with the short name
  kept as `userFeatureId`, was observed against the public registry.
- The short-volume rule of LC-380 was checked with a program built on compose-go
  2.17.0.

Not verified:

- The path rules of LC-379 follow the source of compose-go 2.17.0; no engine or
  Compose binary ran, and no host other than Linux.
- The list `writtenValues.writtenWhere` is read from the source of the bundled
  CLI; only some of its places were run.

Limits that remain:

- LC-390 determines the user of the base image before `up`. A tag that moves in
  the registry between this check and the call matters only where the image is
  removed from the engine in between. That a real engine accepts a line break in
  the user of an image was not checked.
- The values of the metadata of an existing container are not checked again at
  its start; they were at its creation by aibox.
- `build_environment` runs no `read-configuration`; there LC-382 does not apply
  and LC-381 and LC-388 are the only guards against a parser difference. It runs
  no host hook.
- Between the comparison and `up`, a host process of the same user can change a
  file after LC-375.
- Values that reach only the image build (the build sandbox of the engine) are
  not limited beyond LC-389 and LC-334.

## Version 3

A complete copy of v2 with the changes for the two-actor trust boundary that
`trust-boundary@v1` lists under `environment-lifecycle@v3` (see `CHANGES.md`):

- a metadata check with `read-configuration` before `up` creates a container and
  before a rebuild, and a check of every container after `up`;
- checks of the mounts of a stopped container before it is started, of links
  below the root, of local Feature directories and of protected paths;
- writers are paused while aibox builds, and `up` is refused while one runs;
- `initializeCommand` is no longer refused: `up` and `rebuild` run it after an
  approval (this replaces decision D31 below);
- a changed input is confirmed again; build options, `runArgs` and variables are
  limited.

The classifier is `credential-transfer@v3`, frozen together with this version. `SPEC.toml`
records no decision; the texts below that name decisions and
questions of the owner are those of v1 and v2.

### Approval of version 3

- Frozen 2026-12-22 by the integration owner under the owner's delegated approval of 2026-12-04; the owner may veto. Frozen together with `trust-boundary@v1`, `credential-transfer@v3` and `operator-interface@v6`.
- Independent reviews v121-spec-r1 and r2 (trust boundary) and v121-contracts-r1 and r2 (all four versions): the last one found them ready after listed text corrections; the integration owner checked those corrections.
- Not run: no implementation exists, no attack case has run, and nothing was run on a real engine or against a real registry.

## Version 2

This version supersedes `environment-lifecycle@v1` (frozen; see `CHANGES.md`).
On 2026-12-06 the owner decided "environment-lifecycle@v2 now" to correct the
contract defects that the V1-08 implementation, its integration runs 1 to 5
and the independent verification found (EL-1 to EL-11), among them the
`inputDigest` binding to the policy without its `grants` (decision D1), the
fixtures and goldens that contradicted the requirements, the Compose
classification through merged top-level definitions, and the position of the
replay in `approval.order`. It is a complete copy of v1 with the corrections
applied. Requirement and journey IDs are stable and none is added, retired or
reused; the wire constants (`aibox.operation-result/v1`,
`aibox.operation-record/v1`, `aibox.lifecycle-host-evidence/v1`, the manifest
version `aibox.input-manifest/v1`) are unchanged.

## Goal

Let an operator build, start, stop, remove and rebuild the Dev Container
environment of one project through the `aibox` CLI and the operator MCP
context, with exact identity, no action on anything aibox did not find by the
workspace's own labels and IDs, documented retention, idempotent retries, an
honest partial-failure model with recovery evidence, and the same result
through CLI and MCP.

## Scope

- Compose definitions (`dockerComposeFile`) with exact per-member identity,
  stop and remove of the members only (owner decision OD-5).
- Opt-in purge of the one proven home volume (`remove --purge-home`, owner
  decision OD-3).
- Seven operations: `build_environment`, `start_environment`,
  `stop_environment`, `remove_environment`, `rebuild_environment`,
  `inspect_environment`, `inspect_operation`; CLI `build`, `up`, `stop`,
  `remove`, `rebuild`, `status`, `operation status`, `attach`.
- Delegation of build, up and exec to the pinned Dev Container CLI 0.89.0.
- Native `stop` and `rm` by full container ID where the CLI has no command,
  with the gap proven from the CLI's command set (J-LC-01).
- Identity, input digest, approval, lock, operation record, replay, recovery,
  cancellation, time limits, output and log channels, exit codes.
- Host-run safety rules for the verification harness.

## Non-goals

No `prune`, no image or network removal, no volume removal other than the one
proven home volume of `--purge-home`, no `compose down` or any project-wide
operation, no remote daemon, no Podman, no macOS, no tmux session and no harness launch in managed sessions (only the emergency `attach --harness NAME`, which runs the harness executable in the primary container), no `check_environment`
or `read_logs`, no credential transfer changes, no in-container denial tests.
Retained data is reported, and deleted only by `--purge-home`.

## Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | Build, up and exec are delegated to the pinned CLI with fixed argv templates; aibox adds no `--id-label`, never passes `--remove-existing-container`. | `--id-label` changes `devcontainerId` and therefore the home volume name; the CLI's own recreate semantics are not exact. |
| D2 | Native effects are only `stop --time 10 <id>` and `rm <id>`. | The ten commands of CLI 0.89.0 have no stop or down (proven in J-LC-01). |
| D3 | Identity is the tuple (runtime kind, endpoint fingerprint, context name, 64-hex container ID); labels `devcontainer.local_folder` and `devcontainer.config_file` corroborate, the ID selects. | Names and prefixes are ambiguous and swappable. |
| D4 | Discovery runs twice (pre-lock, under the lock) and any difference is `identity_changed`. | Closes the swap window between approval and effect. |
| D5 | The input digest covers the declared input set (config, Dockerfile, build context files, referenced local files) with bounds; it does not cover images pulled, features resolved remotely or the engine. | Bounded, deterministic; limits documented. |
| D6 | The CLI binds to its own computed digest; MCP needs `expectedInputDigest` obtained from `inspect_environment`. | Removes the chicken-and-egg without weakening MCP. |
| D7 | Remove is idempotent (`no_change`) only with a proving record; without proof it is `identity_changed`. | A missing container could be another one removed. |
| D8 | Retention: remove deletes the container (every member for Compose); volumes, bind sources, networks (non-default) and images are listed in `retainedData`. Only `--purge-home` deletes one volume (D23). | Home volume holds user state and credentials; deletion is explicit. |
| D9 | `start_environment` on a changed input returns `rebuild_required` (exit 6) and creates nothing. | The frozen outcome; the operator decides on a disruptive rebuild. |
| D10 | Rebuild is preflight build, stop, remove, up; a failed preflight touches nothing. | Keeps the old container until a replacement is buildable. |
| D11 | Write-ahead record: unknown effects are recorded before an effect and moved to completed on confirmation. | A crash leaves honest evidence. |
| D12 | Stale records are reconciled under the lock by the next mutating request, never by PID; `inspect_operation` reports `stale` by lock freedom only. | PIDs are reused; reading must not mutate. |
| D13 | Replay by `requestId` with a `requestFingerprint`; a changed request with the same ID is `request_id_reused`. | Safe retry. |
| D14 | One lock per environment (OPC-060 key) with `execution.lockWaitSeconds`; timeout gives `busy`, retryable. | Serialization without blocking other projects. |
| D15 | Cancellation: SIGTERM to the process group, 5 s, SIGKILL; outcome `cancelled` (no effect) or `partial` (effect exists), exit 130. Time limit: `timed_out`/`partial`, exit 124. | Matches operation-core. |
| D16 | N-b (issue 530): the operation record is separate from logging. With `logging.level` `off` the record is still written. With `logging.required` true and no opened sink, a mutating operation is refused `operation_record_unavailable` before any effect; read-only operations still run. A flag cannot lower `logging.required`. | A required sink that is not open is a failure, not silence. |
| D17 | Approval: CLI `--yes` plus resource ID and digest for destructive operations, typed confirmation (first 12 ID characters) at a terminal; MCP only by operator-policy grants bound to requester, project, config, operation, context, digest and resource; policy loaded once at server start. | The frozen policy model; agents cannot approve themselves. |
| D18 | Sensitive definitions (runtime socket, privileged, host namespaces, broad binds) are refused, and sensitive entries need approval, using the credential-transfer@v2 classifier; every host-executed hook is refused (D31). (Version 3 replaces the part on hooks: an approval, LC-075.) | Reuse, no second classifier. |
| D19 | Children get a closed environment (`PATH`, `HOME`, `LANG`, `DOCKER_HOST` if `unix://`, `TERM` for attach); credentials and `DOCKER_CONFIG`/`DOCKER_CONTEXT` never pass. | Credential boundary. |
| D20 | "Disposable" for the demo means: a copy of `examples/minimal` in a run directory, resources labelled by path and recorded IDs, removed by ID after proof, on a host a human confirmed as disposable. | Safe repeatability. |
| D21 | Host harness safety: run ID of 8 hex digits, `--confirm-disposable` required, refusals (remote `DOCKER_HOST`, non-amd64, root, run directory in HOME), cleanup of only resources it created by full ID after proof, a recorder shim, evidence with booleans, digests and counts only. | A harness must not harm a shared host. |
| D23 (OD-3) | `remove --purge-home --home-volume NAME` removes, after the container, exactly the volume NAME with `volume rm NAME`, only if proven: name pattern, mounted by the primary under `/home/` or `/root`, a record of this environment lists it as retained (creator proof), driver `local`, no options, no foreign labels, referenced by no container that is not removed. The proof runs before any effect, so a refusal leaves the container in place. | A deletion of user data must be exact, never a shared or unknown volume. |
| D24 (OD-3) | Purge confirmation names the volume: CLI `--yes` needs `--home-volume` as well as ID and digest, a typed confirmation shows and requires the volume name; over MCP a grant with `allowPurgeHome` and `homeVolume`, distinct from a remove grant in both directions. | Separate, narrower authority than remove. |
| D25 (OD-3) | The frozen closed request and grant shapes are extended by lifecycle-local schemas (`operation-request`, `operator-policy`) for `remove_environment` only; the gap proof lists `volume` as unknown in the CLI. | operation-core@v1 has no purge member; see question 9. |
| D26 (OD-5) | Compose is supported: build, up and exec delegated unchanged; aibox never runs `compose`; identity is project name, service and container ID read from labels; the primary is the workspace, sidecars are members; stop and remove act on member IDs only, primary first then sidecars by service name, halting at the first failure. | The product baseline requires Compose (05 F10, 09, 08); exactness is kept by acting on IDs. |
| D27 (OD-5) | Compose membership is exclusive only if no other workspace's primary carries the project; shared membership refuses mutation with `ambiguous_environment`; orphans of the project are listed `owned` false and never touched; networks and Compose volumes are retained and reported. | No project-wide action; no shared member is touched. |
| D28 (OD-5) | Compose inspection is a closed allowlist of keys (`compose.inspectedKeys`, `compose.ordinaryKeys`), mapped onto the credential-transfer@v2 kinds; `include`, `extends` outside the root, unknown keys, interpolation in inspected values, unparseable YAML and URL contexts are refused `unsupported_definition`, never trusted. File order is `dockerComposeFile` order; `compose.local.yaml` is user-owned, read only if listed, never written; the input digest covers every file in order, `.env`, `env_file` files and build inputs. | Uninspectable is not ordinary. |
| D29 (review r1 B2) | The Compose project name is derived exactly as the pinned CLI derives it (`yp`, `cg`), before the first `up`; any container of that project not proven to be this environment's refuses the operation `ambiguous_environment`; members must also match the `working_dir` and `config_files` labels. | The CLI finds an existing container by project and service labels alone and can recreate another checkout's containers. |
| D30 (review r1 B3, B4) | The purge proof adds that the definition declares `aibox-home-${devcontainerId}` and no other record lists the volume; `--purge-home` is refused for Compose with `purge_not_supported`. Owned follow-up: exact scoped purge of Compose volumes, V1-20 (F08). | A hard-coded or shared volume name must not be deletable; a Compose volume name cannot be bound to the id labels. |
| D31 (review r1 B5) | Every host-executed hook (`initializeCommand`) is refused `unsupported_definition`, with no approval path; `--allow-host-hooks` does not exist and `allowHostHooks` has no effect. Owned follow-up: the chapter 18 operator-controlled read-only snapshot of host-executed code, V1-09. (Version 3 replaces this: LC-075.) | A hook script in the workspace can be edited by the container agent after approval. |
| D32 (review r1 B6) | aibox always passes `--docker-compose-path <executables.compose resolved by policy>` for a Compose definition and refuses `dependency_missing` without it. | The pinned CLI otherwise falls back to `docker-compose` on `PATH`. |
| D33 (review r1 B7, B8) | Reconciliation observes and promotes effects by stated rules (LC-353, LC-354), a retried Compose operation takes its member list from the record (LC-355), and one persistence order is stated: authorize, lock, record `validated`, `authorized`, revalidate, execute. | Recovery and record text must be testable. |
| D34 (integration owner) | `ARG:Commands.Emergency.harness` and `CMD:Commands.Emergency` belong to V1-08: `attach --harness NAME` prints a briefing and runs the harness executable in the primary container, without tmux, Yazi or status tooling. | The v0 emergency entry is a V1-08 recovery path. |
| D22 | Result `data` payloads are extended by a lifecycle result schema; the record schema is the frozen one with narrowed operations. | Testable, no contradiction of operation-core. |

## Owner decisions of 2026-12-05

Recorded by the owner on 2026-12-05 and applied in this version.

1. N-b: option A (refuse with `operation_record_unavailable`; the record is independent of logging).
2. Approval: option A (ID-bound `--yes` plus ID plus digest, or typed confirmation at a terminal; MCP approval by operator-policy grants).
3. Home volume: option B, `--purge-home` (OD-3; D23 to D25, LC-310 to LC-319, J-LC-27 and J-LC-41). Replaces the original question 4.
4. Accepted as recommended: remove without a record gives `identity_changed`; the input digest covers declared files within bounds; host evidence holds booleans, digests and counts only; host journeys run only on disposable linux/amd64 Docker.
5. Compose: supported in V1-08 (OD-5; D26 to D28, LC-330 to LC-349, J-LC-28, J-LC-29 and J-LC-42). Replaces the original question 6.

## Coexistence with harness-state@v1

`harness-state@v1` (V1-10) extends the result of `inspect_workspace`
(credential-transfer@v2 result plus an optional `data.harnessState`). This
version does not define, copy or redefine that result: its result schema covers
only the seven lifecycle operations and `invalid_request`, and `inspect_workspace`
stays with `credential-transfer@v2` and, after V1-10, `harness-state@v1`. The
two chains are disjoint by operation, so both can be served by one MCP registry
because result schemas select by `operation`. The per-operation result schema in force
for the seven lifecycle operations is the lifecycle one; the copy that harness-state@v1
inherits from credential-transfer@v2 for them is superseded here, and its decision list
should say so. The classifier of
`credential-transfer@v2` is shared by reference and not extended here.

## Owner questions (original, answered above)

Each item: question, options, recommendation, what changes per option.

1. **N-b: a mutating operation when `logging.required` is true and no sink is open, or level is `off`.**
   Options: (A) refuse mutating operations with `operation_record_unavailable`, keep the record independent of logging; (B) allow and warn; (C) make `off` imply no record.
   Recommendation **A (applied)**: B and C hide failures; A needs no change to settings-and-logging@v1.
   Per option: B changes LC-200..LC-203 and the sink matrix to `succeeded` with a warning; C removes the record on `off` and breaks replay and recovery (LC-100..LC-122).
2. **Approval of destructive CLI operations.**
   Options: (A) `--yes` with resource ID and digest, typed confirmation on a terminal; (B) `--yes` only; (C) policy grants for the CLI too.
   Recommendation **A (applied)**: friction proportional to damage, no policy needed for the local operator.
   Per option: B drops the resource ID and digest from LC-082..LC-084; C changes LC-080 to require a grant on every CLI call.
3. **Remove idempotence without a record.**
   Options: (A) `identity_changed` without proof; (B) `no_change` if nothing carries the labels; (C) `no_change` only with the old container ID and a matching label history.
   Recommendation **A (applied)**: a missing ID may be someone else's removal.
   Per option: B changes LC-142 and J-LC-07 step 3; C requires a stored label history.
4. **Retention of the home volume on remove (answered: option B).**
   Options: (A) always retain, report; (B) retain unless `--purge-home`; (C) remove with confirmation.
   Recommendation A was not taken: the owner chose B on 2026-12-05 (see above).
   Per option: B adds a flag, a requirement and a journey; C adds volume removal to the native effects and to the gap proof.
5. **Input digest scope.**
   Options: (A) declared files with bounds (applied); (B) config file only; (C) also resolved remote features.
   Recommendation **A**: B misses a Dockerfile change, C needs network.
   Per option: B shrinks `inputSet` and J-LC-04; C adds network access to approval.
6. **Compose-based definitions (answered: supported, OD-5).**
   Options: (A) refuse `unsupported_definition`; (B) delegate with the CLI and no identity proof; (C) support with per-service identity. Not taken: the owner chose support on 2026-12-05 (see above).
   Recommendation **A**: exact identity of multiple containers is unproven.
   Per option: B weakens LC-040; C needs a new identity model and a version 2.
7. **Host evidence retention and scope.**
   Options: (A) booleans, digests, counts only (applied); (B) also resource names; (C) also logs.
   Recommendation **A**: names and logs can carry secrets.
   Per option: B and C change `host-evidence.schema.json` and the scan journey J-LC-39.
8. **Where host journeys run.**
   Options: (A) a disposable `linux/amd64` Docker host only (applied); (B) also a shared CI host; (C) also macOS.
   Recommendation **A**: matches V1-05 and V1-22 sequencing.
   Per option: B requires stronger refusals; C is V1-22.

### New questions raised by the 2026-12-05 decisions

Written with the recommendation applied and marked.

9. **How are the closed request and grant shapes of operation-core@v1 extended for purge?**
   Options: (A) lifecycle-local schemas that add `purgeHome`, `homeVolume`, `allowPurgeHome` for `remove_environment` only (recommended, applied); (B) wait for a new version of operation-core before V1-08 can purge; (C) a separate operation `purge_home_environment`.
   Recommendation A: smallest change, nothing else differs; B blocks the phase; C needs a new operation in a frozen enum.
   Per option: B removes LC-318 and the purge from this version; C changes the operation list, MCP tools and every purge requirement.
10. **Creator proof for a purge.**
   Options: (A) a record of this environment lists the volume as retained (recommended, applied); (B) labels only, which a CLI-created home volume does not carry; (C) no purge by aibox, native only.
   Recommendation A: it is the same recorded proof as for containers. Consequence: an environment that aibox never started cannot be purged by aibox.
   Per option: B weakens LC-312 (c) and is not exact; C removes `--purge-home`.
11. **Compose `devices`, `cap_add`, `security_opt`.**
   Options: (A) refused always like `privileged` (recommended, applied); (B) approvable like other sensitive entries.
   Recommendation A until a case needs them. Per option: B moves these keys from the refused kinds to `needsApproval` in `compose.classification`.
12. **Compose keys outside the allowlist.**
   Options: (A) refuse (recommended, applied); (B) warn and treat as ordinary.
   Recommendation A: an unknown key may carry paths or credentials. Per option: B weakens LC-334 and J-LC-29 and needs a periodic review of new Compose keys.
13. **Order of stop and remove across members.**
   Options: (A) primary first, then sidecars by service name (recommended, applied); (B) reverse dependency order.
   Recommendation A: deterministic without reading `depends_on`. Per option: B needs `depends_on` parsing in LC-341 and LC-342.
14. **Compose project shared by two workspaces.**
   Options: (A) refuse mutation (recommended, applied); (B) act only on this workspace's primary.
   Recommendation A: a sidecar belongs to the project. Per option: B changes LC-338 and the membership rule.

## Review round 1

Findings B1 to B12 of the independent review (`v108-spec-r1.md`) and its
non-blocking notes are applied: LC-006, LC-312, LC-334, LC-336 to LC-338,
LC-345, LC-349, LC-075, LC-103, LC-120, LC-241, and the new LC-350 to LC-358.
Two runtime contexts and failed hooks are exercised offline only; the host
journeys use the single disposable Docker host by owner decision.

## Review round 2

Applied by integration-owner decision: LC-351 accepts the CLI's own override
files in `config_files` (R1); LC-336 derives the project name as Compose does
and refuses `${` in `name:` and in `COMPOSE_PROJECT_NAME` (R2); LC-312 (f)
requires NAME to equal `aibox-home-` plus the devcontainerId computed as the
CLI does, with or without a primary (R3); `executables.compose` is named in
LC-318 (R4); `attach --harness` execs the absolute `binaryPath` of
harness-state@v1 and accepts the 11 container identities plus `openai` (R5);
LC-335 states that LC-072 covers bind sources, and an `up` of an existing
container is recorded as `container:<ID>`.

## Open questions

- Whether a later CLI-style ADR renames the subcommands (`up` versus `start`).
- Retention of the operations store (age and size) is left to V1-20.
- Whether the session wrapper of V1-11 changes `attach`.

## Sources

`docs/product/v1/09-lifecycle.md`, chapters 16 and 18, `operation-core@v1`,
`settings-and-logging@v1`, `native-starters@v1`, `credential-transfer@v2`, the
v0 parity ledgers, issue 530.
