# V1-08 build, start, stop and remove exact environments

V1-08 implements the frozen specification `environment-lifecycle@v2`
([`spec/environment-lifecycle/v2/`](../specs/environment-lifecycle/v2/)), which
corrects the defects that the first implementation found in
`environment-lifecycle@v1` (see `spec/environment-lifecycle/v2/CHANGES.md`).
Implementation pull requests carry `Spec: environment-lifecycle@v2` and never
change `spec/`. Other sections of this note are added by the other work
packages of the implementation track.

## 2026-12-09 Implementation readings

Where the frozen requirement text is silent or leaves a choice, the product
makes a reading. v2 carries the former deviations of the fixtures and goldens
in the specification itself, so the tests compare every golden unchanged
(`internal/lifecycle/definition_test.go`, `golden_test.go` keep no deviation
map). The readings that v2 made obsolete are removed; the rest read the
requirements that v2 left unchanged.

| Reading | Requirement | Fixture | Decision |
|---|---|---|---|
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
| R-LC-080-unresolvable-executable | LC-080, `policy.checks` | `invalid.json` `executable-inside-the-project` | An executable of the policy that `ResolveExecutable` rejects (missing, inside the project, writable by group or others) is a policy-check failure: `refused`, `not_authorized`, no record, no call. `dependency_missing` stays for a launcher that resolved and cannot be started, and for a missing `executables.compose` (LC-352). |
| R-LC-049-unknown-state | LC-049, `identity.states` | none | A container whose state maps to `unknown` (paused, restarting, dead) is `unsupported_state` for stop, remove, rebuild and for an `up` of an existing container; the refusal is saved as a refused record under the lock. |
| R-LC-357-source-field | LC-357 | none | The adapters carry the original `--project` text in `Request.SourceProject` (the CLI anchors `ProjectRoot` to the working directory first); `source-path:` evidence compares that text with the canonical root. |
| R-LC-202-cancel-event | LC-202, `logging.events` | none | `operation.cancelled` follows the error category `interrupted`, and `operation.timed_out` the category `timeout`, whatever the outcome (a partial result of a cancellation emits `operation.cancelled`). |
| R-LC-160-partial-after-effects | LC-015, LC-143, LC-160, LC-161 | `partialMatrix` | A failing step is `failed` only where the record holds no confirmed effect of the operation; otherwise `partial` with the lists of the record. A rebuild whose `up` fails after stop and remove keeps the `up` unknown. |
| R-LC-350-all-ids | LC-350 | `s19` | `PreUpCheck` inspects every listed ID, then refuses with `ambiguous_environment` where one is unproven. |
| R-LC-208-build-image | LC-208, `output.humanContains` | none | The human `build` output lists `data.images`: the image ID, its state and its names. |
| R-LC-147-diagnostic-last | LC-147, `output.attach.diagnostic` | none | The CLI closes the logger, which flushes the log events, and only then writes the `aibox: <code>: <message>` line, so that it is the last line of standard error. |
| R-LC-080-resolved-parents | LC-080, OPC-083 | none | The ownership and mode walk over the parents of the policy starts at the symbolic-link-resolved directory, so a link cannot hide a writable real ancestor. |
| R-LC-182-target-of-partial | LC-182, `r13` | `s11` | A cancelled or partial result whose confirmed effects include `up` of a container names that container as `target.resourceId`. |

## 2026-12-09 WP2: runtime adapter, identity, record and lock (API for the operations layer)

Files: `runtime.go` (fixed argv, closed child environment, probes, native
effects, `build`/`up`), `identity.go` (inspect parsing, `Probe`, `Discover`,
`PreUpCheck`, `Recheck`), `journal.go` (write-ahead record, `Reconcile`,
replay, record queries), `mutation.go` (lock, `BeginMutation`, N-b). A failure
that a step reports to the flow is a `*refusal` (read it with `RefusalFor`);
a record that cannot be saved is a `*SaveError`.

## 2026-12-09 WP3a: the application core (API for the CLI and the MCP adapter)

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

## 2026-12-09 WP3b: the CLI and MCP adapters

Files: `cmd/aibox/lifeflags.go` (the lifecycle flag table, `extraFlags`, kept
apart from the settings-and-logging `flagTable` that a drift test compares),
`cmd/aibox/lifecycle.go` (configuration from the settings, request mapping,
`attach`, the typed confirmation), `internal/mcpserver/operator.go` (the seven
operator tools and their closed schemas). The adapters hold no lifecycle logic:
they parse, map to `lifecycle.Request` and print the `contract.Result`.
The `Confirmer` is set only where stdin and stderr are terminals; MCP never
sets it. `host.seams` replaces the runner, the executable resolution and the
record store in tests.

## 2026-12-09 WP4: documentation, the offline gate and this note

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

## 2026-12-09 Dependencies

| Module | Version | Purpose | Review |
|---|---|---|---|
| `go.yaml.in/yaml/v3` | v3.0.4 (`go.sum` pins it) | `composeyaml.go` parses the Compose files into a node tree, so that aibox can classify them without running Compose (LC-334 to LC-336): the node API gives duplicate-key detection, tags, anchors and merge keys, which the standard library cannot offer and which a local YAML parser would reimplement with more risk. | Licensed MIT and Apache-2.0 (the maintained fork of `gopkg.in/yaml.v3`, same code). No dependency beyond a test-only `gopkg.in/check.v1`, so no transitive weight in the binary. Pure Go, no cgo (static build). Input is bounded before parsing (size, nesting and alias limits in `composeyaml.go`), tags other than the core schema are refused and nothing is executed. Reviewed against the supply-chain standard (`.standards/software-supply-chain.md`, dependency policy); advisories are re-checked at every upgrade. |

## 2026-12-09 Inventory and trace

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

## 2026-12-09 Logbook

| Date | Entry |
|---|---|
| 2026-12-05 | Implementation track, WP1 to WP4 (`claude-sonnet-5-5`, Anthropic) on `feat/v1-08-impl`: definition and Compose classifier, runtime adapter and identity, write-ahead record and reconciliation, the application core, the CLI and the operator MCP context, the lifecycle documentation and `scripts/verify-v1-08.sh`. The offline gate runs in `localhost/aibox-docs-build:go1.27.0`; the acceptance tests, the host run and verification are separate tracks. Open for the integration owner: the reading R-LC-335-env-auth-name (fixture `compose`). |
| 2026-12-05 | Integration run 1 triage applied (`claude-sonnet-5-5`, Anthropic): product defects P1 to P11 and the decisions D1 (policy digest without `grants`, a spec defect for environment-lifecycle@v2), D3, D5, D6, D7 and D8 as readings above; unit tests in `internal/lifecycle/integration1_test.go`, `internal/output` and `cmd/aibox`. D7(a) (a container with the labels at revalidation is `identity_changed`) already held in the product for every timing that the unit tests reproduce; the `no_change` seen in the run came from the harness swap (T2), not from a product path. |
| 2026-12-05 | Integration run 2 product fixes P12 to P15 (`claude-sonnet-5-5`): replay before the probe, source-path comparison (D12), target of a partial `up`, digest on a Compose parse refusal. D10 needs no product change. |
| 2026-12-05 | Integration (owner `claude-opus-5-5`): tracks merged on `feat/v1-08-environment-lifecycle`; offline journeys run as uid 65534 (`setpriv`) in the gate image. Run 1 at `c94e88be`: 5 of 29 journeys, 145 failed checks in 34 root causes (11 product, 16 test, 7 spec conflicts); decisions D1–D9 (D1: the policy digest inside `inputDigest` excludes `grants`, otherwise no MCP grant can match; spec defect for environment-lifecycle@v2). Run 2 at `a040f39f`: 19 of 29, 17 checks (P12–P15, T18–T24); decisions D10–D12. Run 3 at `e4c693c1`: 28 of 29 (T25). Run 4 at `71f55dbc`: gate passed; **29 of 29** V1-08, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 54, 202, 44; aibox SHA-256 `1550ccdc…`. Evidence: [`evidence/v1/V1-08-71f55dbc/`](../../evidence/v1/V1-08-71f55dbc/). |
| 2026-12-06 | Verification round 1 product fixes (`claude-sonnet-5-5`): top-level Compose members merged across files (P-B1), external volumes, resolved policy parents, the dependency record and three readings. |
| 2026-12-06 | Verification round 1 (sage): **ready after fixes**. Fixed: P-B1 (Compose top-level `volumes`/`secrets`/`configs` merged across files, stricter wins; unresolved references refused), T-B1..T-B7 and the T-N items (exact `retainedData`, `unexpected.log`, C2 read allowlist, Compose crash and retry, digest cases), H-B1..H-B10 and H-N1..H-N9 in the host harness. The owner decided environment-lifecycle@v2 now. Integration runs 5 to 7 (decisions D13, D14; T25 to T28). Run 7 at `c2a54acc`: gate passed; **29 of 29** V1-08, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 97, 202, 44; aibox SHA-256 `bae12f98…`. Evidence: [`evidence/v1/V1-08-c2a54acc/`](../../evidence/v1/V1-08-c2a54acc/). |
| 2026-12-06 | environment-lifecycle@v2 product decisions B1 (JCS policy binding) and B3 (home-volume protection) implemented; B2 and F-N3 confirmed as already holding (`TestStatusOfARefusedDefinitionIsRefused`). |
| 2026-12-06 | Verification round 2 (sage): **ready after fixes**. HB2-1 (J-LC-42 decoy against the step-6 `up`) and HB2-2..HB2-8 fixed in the host harness; `postgres:17` index digest checked against Docker Hub by the integration owner. environment-lifecycle@v2 frozen (#540, `9711e7ff`, tag `spec/environment-lifecycle/v2`) after two sage spec review rounds; the product implements EL-1..EL-11 (JCS policy binding digest, exact policy member names, lone-surrogate and invalid-UTF-8 refusal, Compose `name:` and foreign home volumes sensitive in every volume source). Product and tests moved to v2; every v1 deviation shim removed, remaining test deviations listed in the tests' READINGS (J-LC-42 decoy, fixture image pins). Run 8 at `99bf19b0` green on v1; run 9 on v2: 26 of 29 (T29 `dependency_incompatible` outcome, T30 J-LC-27/28 lost in migration). Run 10 at `0ca5ee2d`: gate passed; **29 of 29** V1-08, **6 of 6** V1-07, **41 of 41** V1-06 offline journeys; harness unit tests 104; host `--selftest` passed; aibox SHA-256 `1cec476c…`. Evidence: [`evidence/v1/V1-08-0ca5ee2d/`](../../evidence/v1/V1-08-0ca5ee2d/). |
| 2026-12-06 | First host smoke run (owner, OrbStack debian-13-amd64, `79ac47ff`, J-LC-30): P1–P4, P6, P9 held on the real engine; P5 failed on a harness defect (`--docker-path` after the `exec` command, which CLI 0.89.0 passes to the command), P8 failed with no diagnostics recorded. Harness fix `2cd336b7`: CLI options before the command; pinned buildx 0.39.1 (SHA-256 checked against the official `checksums.txt` by the integration owner) in the run's own `HOME/.docker/cli-plugins` for Compose 5.8.1; `host-diagnostics.jsonl` written always. Run 11 at `535cc4b8`: gate passed; **29 of 29** offline journeys; harness unit tests 118; `--selftest` passed. Product unchanged since run 10. |
| 2026-12-06 | Second host smoke run (owner, `555a6777`, J-LC-30 only): **11 of 11** checks passed on the real engine with pinned buildx 0.39.1, including P5 (`devcontainer exec`) and P8 (Compose up). The harness refused to write evidence, because P4 removes the probe container by hand and its home volume was not in the ledger. Harness fix `322afe8d`: the probe container's volumes are ledgered before P4. Diagnostics: [`evidence/v1/V1-08-smoke2-555a6777/`](../../evidence/v1/V1-08-smoke2-555a6777/). |
| 2026-12-08 | The V1-09 host run reuses J-LC-38 and found a harness fault there: W2's CLI build reused the image that W1's MCP build had made from the identical definition, so `changedResources` differed. Fix `3a0f3229`: each parity workspace gets its own image label. In the same V1-09 runs, J-OI-34 (which drives J-LC-38's granted calls) passed the other 25 checks on the real engine. |
| 2026-12-09 | **Owner decision:** the full V1-08 host run (J-LC-30 to J-LC-42) is skipped. The phase merges on offline integration run 11 (29 of 29), smoke run 2 and the V1-09 host runs. The fixes `322afe8d` and `3a0f3229` have not run on a host. The next V1-08 host run must cover J-LC-30 to J-LC-42 in full. |

## 2026-12-31 Names of the override files of the pinned CLI

The first host run on linux/amd64 (Docker 29.10.2, Dev Container CLI 0.89.0)
showed that `stop`, a second `up` and `remove` of a Compose environment with a
sidecar ended with `ambiguous_environment`. The CLI adds a random UUID to the
name of its `containerFeatures` override file; LC-351 of
`environment-lifecycle@v5` allowed digits only. The code is corrected with a
test in `af76def1`, the contract in `environment-lifecycle@v6`. The fake
scenarios had used an invented name, so no offline test could find this;
`s17-compose-two-services.json` now holds the real form.
