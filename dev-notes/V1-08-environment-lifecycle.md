# V1-08 build, start, stop and remove exact environments

V1-08 implements the frozen specification `environment-lifecycle@v1`
([`spec/environment-lifecycle/v1/`](../spec/environment-lifecycle/v1/)).
Implementation pull requests carry `Spec: environment-lifecycle@v1` and never
change `spec/`. Other sections of this note are added by the other work
packages of the implementation track.

## Implementation readings

Where the frozen requirement text and a fixture or golden disagree, the
requirement text wins (integration-owner decision). Each case is a reading. The
tests in `internal/lifecycle/definition_test.go` carry the deviating outcome
under the reading ID.

| Reading | Requirement | Fixture | Decision |
|---|---|---|---|
| R-LC-334-duplicate-key | LC-334, LC-335 | `compose-parent-bind`, `compose-workspace-bind` | Both files repeat the `volumes:` key of the service `app`. Compose rejects a duplicate key, so aibox refuses the file with `unsupported_definition` (reason: the document repeats a key). The goldens (`bind_mount:sensitive` and `bind_mount:ordinary` with the named volume) are a spec defect. The bind classification itself is tested with a single `volumes:` key (`..:/workspaces/x` ordinary, `../..:/p` sensitive). |
| R-LC-075-hook-listed | LC-075 | `compose-host-hook` | The golden has `hostHooks: []`. LC-075 says `inspect_environment` lists the hook in `data.declared.hostHooks`, and LC-334 applies the same to a Compose definition: the list is `["initializeCommand"]`. |
| R-LC-335-golden-subset | LC-074, LC-335 | `compose-sensitive`, `compose-privileged`, `compose-host-network`, `compose-devices`, `compose-host-hook` | The goldens list only the refusing entry. The full classification also holds the ordinary `named_volume_mount` of the home volume of `app`. The test requires the golden entries to be a subset. |
| R-LC-335-env-auth-name | LC-335, `compose.classification.map` (environment) | `compose` | `compose.local.yaml` sets `POSTGRES_HOST_AUTH_METHOD`. The name matches the `auth` rule of `envRules`, so `db/container_env:sensitive` is classified and `build` needs approval (`not_authorized` without `--yes`). The golden (no entry, `succeeded` without flags) disagrees. **Open for the integration owner:** the acceptance scenario for `compose` either needs approval or the fixture needs a different variable. |
| R-LC-335-merge-key-golden | LC-335 | `compose-merge-key` | The golden has `app/named_volume_mount:ordinary`, but neither the merged `x-base` nor `app` declares a `volumes` entry (the top-level `volumes:` is not a mount of a service). The classification is empty and `build` needs no approval. |
| R-LC-335-order | LC-335 | `compose` (golden order `db`, `app`) | The classification is ordered by service name, then kind, then target (devcontainer.json entries, with no service, first); entries that tie keep document order. The status summary lists each distinct `<service>/<kind>:<class>` once (`compose-env-secret` has two `container_env:sensitive` entries and one string). |
| R-LC-332-env-order | LC-332 against `compose.inputSet.order` | none | `compose.inputSet.order` puts the root `.env` before the `.env` of the first Compose file's directory; LC-332 says the reverse. LC-332 wins: the `.env` of the first file's directory, then the root `.env`. The `.env` files are in the digest only where they exist. |
| R-LC-332-base-files | LC-070, LC-332 | none | The Compose input set extends the native set (LC-070): the configuration file, the lockfile and the build files of `devcontainer.json` come first, then the Compose files in the order of LC-332. The digest uses `HashOrderedInputManifest` for a Compose definition and `HashInputManifest` (sorted) for a native one. `env_file` files are ordered by service name, then listed order, then by file for the same service; build inputs (Dockerfile resolved against the context, then the files directly in the context) by service name. |
| R-LC-334-top-keys | LC-334, `compose.inspectedKeys.top` | none | A top-level key other than `services`, `volumes`, `networks`, `secrets`, `configs`, `name` and `x-*` is refused (for example the obsolete `version`). `x-*` extension keys are accepted at the top level and in a service, and ignored. Nothing else is accepted in `build`. |
| R-LC-335-mapping | `compose.classification.map` | none | `cap_add`, `security_opt` and `devices` give one `privileged` entry per item. A named volume whose top-level definition has `driver_opts` or a driver other than `local` is classified `named_volume_mount:sensitive` (it can bind a host path). A service `secrets` or `configs` reference to a definition with `file` is `bind_mount:sensitive`, with `environment` `container_env:sensitive`, otherwise `not_inspected`. A mount type other than bind, volume or tmpfs is `not_inspected`. A `profiles` list on the primary service is refused (aibox passes no `--profile`). |
| R-LC-074-order | LC-074, LC-075 | none | Where a definition holds both a refused kind and a host hook, `Gate` refuses with `sensitive_request_refused` first (LC-074 comes first). |
| R-LC-120-result-effects | LC-120, LC-354 | `record.partial-reconciled`, `r22-remove-partial-stale-recon` | The embedded result of the golden lists the effects before promotion (`stop` completed, `remove` unknown) while the record lists both completed. LC-120 says the record carries "the observed effects and an embedded result", so the embedded result of a reconciled record carries the same observed lists as the record (promoted effects completed, unobserved ones dropped). |
| R-LC-120-initiator | LC-120 | `record.partial-reconciled` | A record stores no initiator. The embedded result of a reconciled record gets initiator `cli` where the `grantId` starts with `cli-` (approval.cli.grantId), else `mcp`. Its target holds `runtimeContext` of the request that reconciles and the primary container ID of the record. |
| R-LC-120-order | LC-103, LC-120 | none | Under the lock the order is: save `validated`, save `authorized`, reconcile the other non-terminal records of the environment, recompute the digest, discover again, save step `revalidated`. LC-103 puts the record first; LC-120 puts reconciliation before the operation acts. A failure of reconciliation leaves the new record in `authorized` for the caller to finish as `refused` (`recovery_required`). |
| R-LC-337-project-listing | LC-041, LC-337, LC-350 | `s17`, `s19` | A discovery lists the Compose project (`ps --filter label=com.docker.compose.project=<p>`) only where exactly one primary exists, and inspects only the containers that it has not inspected in that call (s17). Without a primary the project is listed once by `PreUpCheck` (LC-350, s19) and not by the discovery. |
| R-LC-338-shared-rule | LC-338 | `s18`, `compose.identity.shared` | A project container is shared with another environment where it carries `devcontainer.local_folder` or `devcontainer.config_file` of another environment, or fails the labels of LC-351 while it carries a service of this environment (not a one-off), or is a member of another recorded environment. Any other container of the project is an orphan (owned false). |
| R-LC-353-absent-by-ps | LC-353 | none | `inspect --type container` of an absent container exits non-zero for every runtime. aibox reads that as absence only where `ps -a --no-trunc --filter id=<ID>` then does not list the ID; otherwise the read failed and reconciliation ends with `recovery_required`. `volume inspect` is read as absent only where its error says `no such volume`. |
| R-LC-354-up-known-id | LC-354, `record.writeAhead` | none | An unknown `up` of `container:<ID>` (a stopped container that `up` starts) is promoted where the container is running afterwards and dropped otherwise. A creation (`container:unresolved`) is promoted where exactly one candidate has `Created` not earlier than the record's `createdAt`; none, or an older one, drops the effect; two or more, or a failing read, is `recovery_required`. |
| R-LC-103-finish-route | LC-103, `record.earlyTerminal` | none | operation-core allows only some transitions. `Journal.Finish` saves a terminal state directly where the transition is allowed (`no_change`, `refused`, `failed` from `authorized`; `failed`, `refused` from `validated`; `partial`, `failed`, `cancelled`, `timed_out` from `executing`) and otherwise passes through `inspected` (for example `succeeded` from `executing`, `cancelled` or `rebuild_required` from `authorized`) and, for a record still `validated`, through `authorized`. |
| R-LC-139-environment-match | LC-107, LC-139 | none | An operation record has no runtime context member. The records of an environment are those with the same canonical root and configuration path; the lock key and the endpoint fingerprint already bind the runtime. |
| R-LC-012-podman-first | LC-012, LC-047 | none | A policy context of kind `podman` is refused with `dependency_incompatible` before `--version` and before any other call, so a refused request makes no call. |
| R-LC-141-retained-all | LC-141, LC-132 | `r03`, `r04`, `r05`, `r06`, `r07`, `r17` | `retainedData` of stop, remove and rebuild lists volumes, bind sources, the container's image and non-default networks (LC-141); the goldens of stop and rebuild omit the image. Start lists volumes and bind sources only (LC-132), as `r03` does. |
| R-LC-088-no-read-record | LC-088, `results.evidence` | `r18`, `r29` | A read takes no lock and saves no record, so its `evidence` is empty; `r18` and `r29` name an `operation-record:` that does not exist. |
| R-LC-145-configuration-entry | LC-145 | `r29` | `data.configuration` always holds the entry `devcontainer.config` (layer project, domain native), also for Compose; `r29` has `[]`. `inputFiles` of a native definition are sorted by path (LC-070) and those of a Compose definition keep the digest order of LC-332 (configuration first); `r29` lists the configuration last. |
| R-LC-139-absent-view | LC-139, LC-315 | `r09`, `r26` | An absent container is reported with kind, ID, role, state and owned only; no record keeps its image ID or name, so `imageId` and `names` of `r09` and `r26` are not reproducible. |
| R-LC-015-build-failure-inspected | LC-015, LC-161 | `s02` | A failed build is `failed` only where `image ls` after the build shows no new image; the run makes one more `image ls` call than `s02` lists. Where a new image appears the outcome is `partial`. |
| R-LC-103-deferred-refusal | LC-103, `record.earlyTerminal` | `s08`, `s16`, `r32`, `r36` | A refusal that the reads before the lock already decided (ambiguity, a foreign ID, an unproven purge) still takes the lock and is saved as a `refused` record, as `r11`, `r27`, `r32` and `r36` show; the discovery under the lock is skipped (`MutationParams.Before.Err`), so the calls are those of the fixtures. Definition refusals (LC-074 to LC-075, `purge_not_supported`, `lockfile_missing`) leave no record. |
| R-LC-312-endpoint-proof | LC-312 (c) | `s15` | Records have no endpoint fingerprint member, so the creator proof matches the canonical root and configuration path only; the endpoint is part of the lock key and of every discovery. |
| R-LC-136-earliest-creation | LC-136, LC-354 | none | `CreationInput` reads the earliest record whose confirmed `up` names the container: a later `up` of a stopped container starts it and does not create it. |
| R-LC-142-rebuild-artifacts | LC-142 | `r17` | `data.resources` of a rebuild lists the new primary and the images of the preflight as artifacts; the container's own image is `imageId` of the primary. |
| R-LC-082-id-bound-yes | LC-082, LC-083 | `r20` | `--yes` approves the container ID and the digest that it carries (`Request.Yes` with `ResourceID` and `ExpectedInputDigest` supplied by the user); a different discovered ID is `identity_changed` under the lock, never an approval of another container. |
| R-LC-082-yes-is-boolean | LC-082, `cli.flagRules.yes` | none | `--yes` is a boolean flag, not a value: the ID and the digest that bind it are the separate `--resource-id` and `--expected-input-digest`, which `--yes` requires (`usage_error` otherwise). |
| R-LC-147-effective-config | `cli.commands`, `mcp.tools` | none | `status` has no `--effective-config` flag (an unlisted flag is `usage_error`, CFG-056); the MCP `effectiveConfig: true` of `inspect_environment` is an `invalid_request` result with `invalid_input`. |
| R-LC-007-selectors | LC-007, LC-357 | none | The CLI anchors a relative `--project` to the working directory at start; `--config` is passed as given and resolved against the root by the use case. `--policy` and the MCP `--policy` must be absolute (`usage_error`). |
| R-CFG-024-user-name | CFG-024, LC-080 | none | The principal check reads the effective user name from `/etc/passwd` and not from `os/user`, because the binary must not import `os/user` (`TestStaticBinaryWithoutUserDatabase`). |
| R-LC-130-mcp-contexts | `mcp.contexts` | none | `mcp serve --context operator` registers only the seven operator tools; the local context keeps only `inspect_workspace`. `--policy` and `--requester` are `usage_error` outside the operator context. |

## WP2: runtime adapter, identity, record and lock (API for the operations layer)

Files: `runtime.go` (fixed argv, closed child environment, probes, native
effects, `build`/`up`), `identity.go` (inspect parsing, `Probe`, `Discover`,
`PreUpCheck`, `Recheck`), `journal.go` (write-ahead record, `Reconcile`,
replay, record queries), `mutation.go` (lock, `BeginMutation`, N-b). A failure
that a step reports to the flow is a `*refusal` (read it with `RefusalFor`);
a record that cannot be saved is a `*SaveError`.

## WP3a: the application core (API for the CLI and the MCP adapter)

Files: `service.go` (Config, Request, Service, the flow up to the policy and the
discovery), `approval.go` (CLI invocation and confirmation, MCP grant, retained
data), `mutate.go` (target, replay, sink gate, `BeginMutation`, `Finish`),
`effects.go` (stop/remove steps, interruption, partial results), `ops_*.go` and
`purge.go` (the operations), `views.go` (data payloads), `events.go` (log events),
`attach.go`.

One request type, one `contract.Result`: `New(Config).Execute(ctx, Request)`.
The order is parse, policy, definition and gate, probe, discovery, LC-008
resolution, digest binding, approval, replay, sink gate, lock and record,
effects, `Finish`. `Attach(ctx, AttachRequest, AttachIO)` is the human-only
command: it takes no lock, saves no record and returns the child's exit status.

## WP3b: the CLI and MCP adapters

Files: `cmd/aibox/lifeflags.go` (the lifecycle flag table, `extraFlags`, kept
apart from the settings-and-logging `flagTable` that a drift test compares),
`cmd/aibox/lifecycle.go` (configuration from the settings, request mapping,
`attach`, the typed confirmation), `internal/mcpserver/operator.go` (the seven
operator tools and their closed schemas). The adapters hold no lifecycle logic:
they parse, map to `lifecycle.Request` and print the `contract.Result`.
The `Confirmer` is set only where stdin and stderr are terminals; MCP never
sets it. `host.seams` replaces the runner, the executable resolution and the
record store in tests.
