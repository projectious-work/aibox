# environment-lifecycle@v3: changes from v2

Draft for roadmap phase V1-21. It is a complete copy of the frozen `environment-lifecycle@v2` with the changes that `trust-boundary@v1` lists under `environment-lifecycle@v3`. Requirement and journey IDs are stable; none is retired or reused. The wire formats keep their names. The operation record gains three optional members. `SPEC.toml` records no decision.

## Beyond the list in trust-boundary@v1

| Change | Why it was needed |
|---|---|
| LC-030 and `gapProof.unknown` name `pause` and `unpause` | they become native effects |
| LC-221 has a closed exception | the listed refusals must name commands, files, keys and Features |
| `inspectMembersAdded` also inspects volumes mounted by members | `expectedMounts` needs their driver and options |
| LC-355 and LC-376: members and `stop` where the primary is absent | `aibox stop` without an ID finds nothing there, so the named step did not work |
| `compose.buildKeys`: `cache_from` moved from ordinary to inspected | the image-reference rule applies to it; one v2 definition fixture changed |
| `compatibility.downgrade` | an older aibox passes over a newer record in listings, it does not only refuse it |

## Requirements

New: LC-360, LC-361, LC-362, LC-363, LC-364, LC-365, LC-366, LC-367, LC-368, LC-369, LC-370, LC-371, LC-372, LC-373, LC-374, LC-375, LC-376, LC-377, LC-378.

Changed:

| ID | Change |
|---|---|
| LC-010 | `read-configuration` is a delegated command |
| LC-011 | new vector; `--mount-workspace-git-root false` on `up` and `exec` |
| LC-014 | its output is read |
| LC-015 | its failure is `child_failed` |
| LC-016 | `--frozen-lockfile` to `build` and `up` only |
| LC-030 | `pause` and `unpause` are native |
| LC-031 | `pause`, `unpause`, the running list |
| LC-049 | a paused member during `build`; `status` names it |
| LC-070 | local Feature directories; files a host hook names; one read; per-file digests |
| LC-071 | the refusals of LC-072 and LC-369 (a) carry no `inputDigest`; LC-075 is no refusal of the definition |
| LC-072 | links below the root, absent sources and the message for them |
| LC-073 | `credential-transfer@v3` |
| LC-075 | a host hook runs for `up` and `rebuild` after approval; it is no longer refused |
| LC-076 | new entries and refusals |
| LC-082 | confirmation for a changed input and for a host hook; visible escapes |
| LC-103 | refused record; a failed `read-configuration`, `invalid_input` and `internal_error` under the lock end `failed` |
| LC-104 | `pausedContainers`, `delegatedCall` |
| LC-131 | `build` discovers and pauses |
| LC-132 | metadata check and container check |
| LC-134 | mount check before a start |
| LC-135 | `rebuild_required` only where that check passes |
| LC-142 | order with pause, check and second comparison |
| LC-143 | `partial` after stop or removal |
| LC-145 | paused hint |
| LC-164 | unpause is not a resumption |
| LC-120 | reconciliation unpauses |
| LC-183 | fresh context for unpause |
| LC-203 | `stderrTail` order; subcommands |
| LC-221 | a closed exception for commands and names in messages |
| LC-330 | `read-configuration` for Compose |
| LC-334 | variables; a host hook leaves the refusals |
| LC-335 | `cache_from`, sibling bind; hook approval |
| LC-340 | `up` refused while a writer runs; mount check |
| LC-343 | rebuild order |
| LC-352 | `--docker-compose-path` for `read-configuration` |
| LC-280, LC-335 (source) | `credential-transfer@v3` |
| LC-355 | `resourceId` must be the recorded primary where the primary is absent |

The corrections of the contract review (2026-12-22) changed within version 3:
the namespaces, networks, hooks, device reservations and `privileged`
spellings of Compose (LC-334, LC-335); the files that a host hook names; the
second classification of the definition with `workspace.workspaceFolder`
(LC-360); the pinned Feature key (LC-363); the sources of build secrets and
unreadable mounts (LC-366); the summary with `--yes` (LC-075, LC-082); the
record of a refusal that cannot unpause (LC-372); a forbidden property of a
stopped member (LC-365). After the second review round: the two workspace
folder variables where no `read-configuration` ran (LC-365, LC-366), repeated
and unreadable mounts (LC-366), quoted hook paths (LC-070), the refusals that
cannot unpause (LC-372) and the narrower rule for hexadecimal network names
(LC-335).

## Journeys

| ID | New journey |
|---|---|
| J-LC-43 | local Features and links |
| J-LC-44 | metadata check and private override file |
| J-LC-45 | containers after `up` and before a start |
| J-LC-46 | protected paths |
| J-LC-47 | paused writers |
| J-LC-48 | sidecar running, primary absent |
| J-LC-49 | changed input |
| J-LC-50 | variables and build options |
| J-LC-51 | output text |
| J-LC-52 | older records and downgrade |
| J-LC-53 | real engine (host) |
| J-LC-54 | host hooks run only after approval |

| ID | Change |
|---|---|
| J-LC-01 | nine unknown names; the `readConfiguration` exception |
| J-LC-03 | call list |
| J-LC-04 | `host-hook`: `build` succeeds; `up` and `rebuild` need approval |
| J-LC-05 | call list |
| J-LC-09 | typed confirmation of a host hook; verifies LC-075 |
| J-LC-10 | step 6: the grant member `allowHostHooks` has its effect |
| J-LC-21 | rebuild order |
| J-LC-23 | `exec` vector |
| J-LC-28 | rebuild order |
| J-LC-29 | new `compose-cache-from-options` row; `compose-host-hook` is no longer refused |

## Files

Outside this directory: `scripts/spec/spec_paths.py` (`ENVIRONMENT_LIFECYCLE_V3`; `ENVIRONMENT_LIFECYCLE` stays version 2) and `scripts/spec/validate-contracts.py` (checks version 2 and version 3).

Removed compared with v2: `FREEZE.sha256` (a draft carries no freeze record).

Changed:

| File | Change |
|---|---|
| `CHANGES.md` | replaced by this list |
| `SPEC.toml` | version, kind, basis, roadmap, status draft |
| `fixtures/INDEX.json` | inventory |
| `fixtures/definitions/compose-build-keys/.devcontainer/compose.yaml` | `cache_from` is now an image reference |
| `fixtures/definitions/compose-host-hook/.devcontainer/devcontainer.json` | comment lines |
| `fixtures/definitions/expected.json` | one new row; the two host hook rows now build |
| `fixtures/definitions/host-hook/.devcontainer/devcontainer.json` | comment lines |
| `fixtures/evidence/host-evidence.example.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.canary-found.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.leftover.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.prune-called.json` | version constant |
| `fixtures/evidence/invalid/host-evidence.wrong-arch.json` | version constant |
| `fixtures/scenarios/s01-build-success.json` | call lists |
| `fixtures/scenarios/s02-build-child-failure.json` | call lists |
| `fixtures/scenarios/s03-up-create.json` | call lists |
| `fixtures/scenarios/s09-up-exit0-no-container.json` | call lists |
| `fixtures/scenarios/s10-rebuild-preflight-failure.json` | call lists |
| `fixtures/scenarios/s11-cancel-during-up.json` | call lists |
| `fixtures/scenarios/s13-cancel-before-effect.json` | call lists |
| `fixtures/scenarios/s14-timeout-before-effect.json` | call lists |
| `interfaces.json` | argument vectors, runtime calls, the new catalogs (`metadata`, `buildSources`, `variables`, `expectedMounts`, `forbiddenRuntime`, `protectedPaths`, `sequences`, `failures`, `nextStep`, `hostHook`, `pausedHint`, `textRules`, `compatibility`), fakes |
| `journeys.md` | journeys listed above |
| `overview.md` | version 3, draft |
| `requirements.md` | rows listed above; the section Trust boundary (LC-360 to LC-378); Security and data |
| `schemas/fake-scenario.schema.json` | `$id`; engine properties, `readConfiguration`, project changes, fault count, created container |
| `schemas/host-evidence.schema.json` | `$id`, version constant, J-LC-53 |
| `schemas/operation-record.schema.json` | `$id`; optional `inputFiles`, `delegatedCall`, `pausedContainers` |
| `schemas/operation-request.schema.json` | `$id` names version 3 |
| `schemas/operation-result.schema.json` | `$id` names version 3 |
| `schemas/operator-policy.schema.json` | `$id` names version 3 |

New:

| File | Content |
|---|---|
| `fixtures/attacks.json` | attack cases with harmless twins, those of trust-boundary@v1 included |
| `fixtures/definitions/compose-cache-from-options/.devcontainer/Dockerfile` | attack twin of `compose-build-keys` |
| `fixtures/definitions/compose-cache-from-options/.devcontainer/compose.yaml` | attack twin of `compose-build-keys` |
| `fixtures/definitions/compose-cache-from-options/.devcontainer/devcontainer.json` | attack twin of `compose-build-keys` |
| `fixtures/engine-states.json` | engine states of those cases |
| `fixtures/records/invalid/record.delegated-false.json` | record with the new members, and three invalid records |
| `fixtures/records/invalid/record.input-file-absolute.json` | record with the new members, and three invalid records |
| `fixtures/records/invalid/record.paused-name.json` | record with the new members, and three invalid records |
| `fixtures/records/record.executing-paused.json` | record with the new members, and three invalid records |
| `fixtures/results/r39-build-paused-succeeded.json` | new results |
| `fixtures/results/r40-up-metadata-refused.json` | new results |
| `fixtures/results/r41-up-forbidden-runtime.json` | new results |
| `fixtures/results/r42-compose-up-sidecar-running.json` | new results |
| `fixtures/results/r43-compose-stop-without-id.json` | new results |
| `fixtures/results/r44-compose-stop-sidecar.json` | new results |
| `fixtures/results/r45-build-unpause-failed.json` | new results |
| `fixtures/results/r46-stop-after-unpause.json` | new results |
| `fixtures/results/r47-up-stopped-mount-refused.json` | new results |
| `fixtures/results/r48-up-foreign-writer.json` | new results |
| `fixtures/results/r49-rebuild-paused-succeeded.json` | new results |
| `fixtures/scenarios/s23-build-paused.json` | new scenarios |
| `fixtures/scenarios/s24-up-metadata-refused.json` | new scenarios |
| `fixtures/scenarios/s25-up-forbidden-runtime.json` | new scenarios |
| `fixtures/scenarios/s26-compose-sidecar-primary-absent.json` | new scenarios |
| `fixtures/scenarios/s27-unpause-fails-then-reconciled.json` | new scenarios |
| `fixtures/scenarios/s28-up-stopped-mount-refused.json` | new scenarios |
| `fixtures/scenarios/s29-up-foreign-writer.json` | new scenarios |
| `fixtures/scenarios/s30-rebuild-paused.json` | new scenarios |
| `schemas/attack-cases.schema.json` | schema of `fixtures/attacks.json` |
| `schemas/engine-states.schema.json` | schema of `fixtures/engine-states.json` |
