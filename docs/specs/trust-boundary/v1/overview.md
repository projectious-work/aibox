# Trust boundary: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is **frozen** (2026-12-22) for roadmap phase V1-21, "Harden the two-actor trust boundary"; see Approval.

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
| Variables in members that name files, services and caches are read literally by aibox and substituted by the CLI or Compose | TR-028, TR-023 |
| `stderrTail` redaction, multi-line secrets, format characters | TR-051 to TR-053 |
| The harness merge uses paths by name | TR-060 |
| `SECURITY.md` describes v0 only; the reporting route it names was disabled on 2026-12-22; no v1 security page | TR-070 to TR-072 |

TR-021, TR-022 and TR-028 close ways to the host that need no approval today. They and the Feature gap should be fixed before any v1 release that offers `up`, whether or not this version is frozen by then.

## Decisions of the integration owner

Delegated decisions, not answers of the owner; the owner may veto them.

| # | Decision |
|---|---|
| D1 | The context `local` is never a security boundary on a host; the boundary is where the process runs (TR-002). |
| D2 | The operator policy gets no new member. Evidence retention stays out, so chapter 13 has to change. See the answer to Q8. |
| D3 | A changed input digest is confirmed; the first run is not (TR-019). |
| D4 | Running members that can write the project are paused for the whole delegated `build`. They are not paused for `up`: there aibox refuses while such a member runs (round 2, N6). Chapters 03, 09 and 18 keep their rules on `build` and `rebuild`. |
| D5 | Capabilities that Features or images ask for are refused like those of `devcontainer.json`. |
| D6 | New classifier rules go into a new version of `credential-transfer`. |
| D7 | No new version of `settings-and-logging` (round 2). `operator-interface` gets version 6, for the hook approval and the step of `read_logs`. |
| D8 | All findings of review round 2 are accepted with the proposed corrections. |
| D9 | A host hook runs after a confirmation at the first run and after a change (see below). |
| D10 | The findings of the review of the four contracts (2026-12-22) are applied. Where the Docker CLI, Compose or buildx sources showed something else than the review assumed, the rule follows the source (see Source checks). |

**What the pause gives:** while the CLI reads the root for a `build`, no process in a paused member runs, so it cannot change what is read. **What it does not give:** nothing about containers started after the check, host processes, other machines on a shared file system, or `attach`. **Cost:** a running agent is frozen for the whole build, which can take as long as the operation time limit, and its requests in flight can time out.

**Why `up` has no pause:** `up` makes a delegated call only where the primary is not running, so only a Compose sidecar could be paused. The refusal is simpler and does not depend on how Compose treats a paused sidecar.

**Limit of D3:** records are kept 30 days, so after a removal and that time a run counts as first.

## Additions of this revision beyond the review text

Checked by the integration owner.

| Addition | Reason |
|---|---|
| TR-013 refuses where a resolved Feature is not the one the lockfile records | `read-configuration` of the pinned CLI resolves Features without the lockfile (fact F-7), so without this rule the check could read another release than `up` installs. aibox therefore names the recorded digests in a private override file for this one call (`metadata.pinnedConfig`), so that a newer release of a Feature does not block anything. **Cost:** a Feature that only another Feature names (`dependsOn`) cannot be pinned this way; where its moving reference has a newer release, `up` and `rebuild` are refused until the lockfile is updated. |
| `status` takes the IDs of paused containers from the records where it refuses the definition | A refused definition is refused from files alone, with no child call (LC-070, LC-334), so `status` cannot list members then. |
| A `runArgs` flag whose name holds `${` is `privileged`, not only one that starts with it | A variable inside a flag name has the same effect. The joined value of a short flag, such as `-v${localWorkspaceFolder}:/w`, is not part of the name. |
| `--volumes-from` is refused as `privileged` | It takes over mounts that nobody has seen, and TR-014 would stop the container after its start. |
| TR-028 also covers Compose `build.secrets` and `build.ssh` | They name files of the host. |
| A Compose `restart` policy is named as residual risk, not classified | Common in ordinary Compose files; `claims.notClaimed` already excludes engine restarts. |

## Source checks of the review corrections

Read in public source code on 2026-12-22, nothing run: `docker/compose` v5.8.1,
`compose-spec/compose-go` v2.17.0 (the version that Compose release names),
`docker/buildx` v0.39.1, `moby/buildkit` v0.35.1 (the version that buildx release names), `docker/cli` v29.10.1.

| Behaviour | Result |
|---|---|
| Compose gives the engine the name of the first network of a service as its network mode, and reuses an existing network by name | Confirmed, so a name `host` joins the host network. An external network is also found by its full ID, and in swarm mode by a prefix of it, so an external name of hexadecimal digits only, or any name of exactly 64, needs approval. Compose also reads the old form `external: {name: ...}`. |
| `post_start` and `pre_stop` hooks can be privileged | Confirmed: an exec with the `privileged` of the hook. |
| buildx reads the id of a secret as a file where it has no `src` and no variable of that name | Confirmed, also with `type=env` and no `env`. Keys are lower-cased and the value is read as CSV. |
| The engine CLI lower-cases mount keys and the type value and reads a mount as CSV | Confirmed. It also trims white space around the whole value, so that is unreadable too. |

## Answers of the owner

Given on 2026-12-22.

| Question | Answer | Effect |
|---|---|---|
| Q3. Host hooks | aibox shall not simply refuse them: Dev Containers accept `initializeCommand`, and aibox exposes no more than the Dev Container CLI already does. | TR-030, TR-035. That aibox asks before the first run and after a change is a decision of the integration owner (D9), not part of the answer. |
| Q8. Operator policy | It stays as it is today. | D2. The existing grant member `allowHostHooks` gets its effect; no member is added. |
| Private vulnerability reporting | Turned on for the repository on 2026-12-22. | TR-071 |

**D9.** The confirmation exists because the agent in the container can edit `devcontainer.json`. With the native tool the person who starts it chose to do so; through aibox an operator agent may start it, and nobody would see that the command changed. No snapshot of host-executed code is built: it could not cover code that a hook loads itself.

Roadmap wording for the V1-21 `summary`, applied with the freeze:

> Prove in-container denial of host authority, untrusted project-input review, exact deletion scope, secret redaction, race safety and security-reporting paths. Host-executed hooks run after an approval that shows the command and is bound to the exact input digest. The operator policy is not extended in this phase.

## Frozen contracts and product chapters that change

No frozen version is changed. Three new versions carry the changes: **`credential-transfer@v3`**, **`environment-lifecycle@v3`** and **`operator-interface@v6`**. Each is a full copy of its `v2` with a `CHANGES.md`, `basis = ["architecture@v1"]` and, for the roadmap, `V1-21` added. `credential-transfer@v3` comes first, because LC-073 names it. Names in `code` below refer to `interfaces.json` of this specification.

### `credential-transfer@v3`

| Statement of `v2` | Exact change | From |
|---|---|---|
| `inspection.scope.members` | Add `build.cacheFrom` (a string, or each element of an array). | TR-022 |
| `credentialDelivery.otherMembers.buildOptions` | Value-taking flags are `--secret`, `--ssh`, `--build-arg`, `--progress`. `--secret`, `--ssh` and `--build-arg` keep their entries. `--progress`, `--pull`, `--no-cache` give none. Every other element or flag gives one entry: kind `privileged`, class `sensitive`, `sourceForm` `none`, `access` `not_applicable`, `input` the element, `target` as `buildOptions.rule` says. | TR-022 |
| `credentialDelivery.otherMembers`, new `cacheFrom` | A value or array element that is not an image reference (`buildOptions.cacheFrom`) gives the same entry with `target` `cacheFrom`, `input` `/build/cacheFrom` or `/build/cacheFrom/<i>`. | TR-022 |
| `credentialDelivery.runArgs`, new `cluster`, and `privileged` | A joined cluster of short flags other than of the letters `d i t P q` only, `--device-cgroup-rule` and `--use-api-socket` are `privileged`. | TR-023 |
| `credentialDelivery.otherMembers.buildOptions` | The keys of a `--secret` value are compared in lower case; `type=env` is `variable_reference`. | TR-017 |
| `credentialDelivery.wrongTypes` | A non-string element of `build.options` or of a `cacheFrom` array gives that entry (in `v2`: none). A `cacheFrom` that is neither a string nor an array gives none. | TR-022 |
| `credentialDelivery.runArgs.hostNamespace` | `host_namespace` where the value, or the `name` field of the comma-separated form of `--network`, is exactly `host`, starts with `container:` or holds `${`; also where that form has no readable `name`. | TR-023 |
| `credentialDelivery.runArgs`, new rule, before the others | An element where a flag is expected that starts with `${` or `-${`, or whose flag name holds `${` (long flag: the text before the first `=`; short flag: the first two characters), is `privileged`, target `runArgs` (in `v2`: `unrecognized`). `--volumes-from` in every form is `privileged`, target `--volumes-from`. | TR-023 |
| `credentialDelivery.runArgs.ignored` | `--restart` leaves the ignored flags and stays value-taking: the value `no` gives no entry, every other value `unrecognized`, target `--restart`. | TR-023 |
| `fixtures/classification` (`devcontainer.json`, `expected.json`, `wrong-types.json`) | One case and one twin for each row above. | |
| CT-106, `fieldRules.target`, the result schemas | The targets of `privileged` that the rows above add. The result schema in force for `inspect_workspace` moves to `operator-interface@v6`, so that `harness-state` needs no new version. | TR-022, TR-023 |

No change: kinds, `mountRules`, recipes and examples.

### `environment-lifecycle@v3`

The call order is `sequences` of `interfaces.json`; it becomes `approval.order` and `record.sequences`.

| Statement of `v2` | Exact change | From |
|---|---|---|
| LC-010 | `read-configuration` is a further delegated command, for the check of TR-013 only. | TR-013 |
| LC-011, `delegation.devcontainer.argv`, `neverPassed` | `up` and `exec` carry `--mount-workspace-git-root false` at the position of `delegation.argv`. Add the vector `readConfiguration`. It alone holds `--id-label`, `--include-merged-configuration` and `--override-config`, which stay never passed in every other vector. | TR-021, TR-013 |
| LC-014, `delegation.devcontainer.output` | Add `delegation.readConfigurationOutput`. | TR-013 |
| LC-015 | A failed `read-configuration` is `failed`, `child_failed`. | TR-013 |
| LC-016 | `--frozen-lockfile` goes to `build` and `up` only; `metadata.pinnedConfig` and `metadata.lockfileRule` are added. | TR-013 |
| LC-330, LC-352 | For Compose, `read-configuration` gets `--docker-compose-path` too. | TR-013 |
| LC-030, `gapProof` | Name `pause` and `unpause` with `stop` and `remove`: the pinned CLI has no command for them either. | TR-018, TR-025 |
| LC-221, `messageValues` | A message may name the fixed commands of TR-018 and TR-025: fixed words, the runtime executable of the policy and full container IDs only. | TR-018, TR-025 |
| LC-355, new requirement | Where the primary container is absent, `stop` and `remove` take the recorded primary ID, and members are found through the project listing. | TR-018 |
| LC-031, `delegation.runtime` | Add `delegation.runtimeArgvAdded`: `pause` and `unpause` to `argv` and `native`, the running list to `argv` and `readOnly`. Remove `pause` and `unpause` from `forbidden`. | TR-018, TR-026 |
| `delegation.runtime.inspectMembers` | Add `delegation.inspectMembersAdded`. | TR-012 to TR-018, TR-026 |
| LC-049, `identity.states` | A paused container stays `unknown`. `build` runs with a paused member; `status` shows `pausedHint`; the other refusals are unchanged. | TR-018, TR-025 |
| LC-070, `inputSet` | Add local Feature directories including relative `dependsOn`; classification and digest from one read; per-file digests. | TR-010, TR-011, TR-019 |
| LC-072 | Also for native and metadata bind sources, the Dockerfile, every build context and `buildSources`: no link below the root; absent is refused. | TR-015, TR-016 |
| LC-073 | Name `credential-transfer@v3`. | D6 |
| LC-076, `inputSet.approvalKinds`, `compose.classification`, LC-335 | `not_inspected` no longer stands alone for local Features; merged metadata as `metadata`; `protectedPaths` and `protectedPathRule`; `buildSources`; `cache_from` as image reference; the bind below a root that another service can write is `sensitive`. | TR-012, TR-013, TR-017, TR-022, TR-024 |
| LC-334, `compose.uninspectable` | Add TR-028 (a), which applies to every definition, and (b) with `variables`. | TR-028 |
| LC-082, `approval.cli`, `approval.summary` | Confirmation when the digest changed; `changedFiles`; visible escapes; in `rebuild` the sentence that the workspace is frozen. | TR-018, TR-019, TR-052 |
| `approval.order`, `record.sequences` | As `sequences`; `record.steps` gets no new value. A `start_environment` can now hold `stop` effects. | TR-013, TR-014, TR-018, TR-027 |
| LC-103 | A record in state `refused` also for TR-013, TR-016 (except with `invalid_input`), TR-018, TR-026 and TR-027; a `child_failed` of `read-configuration`, and an `invalid_input` or `internal_error` found under the lock, go `authorized` to `failed`. | TR-040 |
| LC-071 | A refusal of LC-072 or LC-369 (a) carries no `inputDigest`; LC-075 is no refusal of the definition. | TR-028 |
| LC-072, LC-365, LC-366 | The message of an absent source; a stopped member with a property of `forbiddenRuntime`; `unreadableMount`; the sources of `buildSources`. | TR-015 to TR-017 |
| LC-334, LC-335, `compose.classification`, `compose.inspectedKeys` | Namespaces of other containers, top-level networks, `post_start` and `pre_stop`, device reservations under `deploy`, the spellings of `privileged`. `post_start`, `pre_stop`, `networks` and `deploy` are inspected keys. | TR-014, TR-023, TR-028 |
| `metadata.comparison`, `readConfigurationOutput`, `metadata.lockfileRule` | The second classification with `workspace.workspaceFolder`; the output key of a pinned Feature is mapped back. | TR-012, TR-013 |
| LC-075, LC-082 | The summary with `--yes`, the message of the refusal, and the grant that also covers a later CLI `up`. | TR-019, TR-030 |
| LC-360, LC-363 | The two workspace folder variables before the call; the key of a pinned Feature in the output. | TR-012, TR-013 |
| LC-372 | The record stays in its state; a refusal that cannot unpause is `partial`. | TR-025 |
| LC-104 | Save `pausedContainers` before `pause` and `delegatedCall` before `build` or `up`. | TR-019, TR-025 |
| LC-120, LC-164, `record.reconcile` | Reconciliation may, and must, unpause a container that a non-terminal record lists; this is the one change it makes to a resource. The state of that container is not compared with the reading before the lock. A record whose unpause failed stays in the non-terminal state that it has. | TR-025 |
| LC-131 | `build` may pause and unpause members and therefore discovers them. | TR-018 |
| LC-132 | `read-configuration` before an `up` that creates; the container check after `up`, with `stop` where it fails. | TR-013, TR-014, TR-024 |
| LC-134, LC-135 | The mount check comes before the start of a stopped container; `rebuild_required` only where it passes. | TR-016 |
| LC-142 | The order of `sequences.rebuild`. | TR-013, TR-018, TR-027 |
| LC-143 | A refusal or difference after a stop or removal is `partial`, `postcondition_failed`. | TR-027 |
| LC-145 | `status` shows `pausedHint`. | TR-025 |
| LC-183, `timeouts.inspectionLimit` | Each unpause and its inspection run in a fresh context of 10 seconds, also after cancellation or time limit. | TR-025 |
| LC-203, `logging.events` | `fields.subcommand` adds `logging.childSubcommandsAdded`; order of redaction for `stderrTail`; `textRules.events` for events and human output. | TR-052, TR-053 |
| LC-340 | `up` is refused while a member that can write the project runs; mount check before a start. | TR-016, TR-018 |
| LC-343 | As `sequences.rebuild`: members are stopped, the inputs checked again, then removed. | TR-027 |
| `schemas/operation-record.schema.json`, `baseline.relation` | Optional `inputFiles`, `delegatedCall`, `pausedContainers`. State that this supersedes OPC-042 of `operation-core@v1` for these members; no new `operation-core` version. An older aibox refuses such a record when it reads it by operation ID (OPC-056) and passes over it silently in a listing. Before a downgrade no record may be non-terminal and no container paused, and the record directory is moved away. | TR-019, TR-025 |
| `fakes`, `schemas/fake-scenario.schema.json`, fixtures, journeys | The fake CLI answers `read-configuration`; the fake runtime answers `pause`, `unpause`, the running list and the added members; scenarios for the engine states of `fixtures/attacks.json`; new argument vectors and calls in J-LC-03, J-LC-05, J-LC-21, J-LC-28 and the Compose journeys. | |
| LC-075, D31, `inputSet.hostHooksRefused`, `approval.order`, J-LC-04, J-LC-10 step 6, J-LC-09 | A host hook needs the approval of TR-030 for `up` and `rebuild` and none for `build`; `allowHostHooks` has its effect; still no flag `--allow-host-hooks`. LC-076 excludes `host_hook` as before. | TR-030 |
| LC-070, `inputSet` | Add the files that a host hook names (`hostHook.files`). | TR-035 |

No change: LC-074, `errors`, the operator policy schema, the operation-result schema apart from `$id` (failures reuse its codes; `pause` is not a result effect).

### `operator-interface@v6`

| Statement of `v5` | Exact change | From |
|---|---|---|
| OI-040 and the notes on `allowHostHooks` in `interfaces.json` | A host hook runs after the approval of TR-030; `allowHostHooks` true in the grant approves it over MCP. No snapshot is delivered. | TR-030 |
| OI-035 and the texts "until V1-21" | The context `local` is not a security boundary on a host; the boundary is where the process runs. | TR-002 |
| `readLogs.entry.order` | A first step redacts a secret that a Cc or Cf character splits. | TR-052 |
| Composition | Name `environment-lifecycle@v3` and `credential-transfer@v3`. | |
| `schemaInForce` of `inspect_workspace` | A result schema of this version: that of `harness-state@v2` with the entries of `credential-transfer@v3`. | TR-022, TR-023 |
| J-OI-26 | Hook with and without the grant member. | TR-030 |

### Not versioned

| Specification | Why no new version |
|---|---|
| `settings-and-logging@v1` | TR-051 only redacts more than RED-001 asks; the order for `stderrTail` and the event text are stated here and in LC-203. |
| `harness-state@v2` | TR-060 adds to HS-048. |
| `doctor@v3`, `architecture@v1` | Not touched; `doctor` uses only the `mounts` rules of the classifier. |

Whether the text change of the `authority` guide needs a new `guidance` version was not established.

### Product chapters

The owner decided the substance on 2026-12-22 (answers Q3 and Q8); the wording is delegated.

| Chapter | Change | Why |
|---|---|---|
| 09 | The inventory and approval concern the host-executed hook (`initializeCommand`) and belong to `up` and `rebuild`; `build` runs no host hook. In the CLI the approval is the confirmation of the person, bound to the input digest; over MCP it is a grant of the operator policy. Hooks that run in the container need no approval. | Q3 |
| 13 | The policy holds no evidence retention. Hooks: in the CLI approval at the first run and after a change; over MCP a grant with the existing member for every start that runs the hook, whatever was approved in the CLI. A start by a grant also covers a later CLI `up` with the same digest. | D2, Q3 |
| 18 | Host hooks: replace the denial by default, the read-only snapshot and the refusal of hooks that load workspace code by the approval bound to the input digest, which includes the files that the command names; state the remaining risk (code that such a file loads, shell variables, command substitutions). Rebuild: where the input changed between the stop and the removal, nothing is removed, the members stay stopped and the result is `partial`. | Q3, TR-027 |
| 20 | US-04: step 2 shows the hook command and the named files with their digest state, not a snapshot of all host-executed code; step 3: a grant has an expiry, a CLI confirmation holds until the input digest changes. | Q3 |
| 03 | none | |

## Scope

Not here: platforms beyond `linux/amd64` with Docker (V1-22); supply-chain signing and scanning (release phases); a separate operating system account for the operator; network isolation of containers.

## Approval

- Frozen 2026-12-22 by the integration owner under the owner's delegated approval of 2026-12-04; the owner may veto. Frozen together with `credential-transfer@v3`, `environment-lifecycle@v3` and `operator-interface@v6`.
- Independent reviews v121-spec-r1 and r2 (trust boundary) and v121-contracts-r1 and r2 (all four versions): the last one found them ready after listed text corrections; the integration owner checked those corrections.
- Not run: no implementation exists, no attack case has run, and nothing was run on a real engine or against a real registry.
- The owner decided on 2026-12-22 that host hooks are not refused and that the operator policy stays as it is. The confirmation of a hook and all other decisions are those of the integration owner.

## Open at the freeze

- Nobody has run an attack case; no implementation and no fake engine run these states yet.
- Nothing was run on a real engine or against a real registry (fact F-9 and the Compose side of F-1).
- One release note: `docs.releaseNote` of `interfaces.json`.
- Not seen in the sources: whether the engine accepts a network whose name starts with `container:` where Compose would create it. The rule refuses it either way.

## Sources

Chapters 03, 09, 13, 17, 18 and 20 of the v1 product description; `architecture@v1`; `environment-lifecycle@v2`; `operator-interface@v5`; `credential-transfer@v2`; `harness-state@v2`; `roadmap.yaml` V1-21; `SECURITY.md`; the pinned CLI archive.

For the secret without `src` and `env` (buildx v0.39.1): `build/opt.go`, function
`CreateSecrets`, hands each secret to `secretsprovider.NewStore`
(`session/secrets/secretsprovider/store.go` of buildkit v0.35.1). Where `env`
and `src` are empty, `NewStore` takes the variable named by the id if
`os.LookupEnv(id)` finds one, and else reads the id as a file.
`util/buildflags/secrets.go`, function `(*Secret).ResolveSource`, states the same
rule.
