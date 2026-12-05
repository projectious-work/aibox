# Environment lifecycle: overview (version 1)

This file is not normative. The contract is `requirements.md`,
`interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a
**draft**: it is not reviewed and not frozen. Every owner decision below is
written into the contract with the recommended option applied and marked
**(recommended, applied)**.

## Goal

Let an operator build, start, stop, remove and rebuild the Dev Container
environment of one project through the `aibox` CLI and the operator MCP
context, with exact identity, no action on anything aibox did not find by the
workspace's own labels and IDs, documented retention, idempotent retries, an
honest partial-failure model with recovery evidence, and the same result
through CLI and MCP.

## Scope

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

No Compose, no `prune` or volume, image or network removal, no remote daemon,
no Podman, no macOS, no tmux session or harness launch, no `check_environment`
or `read_logs`, no credential transfer changes, no in-container denial tests.
Retained data is reported, never deleted.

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
| D8 | Retention: remove deletes the container only; volumes, bind sources, networks (non-default) and images are listed in `retainedData`. | Home volume holds user state and credentials; deletion is a separate decision. |
| D9 | `start_environment` on a changed input returns `rebuild_required` (exit 6) and creates nothing. | The frozen outcome; the operator decides on a disruptive rebuild. |
| D10 | Rebuild is preflight build, stop, remove, up; a failed preflight touches nothing. | Keeps the old container until a replacement is buildable. |
| D11 | Write-ahead record: unknown effects are recorded before an effect and moved to completed on confirmation. | A crash leaves honest evidence. |
| D12 | Stale records are reconciled under the lock by the next mutating request, never by PID; `inspect_operation` reports `stale` by lock freedom only. | PIDs are reused; reading must not mutate. |
| D13 | Replay by `requestId` with a `requestFingerprint`; a changed request with the same ID is `request_id_reused`. | Safe retry. |
| D14 | One lock per environment (OPC-060 key) with `execution.lockWaitSeconds`; timeout gives `busy`, retryable. | Serialization without blocking other projects. |
| D15 | Cancellation: SIGTERM to the process group, 5 s, SIGKILL; outcome `cancelled` (no effect) or `partial` (effect exists), exit 130. Time limit: `timed_out`/`partial`, exit 124. | Matches operation-core. |
| D16 | N-b (issue 530): the operation record is separate from logging. With `logging.level` `off` the record is still written. With `logging.required` true and no opened sink, a mutating operation is refused `operation_record_unavailable` before any effect; read-only operations still run. A flag cannot lower `logging.required`. | A required sink that is not open is a failure, not silence. |
| D17 | Approval: CLI `--yes` plus resource ID and digest for destructive operations, typed confirmation (first 12 ID characters) at a terminal; MCP only by operator-policy grants bound to requester, project, config, operation, context, digest and resource; policy loaded once at server start. | The frozen policy model; agents cannot approve themselves. |
| D18 | Sensitive definitions (Compose, runtime socket, privileged, host namespaces, broad binds, host hooks without grant) are refused using the credential-transfer@v2 classifier. | Reuse, no second classifier. |
| D19 | Children get a closed environment (`PATH`, `HOME`, `LANG`, `DOCKER_HOST` if `unix://`, `TERM` for attach); credentials and `DOCKER_CONFIG`/`DOCKER_CONTEXT` never pass. | Credential boundary. |
| D20 | "Disposable" for the demo means: a copy of `examples/minimal` in a run directory, resources labelled by path and recorded IDs, removed by ID after proof, on a host a human confirmed as disposable. | Safe repeatability. |
| D21 | Host harness safety: run ID of 8 hex digits, `--confirm-disposable` required, refusals (remote `DOCKER_HOST`, non-amd64, root, run directory in HOME), cleanup of only resources it created by full ID after proof, a recorder shim, evidence with booleans, digests and counts only. | A harness must not harm a shared host. |
| D22 | Result `data` payloads are extended by a lifecycle result schema; the record schema is the frozen one with narrowed operations. | Testable, no contradiction of operation-core. |

## Owner questions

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
4. **Retention of the home volume on remove.**
   Options: (A) always retain, report; (B) retain unless `--purge-home`; (C) remove with confirmation.
   Recommendation **A (applied)**: purge belongs to V1-20.
   Per option: B adds a flag, a requirement and a journey; C adds volume removal to the native effects and to the gap proof.
5. **Input digest scope.**
   Options: (A) declared files with bounds (applied); (B) config file only; (C) also resolved remote features.
   Recommendation **A**: B misses a Dockerfile change, C needs network.
   Per option: B shrinks `inputSet` and J-LC-04; C adds network access to approval.
6. **Compose-based definitions.**
   Options: (A) refuse `unsupported_definition` (applied); (B) delegate with the CLI and no identity proof; (C) support with per-service identity.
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

## Open questions

- Whether a later CLI-style ADR renames the subcommands (`up` versus `start`).
- Retention of the operations store (age and size) is left to V1-20.
- Whether the session wrapper of V1-11 changes `attach`.

## Sources

`docs/product/v1/09-lifecycle.md`, chapters 16 and 18, `operation-core@v1`,
`settings-and-logging@v1`, `native-starters@v1`, `credential-transfer@v2`, the
v0 parity ledgers, issue 530.
