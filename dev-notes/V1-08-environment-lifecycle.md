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
| R-LC-335-env-auth-name | LC-335, `compose.classification.map` (environment) | `compose` | `compose.local.yaml` sets `POSTGRES_HOST_AUTH_METHOD`. The name matches the `auth` rule of `envRules`, so `db/container_env:sensitive` is classified and `build` needs approval (`not_authorized` without `--yes`). The golden (no entry, `succeeded` without flags) disagrees. Decided (D9, integration run 1): the product is right; the Compose calls of the acceptance scenarios carry `--yes` and `--expected-input-digest`. |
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
| R-LC-139-absent-view | LC-139, LC-315 | `r09`, `r26` | Retired (decision D8, integration run 1). The embedded result of the record that proves the removal (LC-139) holds `imageId` and `names` of the container, so an absent primary is reported with them, as `r09` and `r26` show. |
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
| R-LC-070-policy-binding | LC-070, LC-084, OPC-094 | none | **Spec defect for environment-lifecycle@v2 (decision D1).** LC-070 binds `inputDigest` to the SHA-256 of the policy file, and LC-084 requires an MCP grant, which is a member of that same file, to name `inputDigest`. No grant can name a digest that its own presence changes. The policy digest that enters `inputDigest` is therefore the SHA-256 of the canonical JSON (sorted keys, no insignificant space) of the policy document without its `grants` member (`Policy.InputBinding`). Any other member still changes `inputDigest`. The record's `policyDigest` stays the digest of the file bytes (LC-086). |
| R-LC-080-unresolvable-executable | LC-080, `policy.checks` | `invalid.json` `executable-inside-the-project` | An executable of the policy that `ResolveExecutable` rejects (missing, inside the project, writable by group or others) is a policy-check failure: `refused`, `not_authorized`, no record, no call. `dependency_missing` stays for a launcher that resolved and cannot be started, and for a missing `executables.compose` (LC-352). |
| R-LC-049-unknown-state | LC-049, `identity.states` | none | A container whose state maps to `unknown` (paused, restarting, dead) is `unsupported_state` for stop, remove, rebuild and for an `up` of an existing container; the refusal is saved as a refused record under the lock. |
| R-LC-071-digest-order | LC-071 | J-LC-04 | `inputDigest` is computed, and a stale `--expected-input-digest` refused `input_changed`, before the first probe call, and the digest is computed before a definition refusal (decision D5): a refusal of the definition carries `inputDigest`, makes no child call, has `evidence` `[]`. |
| R-LC-357-source-field | LC-357 | none | The adapters carry the original `--project` text in `Request.SourceProject` (the CLI anchors `ProjectRoot` to the working directory first); `source-path:` evidence compares that text with the canonical root. |
| R-LC-202-cancel-event | LC-202, `logging.events` | none | `operation.cancelled` follows the error category `interrupted`, and `operation.timed_out` the category `timeout`, whatever the outcome (a partial result of a cancellation emits `operation.cancelled`). |
| R-LC-160-partial-after-effects | LC-015, LC-143, LC-160, LC-161 | `partialMatrix` | A failing step is `failed` only where the record holds no confirmed effect of the operation; otherwise `partial` with the lists of the record. A rebuild whose `up` fails after stop and remove keeps the `up` unknown. |
| R-LC-354-stop-gone | LC-104, LC-354, `partialMatrix` | `stop-exit1-gone` | `stop` exits non-zero and the container is gone: `partial`, `child_failed`, the stop stays unknown (decision D6). LC-354 "stopped or absent" governs reconciliation only. |
| R-LC-133-up-under-lock | LC-043, LC-133 | `s11` and J-LC-11 step 2 | For `up`, which names no container, the discovery under the lock decides and need not equal the one before it (decision D7): a container that is now running with a proven input is `no_change`. A request that names a container (stop, remove, rebuild) keeps the equality rule, and a different container carrying the labels is `identity_changed`. |
| R-LC-313-purge-again | LC-103, LC-313 | `s15` purge-again | Where the read before the lock found neither the primary container nor the volume, the lock is taken and only the discovery `ps` runs under it: no `volume inspect` (decision D3). LC-313 repeats the proofs only before a `volume rm`, in `purgeVolume`. |
| R-LC-350-all-ids | LC-350 | `s19` | `PreUpCheck` inspects every listed ID, then refuses with `ambiguous_environment` where one is unproven. |
| R-LC-208-build-image | LC-208, `output.humanContains` | none | The human `build` output lists `data.images`: the image ID, its state and its names. |
| R-LC-147-diagnostic-last | LC-147, `output.attach.diagnostic` | none | The CLI closes the logger, which flushes the log events, and only then writes the `aibox: <code>: <message>` line, so that it is the last line of standard error. |
| R-LC-335-top-level-merge | LC-334, LC-335, LC-074, LC-076 | none | Verification round 1, P-B1. The top-level `volumes`, `secrets` and `configs` of every Compose file of the definition (and of the file of an extended service) are looked up together, whichever file declares the service. Where several files define a name the stricter reading applies (a `driver_opts` or non-local driver, `file` or `environment` in any of them). A reference with no definition in any file (a named volume, a secret, a config) is `unsupported_definition`, never `not_inspected` or ordinary. |
| R-LC-335-external-volume | LC-335 | none | The contract is silent on `external: true`. An external named volume can name any volume of the engine, for example the home volume of another environment, so it is classified like a disguised volume: `named_volume_mount:sensitive`. To be settled in v2. |
| R-LC-070-policy-binding-jcs | LC-070, LC-084 (v2 decision B1) | none | Refines R-LC-070-policy-binding. The policy digest in `inputDigest` is the SHA-256 of the RFC 8785 (JCS) bytes of the policy as parsed, without `grants`: keys sorted by UTF-16 code units, strings escaped only for `"`, `\` and the control characters below U+0020 (short forms `\b \f \n \r \t`, else `\u00xx` in lower case; U+2028, U+2029, `<`, `>`, `&` and U+007F raw), numbers in ES6 form (`policyjcs.go`). A policy with invalid UTF-8, a repeated member name (at any depth) or member names that differ only in case is invalid (`not_authorized`, no record). Absent optional members stay absent. The test vector is `TestPolicyBindingIsJCS`; the v2 fixture vector replaces it when it lands. |
| R-LC-335-home-volume-protection | LC-335, LC-076 (v2 decision B3) | none | A Compose top-level volume with a `name:` is `named_volume_mount:sensitive`, like `external`. A native `mounts` source or a Compose volume source of the form of a home volume name (`^aibox-home-[0-9a-v]{52}$`) that is not the environment's own computed `HomeVolumeName` is `named_volume_mount:sensitive`; the template `aibox-home-${devcontainerId}` is the own volume. **Narrowed from `aibox-home-*`:** the v1 fixtures use `aibox-home-lc`, which no environment can compute, and the frozen goldens classify it `ordinary`; only a well-formed name can be the home volume of another environment (and the only form that a purge acts on). The owner can widen it when the v2 fixtures replace `aibox-home-lc`. |
| R-LC-080-resolved-parents | LC-080, OPC-083 | none | The ownership and mode walk over the parents of the policy starts at the symbolic-link-resolved directory, so a link cannot hide a writable real ancestor. |
| R-LC-107-replay-before-approval | LC-107, LC-084, `approval.order` | none | For build and up the saved result is returned before the approval step (R-LC-107-replay-before-probe). No effect is applied, no lock is taken, and `inspect_operation` gives the same data without a grant (LC-088); request IDs are not secrets. A caller can learn that a request ID exists (`request_id_reused` against `not_authorized`). To be settled in v2: authorize first, or scope request IDs per requester. |
| R-LC-007-one-configuration | LC-007, LC-073, OPC-110 | none | Only `.devcontainer/devcontainer.json` can be selected, as `--config` or `configPath` (another confined file is `invalid_input`), and there is no fallback to `.devcontainer.json`. This is safe and consistent with LC-073; LC-007 allows more. To be settled in v2. |
| R-LC-357-differs | LC-357, J-LC-09 step 8 | none | Decision D12: "differs" means that the `--project` text, joined to the working directory (`Request.SourceBase`) with only `.` elements removed, is not the canonical root. `--project .` adds no evidence; `./sub/..` adds `source-path:./sub/..`. `..` and symbolic links are not resolved. |
| R-LC-107-replay-before-probe | LC-107, J-LC-12 step 3 | none | For a request that names no container (build, up) the saved result of a terminal record is returned right after the digest binding and before the first probe call, so a replay makes no child call. A request that names a container, and a record that is not terminal, still replay after the probe (observation, lock). The saved result is returned before the approval step. |
| R-LC-182-target-of-partial | LC-182, `r13` | `s11` | A cancelled or partial result whose confirmed effects include `up` of a container names that container as `target.resourceId`. |
| R-LC-335-parse-refusal-digest | LC-332, D5 | `r38` | A Compose parse refusal (`name: ${X}`) carries `inputDigest` over the input set known without the analysis: the native inputs and the declared Compose files that exist inside the root. It makes no child call and has `evidence` `[]`. |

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

## WP4: documentation, the offline gate and this note

Files: `docs-site/content/docs/lifecycle/` (six pages with the anchors of
`docs.sections`), `scripts/spec/check-lifecycle-docs.mjs` (J-LC-26: pages,
anchors, `docs.mustMention`, the example commands against `docs.examples`, and
the statements on purge, host hooks, the Compose purge and ID-bound approval),
`scripts/verify-v1-08.sh`. The spec puts the fake `devcontainer` and runtime
executables in the test track (`fakes`: "the fakes are not part of aibox"), so
the product ships none. The seams for them are product behaviour: the runtime
and Dev Container CLI executables come only from `executables` of the operator
policy (`ResolveExecutable`), and the Compose executable from
`executables.compose`.

## Dependencies

| Module | Version | Purpose | Review |
|---|---|---|---|
| `go.yaml.in/yaml/v3` | v3.0.4 (`go.sum` pins it) | `composeyaml.go` parses the Compose files into a node tree, so that aibox can classify them without running Compose (LC-334 to LC-336): the node API gives duplicate-key detection, tags, anchors and merge keys, which the standard library cannot offer and which a local YAML parser would reimplement with more risk. | Licensed MIT and Apache-2.0 (the maintained fork of `gopkg.in/yaml.v3`, same code). No dependency beyond a test-only `gopkg.in/check.v1`, so no transitive weight in the binary. Pure Go, no cgo (static build). Input is bounded before parsing (size, nesting and alias limits in `composeyaml.go`), tags other than the core schema are refused and nothing is executed. Reviewed against the supply-chain standard (`.standards/security-and-software-supply-chain.md`, dependency policy); advisories are re-checked at every upgrade. |

## Inventory and trace

**J** is a black-box journey of `journeys.md`; **C** is a component test in the
package named. Offline journeys run in the test track with fake executables;
host journeys (J-LC-25 and above, marked host) run on the host track.

| Requirements | Delivered by | Verification |
|---|---|---|
| LC-001 to LC-018 (operations, commands, selectors, delegation, environment) | WP1 `definition.go`, `policy.go`; WP2 `runtime.go`; WP3a `service.go`; WP3b `cmd/aibox/lifecycle.go`, `internal/mcpserver/operator.go` | J-LC-01 to J-LC-05, J-LC-19, J-LC-23. C: `internal/lifecycle`, `cmd/aibox` |
| LC-040 to LC-049 (native stop and remove, exact identity) | WP2 `identity.go` | J-LC-06 to J-LC-08. C: `identity_test.go` |
| LC-070 to LC-076 (input binding, classification, refused kinds, host hooks) | WP1 `definition.go`, `composeanalyze.go`; WP3a `service.go` | J-LC-04, J-LC-10. C: `definition_test.go` |
| LC-080 to LC-088 (policy, CLI confirmation, MCP grant, approval path) | WP1 `policy.go`; WP3a `approval.go`; WP3b flags and confirmer | J-LC-09, J-LC-10, J-LC-12, J-LC-24 |
| LC-100 to LC-109 (lock, record, replay, idempotence) | WP2 `mutation.go`, `journal.go`; WP3a `mutate.go` | J-LC-11, J-LC-13. C: `journal_test.go`, `mutation_test.go` |
| LC-120 to LC-122, LC-164, LC-165 (reconciliation, partial failure, recovery state) | WP2 `journal.go` (`Reconcile`); WP3a `effects.go`, `ops_read.go` | J-LC-13, J-LC-16, J-LC-24 |
| LC-130 to LC-148 (operation semantics, `status`, `operation status`, `attach`) | WP3a `ops_build_up.go`, `ops_stop_remove.go`, `ops_rebuild.go`, `ops_read.go`, `attach.go` | J-LC-14 to J-LC-23 |
| LC-160 to LC-165, LC-180 to LC-184 (failures, cancellation, time limits) | WP3a `effects.go`, `errors.go`; WP2 `runtime.go` | J-LC-15, J-LC-16, J-LC-20 |
| LC-190 to LC-205 (output, logging, evidence channels) | WP3a `views.go`, `events.go`; WP3b output through `contract.Result` | J-LC-17, J-LC-18 |
| LC-206 to LC-219, LC-240 to LC-244 (exit codes, errors, MCP tools) | WP3a `errors.go`; WP3b `operator.go`, `lifeflags.go` | J-LC-19, J-LC-38 |
| LC-260 to LC-269 (disposable environments, host harness, offline fakes) | Test and host tracks (`scripts/verify-v1-08-host.py`, `tests/acceptance/v1-08`); the product honours the seams of WP4 | J-LC-25 to J-LC-34, J-LC-40; offline J-LC-03 |
| LC-280 to LC-283 (credentials, secrets, no authority in the container) | WP2 `runtime.go` (closed child environment, fixed argv); WP4 pages (LC-282) | J-LC-18, J-LC-26, J-LC-39 |
| LC-300, LC-301 (documentation) | WP4 pages and `check-lifecycle-docs.mjs` | J-LC-26. Gate: the check against the built site |
| LC-310 to LC-319 (purge of the home volume) | WP3a `purge.go`, `ops_stop_remove.go`; WP3b `--purge-home` and the typed confirmation | J-LC-27, J-LC-41 |
| LC-330 to LC-358 (Compose environments, `attach --harness`) | WP1 `compose.go`, `composeyaml.go`, `composeanalyze.go`; WP2 `identity.go`; WP3a `ops_*.go`, `attach.go` | J-LC-28 to J-LC-30, J-LC-42 |

## Logbook

| Date | Entry |
|---|---|
| 2026-12-05 | Implementation track, WP1 to WP4 (`claude-sonnet-5-5`, Anthropic) on `feat/v1-08-impl`: definition and Compose classifier, runtime adapter and identity, write-ahead record and reconciliation, the application core, the CLI and the operator MCP context, the lifecycle documentation and `scripts/verify-v1-08.sh`. The offline gate runs in `localhost/aibox-docs-build:go1.27.0`; the acceptance tests, the host run and verification are separate tracks. Open for the integration owner: the reading R-LC-335-env-auth-name (fixture `compose`). |
| 2026-12-05 | Integration run 1 triage applied (`claude-sonnet-5-5`, Anthropic): product defects P1 to P11 and the decisions D1 (policy digest without `grants`, a spec defect for environment-lifecycle@v2), D3, D5, D6, D7 and D8 as readings above; unit tests in `internal/lifecycle/integration1_test.go`, `internal/output` and `cmd/aibox`. D7(a) (a container with the labels at revalidation is `identity_changed`) already held in the product for every timing that the unit tests reproduce; the `no_change` seen in the run came from the harness swap (T2), not from a product path. |
| 2026-12-05 | Integration run 2 product fixes P12 to P15 (`claude-sonnet-5-5`): replay before the probe, source-path comparison (D12), target of a partial `up`, digest on a Compose parse refusal. D10 needs no product change. |
| 2026-12-05 | Integration (owner `claude-opus-5-5`): tracks merged on `feat/v1-08-environment-lifecycle`; offline journeys run as uid 65534 (`setpriv`) in the gate image. Run 1 at `c94e88be`: 5 of 29 journeys, 145 failed checks in 34 root causes (11 product, 16 test, 7 spec conflicts); decisions D1–D9 (D1: the policy digest inside `inputDigest` excludes `grants`, otherwise no MCP grant can match; spec defect for environment-lifecycle@v2). Run 2 at `a040f39f`: 19 of 29, 17 checks (P12–P15, T18–T24); decisions D10–D12. Run 3 at `e4c693c1`: 28 of 29 (T25). Run 4 at `71f55dbc`: gate passed; **29 of 29** V1-08, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 54, 202, 44; aibox SHA-256 `1550ccdc…`. Evidence: [`evidence/v1/V1-08-71f55dbc/`](../evidence/v1/V1-08-71f55dbc/). |
| 2026-12-06 | Verification round 1 product fixes (`claude-sonnet-5-5`): top-level Compose members merged across files (P-B1), external volumes, resolved policy parents, the dependency record and three readings. |
| 2026-12-06 | Verification round 1 (sage): **ready after fixes**. Fixed: P-B1 (Compose top-level `volumes`/`secrets`/`configs` merged across files, stricter wins; unresolved references refused), T-B1..T-B7 and the T-N items (exact `retainedData`, `unexpected.log`, C2 read allowlist, Compose crash and retry, digest cases), H-B1..H-B10 and H-N1..H-N9 in the host harness. The owner decided environment-lifecycle@v2 now. Integration runs 5 to 7 (decisions D13, D14; T25 to T28). Run 7 at `c2a54acc`: gate passed; **29 of 29** V1-08, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 97, 202, 44; aibox SHA-256 `bae12f98…`. Evidence: [`evidence/v1/V1-08-c2a54acc/`](../evidence/v1/V1-08-c2a54acc/). |
| 2026-12-06 | environment-lifecycle@v2 product decisions B1 (JCS policy binding) and B3 (home-volume protection) implemented; B2 and F-N3 confirmed as already holding (`TestStatusOfARefusedDefinitionIsRefused`). |
