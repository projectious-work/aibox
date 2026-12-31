# Readings of environment-lifecycle@v1 and v2 by the V1-08 tests track

The tests read `docs/specs/environment-lifecycle/v2` (frozen 2026-12-06, tag `spec/environment-lifecycle/v2`). Entries below that name v1 fixtures or deviations are history; the last section, "Migration to environment-lifecycle@v2", says which of them v2 carries and which still apply.

Each entry names the requirement (or journey step), the reading and the reason. Where two parts of the
frozen spec disagree, the integration owner's decision applies: the requirement text wins over a fixture
or golden. A reading that a product track may dispute is marked DISPUTABLE.

## Decisions of the integration owner (fixture against requirement text)

| Requirement | Fixture | Decision applied in the tests |
|---|---|---|
| LC-075 and LC-332 | `fixtures/definitions/compose-parent-bind` has a duplicate `volumes:` key under `app` | Real Compose rejects duplicate keys, so `status`/`build` expect `unsupported_definition` (exit 4, no child call), not the golden's two entries and `not_authorized` (J-LC-29, `override_expected`). |
| LC-075 | `compose-host-hook` expects `hostHooks: []` | The hook must be listed in `declared.hostHooks` (J-LC-29). |
| LC-141 | `results/r03`, `r06`, `r08` `retainedData` | Which results list `image:` entries follows LC-141; `retainedData` is removed from golden comparisons (`scenarios.canon_golden`). |
| LC-145, LC-332 | `results/r29` unsorted `inputFiles`, empty `configuration` | The requirements win: `inputFiles` is compared sorted and `configuration` is not compared; J-LC-24 asserts the sorted order itself. |
| LC-075 | scenario s22 expects probe calls before a refusal | Definition-file refusals happen before any call: `expectCalls` of s22 is read as empty (`scenarios.compare_step`). |
| LC-332 | classification order in `definitions/expected.json` is inconsistent | Classification lists are compared sorted (service, then kind, then target). |
| LC-332, credential-transfer@v2 | `definitions/compose`: `compose.local.yaml` sets `POSTGRES_HOST_AUTH_METHOD`, which matches the `AUTH` name rule | `db/container_env:sensitive` is classified; `build` without `--yes` or a grant is `not_authorized` (exit 3, no child call); with `--yes` and the digest it succeeds. |
| LC-075 | `compose-workspace-bind` has the same duplicate `volumes:` key as `compose-parent-bind` | Refused with `unsupported_definition`. |
| LC-332 | `compose-merge-key`: `aibox-home-lc` is only a top-level volume and `app` does not mount it | The classification is empty; no `app/named_volume_mount` entry is expected. |
| LC-332 | Refused-always goldens (`compose-sensitive`, `-privileged`, `-host-network`, `-devices`, `-host-hook`) list only the refusing entry | The golden is compared as a subset of the full classification. |
| LC-332 | Status classification lists | Each distinct `<svc>/<kind>:<class>` string appears once; lists are compared as sets (`compose-env-secret` has one `container_env:sensitive`). |

## Readings of mine

1. **Placeholders.** `<ROOT>`, `<CONFIG>`, `<POLICY>`, `<DIGEST>`, `<RUNTIME>`, `<DEVCONTAINER>` in scenario files are replaced by the sandbox's canonical paths; the home volume of the golden is replaced by the volume computed for the sandbox root (LC-312(f)). Normalization of results (root to `/ROOT`, digest to zeros, `observedAt`) follows `results.normalization`.
2. **Digest source (J-LC-*).** The `inputDigest` a journey passes to `--expected-input-digest` is read from `aibox status` of the same sandbox (the digest is the product's to compute, LC-086). A product with no `status` fails every journey that needs a digest, with the reason.
3. **Crash points (J-LC-13, LC-109, LC-353).** Each crash point of `index.crashPoints` is realized as a kill of `aibox` triggered by a call of the fake: before the call, after the effect, or after the response. `after_validated` and `after_authorized` are indistinguishable from the outside (both are "before the first child call") and use the same trigger; `after_rm_confirmed_before_terminal` is racy (a delayed kill after the confirming `ps`) and is accepted when the record is already terminal. DISPUTABLE.
4. **Reconciled state.** A reconciled record becomes `failed` when it was `validated` or `authorized`, `partial` otherwise (J-LC-13). J-LC-07 and `partialMatrix` do not agree on `failed` versus `partial` in one row; the matrix is used.
5. **Replay (LC-106, LC-107).** `requestFingerprint` is recomputed as the SHA-256 of the canonical JSON of the normalized request (sorted keys, no white space, no `requestId`, defaults filled). The member set `schemaVersion, operation, projectRoot, configPath, expectedInputDigest, runtimeContext, frozenLockfile, noCache` is my reading of "normalized request"; a product that adds fields fails J-LC-12 step 2. DISPUTABLE.
6. **Lock file (LC-100 to LC-102).** The environment lock is `<state>/aibox/locks/<hex>.lock`; the hold in J-LC-11/13 takes an `flock` on that file and falls back to a held lock of the same name when the product derives the name differently (the name is `sha256(root NUL config NUL fingerprint)` as the spec states). A product that locks otherwise is reported as busy-test failure, not as an infrastructure error.
7. **Lock wait.** `AIBOX_EXECUTION__LOCK_WAIT_SECONDS` is set to shorten the default wait for `busy`; the name follows the settings-and-logging convention (`AIBOX_<SECTION>__<KEY>`).
8. **Cancellation (LC-181 to LC-183).** SIGTERM then SIGKILL after 5 s is only bounded (4 s to 17 s overall), not timed exactly, to tolerate CI noise.
9. **Compose project name.** Fixtures declare the project through a name derived at run time; the sandbox injects `name: lcproj` into `compose.yaml` of the scenarios s17 to s22 so the golden project name holds.
10. **Typed confirmation (LC-082).** The typed text is the first 12 characters of the container ID for a plain remove and the volume name for a purge; the prompt is recognized by a `:` on stderr. DISPUTABLE: the spec fixes the content of the summary but not the prompt's final character.
11. **Logging matrix (issue 530).** Each row of `requiredSinkMatrix` is driven by `AIBOX_LOGGING__LEVEL`, `AIBOX_LOGGING__REQUIRED` and `--log-file` pointing into a writable or non-writable directory. The file sink "absent" means no `--log-file`.
12. **Exit code of the unparseable call (J-LC-20 step 3).** Exit 2; an envelope, where written, is `invalid_request` without `target` and `inputDigest`.
13. **Offline subset of J-LC-26.** Step 4 (site build with the gate image) needs the image and is left to the integration owner's host phase. Pages are checked for level-2 headings with the anchors of `docs.sections`.
14. **Host harness flags.** Besides the flags of `hostHarness.flags` I added `--aibox PATH` (the binary under test), `--operator-is-human` (the evidence field `operatorIsHuman`, recorded only when a human passes it) and `--selftest-case` / `--emit-evidence` (selftest only).
15. **Selftest.** `--selftest` runs the harness machinery (proof-based cleanup with decoys and a swap, the recorder shim, the evidence writer) against a fake runtime; it never touches a real engine. The fake's `aibox` is recognized by `V108_FAKE_AIBOX=1`, which `clean_env` never forwards in a real run.
16. **By-aibox classification.** The recorder shim treats a call as made by `aibox` when `/proc/<ppid>/exe` is the aibox binary. Calls made by the Dev Container CLI (a node process) are recorded but are not "by aibox"; forbidden-call rules are applied to direct calls only.
17. **Evidence on failure.** `host-evidence.schema.json` fixes `aiboxForbiddenCalls`, `leftovers` and similar as constants 0, so a failing run cannot produce valid evidence: the harness writes no evidence file and prints the reasons (J-LC-25 step 5).
18. **Premises.** The host harness records P1 to P6 and P9 as observations of J-LC-30; P7 and P8 are recorded as `false`/`true` placeholders there because P7 comes from J-LC-31 and P8 needs the compose definition; the evidence `premises` array is filled by the integration owner from those observations. DISPUTABLE.
19. **Fingerprint of the host context.** `sha256("docker\n" + engineId + "\n")` with `engineId` from `docker info --format {{.ID}}`, as LC-046 states.
20. **Pinned host tools.** `host-tools.lock` holds Node and Docker Compose with the checksum `UNPINNED`; `run-host.sh` refuses to install an unpinned tool. I could not fetch the publishers' checksums offline and did not invent any.

## Not testable offline or as an ordinary user

- Policy file owned by another user (LC-072 variant): needs root.
- The 3600 s default timeout and `internal_error`: component tests; no input reaches them.
- The real 5 s SIGKILL timing: bounded only.
- `after_rm_confirmed_before_terminal`: racy.
- Host journeys J-LC-30 to J-LC-42 were written without access to a Docker engine and have run only through `--selftest` (J-LC-25) and syntax checks; the first real run may expose harness defects.

## Integration run 1: test fixes and owner decisions (triage T1 to T17, D1 to D9)

Test defects fixed (the product track fixes P1 to P11 in parallel):

| ID | Fix |
|---|---|
| T1 | `expectCalls` of a scenario hold substituted paths; they are now normalized with the same rules as the recorded calls (`Sandbox.norm_expected`). |
| T2 | `Sandbox.digest()` restores the fake engine's `state.json` (swap and fault counters) after its status probe, so the probe never consumes a trigger meant for the step. |
| T3 | The fake honours `applyEffect` for exit-0 faults (`applyEffect` defaults to true only for exit 0). |
| T4 | Four harness crashes: `matrix_rows` result unpacking (J-LC-16), a callable inside `*extra` (J-LC-20), `.decode()` on a `str` (J-LC-23, J-LC-27). |
| T5 | `recordedInputDigest` normalizes to `1111...`, `currentInputDigest` to `2222...` (golden r05). |
| T6 | A created container with no `containerId` on stdout gets the scenario's first container ID, else C1. |
| T7 | Signals are compared as `SIGTERM` and `SIGINT`. |
| T8 | Log files live under `<XDG_STATE_HOME>/aibox/logs` (LOG-014); an unwritable directory is a 0500 subdirectory of it. `logging.required` is set only through the user settings file in JSON (CFG-003, CFG-014), never through the environment or TOML. |
| T10 | `inspect_operation` over MCP carries no `runtimeContext`. |
| T11, D9 | Compose `build` and `up` calls (J-LC-22 step 8, J-LC-28 stopped start, s19 steps) carry `--yes --expected-input-digest`. For s19 the argv of the frozen scenario is extended; a documented deviation under the `compose` decision. |
| T12 | `mcp serve` without or with a relative `--policy`: the last stderr line holds `usage_error` (one event plus the bootstrap diagnostic are both allowed, LOG-006, OUT-007). |
| T13 | The host-hook grant has an `id` and the operation `build_environment`. |
| T14 | `compose_down_used` matches a Compose subcommand or executable, not a filter value that contains `compose`. |
| T15 | J-LC-08 step 3 resets the calls between the P1 and the P2 run. |
| T16 | J-LC-26 scans fenced and inline code only for command examples. |
| T17 | J-LC-21 step 4 expects completed effects `build`, `stop`, `remove` (the preflight build is a confirmed effect of the record). |

Owner decisions applied as expectations:

- **D1** The policy digest inside `inputDigest` excludes `grants`; the MCP grant journeys are unchanged and now expected to work.
- **D2** s02 and s10 expect an `image ls` after the failed build (LC-015, LC-161).
- **D3** s15 purge-again expects the under-lock discovery `ps` (LC-103). The extra under-lock `volume inspect` calls are not accepted; the golden call list has none, so they fail as a product defect. The position of the added `ps` (last call) is my reading; DISPUTABLE.
- **D4** `inputFiles` follow `inputSet.files` and LC-332 (including `.gitignore` and the Compose Dockerfile). They are compared exactly (`v108/inputset.py`): the expected list is computed from the definition on disk, relative to the root, sorted for native definitions and in LC-332 order for Compose, and the product's list must equal it (missing, extra and misordered entries are reported). The golden's own list is not used; J-LC-24 still asserts `.devcontainer/.gitignore` is listed. Reading for Compose: the configuration file comes first, then `dockerComposeFile` in order, `extends.file`, the two `.env` files, `env_file`, then per service with `build` its Dockerfile and context files, each file once at its first position. DISPUTABLE: where the configuration file sits in the Compose order, and whether context files already listed are repeated. The Compose reader is a small indentation parser that covers the fixtures. r29 classification is `db/named_volume_mount:ordinary`, `app/named_volume_mount:ordinary`, `db/container_env:sensitive`. Reads have empty `evidence`.
- **D5** A refused definition result keeps its `inputDigest` (golden r38) and has `evidence: []`.
- **D6** The `stop-exit1-gone` row expects `partial`, `child_failed`, stop unknown (`partialMatrix`); unchanged.
- **D7** J-LC-13 step 4 expects `identity_changed`; J-LC-11 step 2 expects `no_change`; unchanged.
- **D8** An absent container shows `imageId` and `names` from the proving record; r09 and r26 are compared as the goldens say; unchanged.

## Integration run 2: test fixes T18 to T24 and decisions D10 to D12

| ID | Fix |
|---|---|
| T18 / D10 | The digest is checked before the endpoint fingerprint (R-LC-071-digest-order), and the fingerprint is part of the digest (D1 removes only `grants`). J-LC-08 step 4 and J-LC-20 step 1 pass the current digest instead of zeros. J-LC-19 reads the digest after its policy edit, and its MCP grant document keeps the same edit (`grants_doc(..., base=edited)`). |
| T19 | The fake exits without saving again after it kills aibox, so the harness's insertion of C2 (J-LC-13 step 4) survives. Unit test `test_t19_...`. |
| T20 | `invalid_request` is the operation; the error code is `invalid_input` (CLI and MCP legs of J-LC-20 step 3). |
| T21 | The ps-omits-primary fault carries `applyEffect: false`, so the listing really is empty. J-LC-27 step 5 still fails against a product that purges anyway (`volume_not_proven` and no `rm`/`volume rm` are required). Unit tests assert the fault empties the listing and that a `volume rm` is flagged. No other read fault replaces output with exit 0. |
| T22 | The stopped-start variant (S17b) makes `up` start the container (`effect: start_container`, stdout carries C1) and the fake also starts the sidecar (`alsoStart`). Reading: a Compose `up` starts every member. |
| T23 / D11 | J-LC-28 step 8 uses a second container of the declared service `db`. An orphan (an undeclared service) that appears between the two discoveries is not `identity_changed` (LC-337, LC-346); a check asserts that. The journey's "third service" wording goes to environment-lifecycle@v2. |
| T24 | `inputset.parse_yaml` resolves anchors, aliases and `<<` merge keys, so `compose-merge-key` expects the Dockerfile that `app` gets through `<<: *base`. The environment has no YAML module; the parser covers block-style YAML only. |
| D12 | LC-357 "differs": the `--project` text joined to the working directory with only `.` elements removed is compared with the canonical root. No test change; J-LC-09 step 8 already matches. |

## Integration run 3: R-T25

- **R-T25 (J-LC-13 step 4).** The contract says C2 is not "stopped, removed or named in an effect", and the evidence counts "calls that name C2 as a target". Read-only calls (`inspect`, `ps`) may name C2. The check is now `safety.named_in_effect` (docker `stop`, `rm`, `volume rm`, and a devcontainer call with `--container-id`), and `callsNamingC2AsTarget` in the journey notes is counted the same way. A unit test shows reads pass and any effect on C2 fails.

## Verification round 1: offline test fixes (T-B1 to T-B7, T-N1 to T-N8, P-B1 cases)

| ID | Fix |
|---|---|
| T-B1 | `retainedData` is compared exactly (`canon_golden` no longer drops it). Only the `image:` entries that LC-141 adds for stop, remove and rebuild results are added to the golden (`apply_lc141`, from the `imageId` of `data.resources`); start results and no_change results keep the golden's list. Explicit checks: J-LC-07 step 4 (home volume listed, sorted, no duplicates), J-LC-27 step 1 (the purged volume is in `data.purged` and not in `retainedData`), J-LC-28 step 4 (network and volumes of the Compose project). |
| T-B2 | `Sandbox.reset_calls` keeps what it deletes (`all_unexpected`), and every journey ends with a check that no sandbox ever logged an unexpected argument vector (`Ctx.check_unexpected`). |
| T-B3 | `safety.named_in_effect` is an allowlist: only `inspect`, `ps`, `volume inspect`, `image inspect`/`ls`, `info`, `context inspect` and `version` may name the ID; anything else, including any devcontainer call, is an effect. |
| T-B4 | LC-348 and LC-355: `compose_crash_retry` (called from J-LC-13 step 6 and J-LC-28) kills aibox after `rm <APP>` on S17, adds a decoy of the same project and service under a new ID, retries `remove`, and requires effects only on the recorded sidecar that still exists, none naming the decoy, the decoy intact. |
| T-B5 | The D11 orphan variant requires `succeeded`, effects on exactly APP and DB, and only reads naming the orphan. |
| T-B6 | Compose classification coverage with valid copies generated in the sandbox: the duplicate `volumes:` keys of the parent-bind and workspace-bind fixtures are merged into one list (`_fix_duplicate_volumes`), then parent bind is `bind_mount:sensitive` and needs approval, workspace bind is `bind_mount:ordinary` and succeeds. The vacuous status check is replaced. |
| P-B1 cases | In a second Compose file: a top-level volume with `driver_opts` bind of `/`, and a secret `file:` outside the root. Both must be refused without approval and classified sensitive (or the status refused); a control with an ordinary volume in the second file succeeds without flags, which proves the check can tell them apart. |
| T-B7 | J-LC-29 step 3 runs all five digest-change cases (Compose file, override, `env_file`, `.env`, Dockerfile) plus the outside file, on a copy that gains an `env_file` and a `.devcontainer/.env`. |
| T-N1 | The alias bomb runs with the real digest and accepts only `unsupported_definition` or `invalid_input`; a 513-file context is added and must be refused without content. |
| T-N2 | J-LC-13 step 8 requires `replayed_result` and no effect. |
| T-N3 | The purge crash points allow at most one `volume rm`, of the computed home volume; the others allow none. |
| T-N4 | Removed or fixed: the empty-list membership test, the `shared` check (the contract names no such field; the check now requires `data.compose` and no mutating call), the `or True` on the child working directory, and the `and`/`or` precedence of the J-LC-28 compose check. |
| T-N5 | The input-set oracle merges Compose files in order (later value wins, `env_file` lists concatenate) and lists the lockfile of a Compose definition. It still proves which files are listed, not which are hashed (T-B7 covers hashing). |
| T-N6 | `safety.acted_outside` is now applied in J-LC-27 step 1 and J-LC-28. The mutation tests are still stand-in-product tests; they prove the check functions, and the journeys call them. |
| T-N7 | J-LC-24 requires a non-empty `data.configuration` (LC-145). The golden comparison still drops it because r29 has it empty (owner decision). |
| T-N8 | J-LC-27 step 10(c) checks the `policy_grant` authorization and grant ID, step 6 checks the volume is still present, and the J-LC-16 purge rows compare completed and unknown effects. Not done: the J-LC-09 step 7 "no prompt" check, and the J-LC-29 step 1 message naming file, service and key (the product track decides how the message names them; DISPUTABLE). |

Mutation tests added (`VerifyRound1Tests`): empty or unsorted `retainedData`; an unexpected call that `reset_calls` used to hide; `kill`, `start`, `restart`, `container rm`, `exec` and devcontainer calls on C2; effects on a decoy, an orphan or the absent primary; a sensitive construct built without approval; a digest that ignores `env_file` or `.env`, or changes for an outside file; the valid-copy generator for the duplicate-key fixtures; later-file-wins in the oracle.

## Host harness, verification round 1

Fixes of H-B1 to H-B10 and H-N1 to H-N9 of the independent verification report (`scripts/verify-v1-08-host.py`, `tests/acceptance/v1-08/run-host.sh`). Nothing here has run against a real engine; the unit tests (`unit/test_host_v1.py`) and `--selftest` cover the pure parts.

| ID | Fix |
|---|---|
| H-B1 | `run-host.sh` always installs the pinned Node of `host-tools.lock` and writes the launcher as `exec "<abs>/node" "<abs>/devcontainer.js" "$@"`. The harness refuses a launcher without an absolute `exec` target, runs `node --version` and `<launcher> --version` on the exact child environment aibox builds (`child_env`: `PATH=<runtime dir>:/usr/local/bin:/usr/bin:/bin`, `HOME`, `LANG=C.UTF-8`, a `unix://` `DOCKER_HOST`; `ChildEnvironment`, LC-018) and compares them with the lock and the CLI pin. Direct `devcontainer` calls of the journeys use the same environment. |
| H-B2 | `run-host.sh` builds `GOARCH=amd64 CGO_ENABLED=0 -trimpath` with the pinned Go 1.27.0 (same SHA-256 as V1-10, checked against go.dev/dl), or copies `--aibox PATH`; the binary must be an ELF x86-64 file (checked in the shell and in the harness). The evidence digest is the digest of that file; an absent binary is no longer recorded as zeros. |
| H-B3 | `Run.stop_and_remove` re-inspects by full ID, runs `docker stop` on a running, paused or restarting container, then `docker rm` without `-f`. The fake engine of `--selftest` now refuses `rm` of a running container; a test removes the stop and requires leftovers. |
| H-B4 | Decoys are tracked (`add_decoy`, `release_decoy`) and removed in their own phase after the proof (label run ID and the decoy label, tracked ID). The J-LC-41 canary and decoy volumes, the J-LC-42 Compose members (found by `com.docker.compose.project.working_dir` under a run workspace), their network and volumes (found by the project label, only for projects whose name starts with the run prefix), and the home volumes are tracked and removed. `inventoryRestored` compares the engine's containers, volumes and networks before the run and after the cleanup; resources present before the run are never removed (image, volume, network, container guards, H-N6). The recorder log is read before the run directory is removed (the old order made every `safety` count zero). |
| H-B5 | `premises` come from J-LC-30 and J-LC-31 observations; `decoysChanged` from comparing each decoy's state with its state at creation, after each journey and before the cleanup; `scan.matches` and `locationsScanned` from the J-LC-39 scan; `containerUid` from `id -u` through `devcontainer exec` or `aibox attach`, and absent (so the evidence is refused) if never observed; `unlabelledResourcesTouched` from the targets of aibox's `stop`, `rm` and `volume rm` calls against the decoys and the run's ledger; `effects` of each journey from the recorder log and the ledger; `devcontainerCliVersion` from `--version` and the archive digest from `--cli-archive`; engine version, architecture and rootless from `docker info`. |
| H-B6 | Observations are a `BoolObs`, which raises on a non-boolean; counts live in `scan`, `safety` and `cleanup`. `tally` builds `recorderCalls` keys from docker subcommand words only. `test_full_simulated_evidence_validates` builds the whole document through `build_evidence` and validates it. |
| H-B7 | J-LC-42 passes `executables.compose` (the pinned binary, also installed as the CLI plugin of the run's HOME so the probe `docker compose version --short` meets the pinned version), uses `--yes --expected-input-digest D` for the Compose fixture (v2), and implements steps 1 to 9: decoys of the same project and of another project, two `stop` and two `rm` calls by aibox, the same IDs after `up`, retained network and volumes, `purge_not_supported`, the same-named copy under `<work-dir>/aibox-v108-<id>-parent2/` refused `ambiguous_environment` with the first environment's IDs and start times unchanged, the sock fixture with and without `--yes`, and `include:`. The fixture image `postgres:17` is the spec's and stays a tag (H-N9 for fixtures is not fixable here). |
| H-B8 | The `slow-*` fixtures have only a `devcontainer.json`; the harness writes a Dockerfile on the pinned Debian digest (`RUN echo <runId> && sleep 30` for `slow-build`, so the layer is never cached). Step 4 is the specified one: a third `up` of a copy is killed with SIGKILL after the container runs, the record is checked as non-terminal, `operation status` must say `stale` true, and the next `up` must carry `interrupted_operation_reconciled`. Step 1 requires `cancelled`, exit 130 and a `cancelled` record. |
| H-B9 | `--log-file` of J-LC-39 is `$XDG_STATE_HOME/aibox/logs/j39.log` of the run's HOME (the directory is created 0700). |
| H-B10 | J-LC-38 drives `aibox mcp serve --context operator --policy P --requester host-agent` over stdio with a small JSON-RPC client; each step has its own policy file with a grant for the step's digest (and resource ID). `inspect_environment`, `build_environment`, `start_environment`, `inspect_environment`, `stop_environment` and `remove_environment` on W1 are compared with the CLI on W2 after normalization (paths, IDs, digests, names, request IDs, the home volume name and the actors are normalized; outcome, error, data and effects are not), and the engine state of both containers must agree. `build_environment` for a third copy without a grant must be `isError` with `not_authorized` and leave no mutating call in the recorder. |
| H-N1 | J-LC-31 lists images immediately before `aibox build`. |
| H-N2 | `--no-cache` is checked in the recorder (`--no-cache` on the docker build the pinned CLI makes, none for the plain rebuild); the sorted-`ls` marker check is replaced by a listing between `BEGIN-LS` and `END-LS` taken before the next marker is written; the refusal count is computed; J-LC-41 step 5 is implemented as two cases: a definition with the home mount `aibox-home-shared`, and a second environment that mounts the first one's home volume. DISPUTABLE: the spec's "record lists the home volume of the first" has no way to be created from outside, so the second environment's mount stands for it. |
| H-N3 | Every spawned aibox runs in its own process group; `reap` kills the group on timeout and after exit, and the run kills what is left before the cleanup. SIGTERM to the harness is turned into the same path as SIGINT. |
| H-N4 | The Docker configuration file's `currentContext` is read, besides `DOCKER_CONTEXT`; the engine must report `linux` and `x86_64` and a `unix://` context endpoint. |
| H-N5 | Node, Compose and the CLI are checked against `host-tools.lock` and the pins before any journey; `run-host.sh` never uses a host Node or Compose. READINGS 20 ("UNPINNED") is stale: the lock holds the SHA-256 of both downloads, which I compared with the publishers' files (nodejs.org SHASUMS256.txt for v20.19.5, the `.sha256` asset of Compose v5.8.1) and with go.dev/dl for Go 1.27.0. |
| H-N6, H-N7 | Images present before the run are never removed; the Compose ledger is by the working-directory label under the run's workspaces and by the project label of the run's prefix. |
| H-N8 | The recorder log is shared, but each journey reads from the index where it started (`J.log0`), so `--journey` subsets count only their own calls. |
| H-N9 | Decoys and harness containers use the Debian index digest of `examples/minimal` instead of `alpine:3.20`. |

Remaining or disputable:

- J-LC-34 decoy names ("named like the run's container") cannot equal the environment container's name, which the CLI generates at random; the decoys carry the run prefix and the labels of the spec.
- `containerUid` is the user of `devcontainer exec` or `aibox attach` (the remote user, 1000 for `examples/minimal`).
- `--keep` runs the cleanup of resources and keeps the run directory, so the evidence is refused (`runDirectoryRemoved` is a constant true in the schema).
- J-LC-40 steps 2 to 4 are evaluated after the cleanup (`finish_j40`); the evidence validity check is done on the evidence that includes the final J-LC-40 result.
- P8 and P9 are observations of J-LC-30; the evidence `premises` array holds P1 to P7 only, as its schema says.

## Run 5 fixes (T25, T26/D14, T27, D13)

- T25: the J-LC-16 effect lists substitute `<C2>` and `<NAME>` (the home volume) as well as `<C1>`.
- T26 / D14: a golden that omits the container image (r07, a no_change stop) gets `image:<id>` added under the exact `retainedData` comparison (`apply_lc141` now covers `no_change` as well as `succeeded`). Documented golden deviation, LC-141.
- T27: J-LC-13 step 8 calls `reset_calls()` before the lock-free replay, so only the replay's own calls are checked. The saved `partial`/`operation_cancelled` result with `replayed_result` is correct (LC-107, LC-120).
- D13: when scenario s17 is loaded, `Sandbox.s17_realistic_members` makes C1 and C2 mount `lcproj_aibox-home-lc` and `lcproj_dbdata` (instead of the native home volume) and attach to `lcproj_default` (instead of `bridge`). Documented deviation from the frozen s17, which cannot yield r30/r31; recorded for environment-lifecycle@v2. r30, r31 and J-LC-28 step 4 are compared exactly (LC-344).

## Run 6 fixes (T28, T25 completed)

- T28: `apply_lc141` adds `image:<id>` only for resources whose state is not `absent`. An absent container carries `imageId` from the proving record (D8) but a no-change remove removed nothing, so r09 and r26 keep `retainedData: []`. r07 (stop no-change of an existing stopped container) keeps its image (D14).
- T25 completed: the J-LC-16 full-row loop substituted `<NAME>` with `sb.home_volume` of whichever sandbox the earlier loop left in `sb` (the record-save sandbox), not of the row's own purge sandbox. It now uses the row's sandbox (`po.sb`) through `safety.sub_placeholders`, unit-tested on the purge-rm-exit0-present row.

### Host harness, verification round 2 (HB2-1 to HB2-8)

- **HB2-1 (reading for environment-lifecycle@v2).** The frozen J-LC-42 step 2 puts a decoy with the run's Compose project label next to the environment, and step 6 starts it again after step 5 removed both members. With no member left, the product correctly refuses `ambiguous_environment` (LC-350) because of the decoy. The harness removes the orphan decoy by full ID, with the run-ID and decoy-label proof, after steps 3 to 5 checked it and before step 6. The foreign-project decoy stays until the end. Step 6 requires the `up` to succeed and two members to run; a missing primary container raises and fails the journey loudly. Step 7 requires non-empty container sets. Every other `or "x"` placeholder for a missing container ID or digest is replaced by the same loud failure.
- **HB2-2** step 4 compares the set of running member IDs with the IDs of step 1. **HB2-3** the image of every container of the run is in the ledger; images absent before the run are removed by ID (also tags with the run prefix); the plan text says so. **HB2-4** the plan text and the docstring name the one `docker rm -f`: J-LC-34 step 3, on the run's own container C1. **HB2-5** the policy principal is `pwd.getpwuid(os.geteuid()).pw_name`. **HB2-7** every journey reads its own slice of the recorder log (`J.calls`).
- **HB2-6** The host binary is built with `-trimpath -buildvcs=false -ldflags "-s -w -buildid="`, unlike the gate's, so its digest is comparable to no gate digest. The evidence schema is closed and has no field for this; `tool-versions.txt` records the flags and this note is the dev-note text.
- **HB2-8** The harness pins `postgres:17` and the Compose Dockerfile's base in its own copy of the fixture (the spec's files keep the tags). Base: the Debian digest of `examples/minimal` (`a99cfc51...`). `postgres:17@sha256:97fb5337...f1a9` is the Docker Hub index digest read from registry-1.docker.io on 2026-12-06; the tag moves, so the owner verifies it. The copy fails loudly if the fixture no longer holds the expected lines.


## Migration to environment-lifecycle@v2

The offline suite, the host harness and their unit tests read `docs/specs/environment-lifecycle/v2`; the evidence `spec` constant is `environment-lifecycle@v2`. Everything the v2 text, fixtures and goldens now carry is compared as written.

Deviations dropped (v2 carries them):

| Was | Now |
|---|---|
| D2 (extra `image ls` after a failed build, s02, s10) and D3 (`ps` of purge-again, s15) | In the scenarios' `expectCalls`; the extra expected calls in `scenarios.py` are gone. |
| D9 (`--yes --expected-input-digest` added to the s19 argv) | In s19; `run_steps` no longer edits argv. J-LC-22 step 8 and the host J-LC-42 still pass the flags themselves, because the v2 `compose` definition needs approval (`db/container_env:sensitive`, J-LC-29 step 1). |
| D13 (`Sandbox.s17_realistic_members`) | s17 carries `lcproj_aibox-home-lc`, `lcproj_dbdata` and `lcproj_default`; the function is removed. |
| D14, T26, T28 (`apply_lc141`: `image:` added to goldens of stop, remove, rebuild; absent containers add none) | r06, r07, r17 carry the `image:` entry; r09 and r26 (container absent) need none. `retainedData` is compared exactly with no adjustment. |
| Duplicate-key copies of the bind fixtures (`_fix_duplicate_volumes`) and `override_expected` | v2 fixtures are valid single-key files and `expected.json` carries the classification, `not_authorized` for the parent bind and success for the workspace bind. J-LC-29 reads `expected.json` as it is. |
| r18, r29, r38 evidence forced to `[]`; r29 classification rewritten; `canon_golden` dropping `configuration` and `inputFiles` | v2 goldens carry `evidence: []`, the three-entry classification, the configuration entry and `inputFiles` (the `inputFiles` of a result are still also checked against the LC-332 oracle). `classification` is compared in order (compose.classification.order: by service, entries without a service first, then kind; each distinct entry once) and checked for duplicates. |
| s22 expected calls cleared | s22 `expectCalls` is `[]` in v2. |

Taken in: J-LC-04 counts (12 non-Compose definitions, 11 refused before a child, checked as numbers); J-LC-09 step 1 runs all 20 entries of `policy/invalid.json` (19 refused `not_authorized`, `podman-kind-accepted-by-schema` refused with its own `expect`, `dependency_incompatible`) and checks the count; J-LC-10 step 4 checks the `inputDigest` is unchanged by adding a grant (EL-1); the new fixtures `foreign-home-*`, `compose-volume-*` and `compose-secret-*` come in through `expected.json` (J-LC-04 and J-LC-29); refused Compose definitions have status `refused` `unsupported_definition` (exit 4) and no classification; `compose-host-hook` lists `initializeCommand`. A unit test checks the `binding-digest.vector.json` fixture against an independent JCS serialization and SHA-256 (the product's digest is not recomputable from outside; the vector is the contract text for it).

Deviations that remain, and why v2 still requires each:

- **HB2-1, J-LC-42 step 2 versus step 6.** v2 did not change J-LC-42 or LC-350. The step-2 decoy (same project label, service `old`) has no member beside it once steps 3 to 5 removed both members, so LC-350 requires `ambiguous_environment` for step 6. The harness removes that decoy by full ID, with the run-ID proof, before step 6. v2 reads consistently with this: the decoy is an orphan (LC-337) only while a member exists.
- **Host fixture pins (HB2-8).** The harness replaces `postgres:17` and `debian:trixie-slim` in its own copy of the Compose fixture; the v2 fixture still holds the bare tags (checked: the lines are unchanged).
- **T-B2 .. T-N8, T11 (J-LC-22 step 8 flags), T19..T25** are harness-side checks, not spec deviations; they stand.
- **D1, D4 (input-set oracle), D10, D11, D12** are spec text in v2 (EL-1, EL-3, EL-4, EL-11) and apply as written.

### Host harness, first real-engine run (OrbStack smoke run at 79ac47ff, J-LC-30)

P1, P2, P3, P4, P6 and P9 passed; P5, P8 and "container UID observed" failed, and the harness had recorded no stderr or exit code.

- **Diagnostics.** `host-diagnostics.jsonl` sits next to the evidence (outside the closed schema), is created at the start of the run and flushed per record, so it exists when the evidence is refused or the run aborts (an `abort` record carries the error and traceback; the last line printed is `diagnostics: <path> (<n> records)`). Records: `start`, `toolFacts` (Docker client, Compose and buildx versions seen through the shim), `command` (every `aibox` and direct `devcontainer` call and the docker probes of P4, P6 and P9: journey, what it feeds, argv, cwd, exit code, duration, the last 8 KiB of stdout and stderr), `checkFailed` (the commands that fed the failed check, or the last eight commands run when none were named), `p8State`, `journeyCrashed`, `cleanupStepFailed` (step, resource type, full ID, the stop, rm or image rm results), `cleanupRefused` (with the reason), `inventoryNotRestored` (every resource that exists and did not before, with type, full ID, labels, state and whether the run's ledger knew it; resources that disappeared; the failed steps), `leftovers`, `end`. Redaction is the evidence's canary rule: the whole text is scanned and a canary is replaced by `[canary redacted]` before the tail is cut, and the finished line is scanned again. Nothing else is redacted: output of the engine and the tools is written as it is, under the run directory's owner and mode.
- **P5 (cause found in the CLI source).** The harness appended `--docker-path <shim>` after the command: `devcontainer exec ... --container-id ID bash --docker-path /…/docker`. CLI 0.89.0 parses `exec` with yargs `halt-at-non-option` (`dist/spec-node/devContainersSpecCLI.js` line 668: `i=t[0]==="exec"&&t[1]!=="--help"` and `"halt-at-non-option":i`, command registered as `exec <cmd> [args..]`), so everything after `bash` belongs to the command: bash was started with `--docker-path` as an option and failed. The spec's own argument vector (`interfaces.json` `delegation.devcontainer.exec`) has `--docker-path` before `--container-id` and `bash` last. `devcontainer_argv` now puts the CLI options right after the subcommand. Non-TTY stdin is supported: `YQ` (line 674) sets `pty` only when stdin and stdout are TTYs or `--log-format json`, and `kd` (line 235) pipes stdin into `docker exec -i` (`KN`, line 251, always `-i`, `-t` only with a pty); `--container-id` wins over `--workspace-folder` and `--config` in the lookup (`dg`, line 488). So the premise holds for the CLI; the failure was the harness's argument order. The archive digest is the pin (`49c7d71d…`). The product's `attach` vector follows the spec, so it is not affected. A unit test pins the three source strings in the vendored archive.
- **P8 (analysis, cause not yet shown).** The CLI chooses the Compose command in `lg` (line 467): it runs `<docker-path> compose version --short` first and uses `<docker-path> compose …` when that works; `--docker-compose-path` (default `docker-compose`) is used only when the plugin probe fails. With the harness the probe goes through the shim to the real docker, which finds the pinned binary as the plugin in the run's own `HOME/.docker/cli-plugins` (version checked in `prepare`), so Compose 5.8.1 is the one used and `--docker-compose-path` is not. Compose 5.8.1 builds through buildx: bake has been the default builder since Compose 2.37.0 (GitHub release notes of v2.37.0: "`bake` is now used as the default images builder … opt-out `COMPOSE_BAKE=false`"), and the binary carries the guard string `compose build requires buildx %s or later` (strings of the pinned binary, SHA-256 `cf271339…`); the minimum version is a constant not recoverable from the binary or the release notes, so whether Debian's buildx 0.13.1 is too old is **not proven**. Compose 5.5.0 vendors buildx 0.36.1, so 0.13.1 is three years older than anything this Compose was built with. The smallest pinned fix is implemented: the official buildx v0.39.1 release binary (the latest stable at 2026-12-06), SHA-256 from the release's `checksums.txt`, in `host-tools.lock`, installed by `run-host.sh` into `<output>/tools` and by the harness as `docker-buildx` in the run's `HOME/.docker/cli-plugins`, which Docker searches before the system plugin directories (so no system file changes and no `config.json`). This is the same mechanism as the Compose plugin and replaces the `cliPluginsExtraDirs` entry that was proposed: the run's HOME is its own, so the default per-user plugin directory is already extra to the system. The harness checks `docker buildx version` through the shim against the lock. Whether this fixes P8 is for the next run: on failure `host-diagnostics.jsonl` holds the CLI's stderr, the Compose and buildx versions and the labels Compose created (`p8State`).
- **inventoryRestored.** A plausible cause in the smoke run: a failed Compose `up` can leave `<project>_default` (and volumes) with no container, so the project was never learned by `sweep`. `gather_compose` now also lists Compose-labelled networks and volumes and adopts those whose project name starts with the run prefix (the run ID is part of the directory name, so the proof is as strong as for containers). If that is not the cause the `inventoryNotRestored` record names what was left.

## R-OI-REG: MCP registries after operator-interface@v1 (V1-09)
J-LC-10 step 1 compared the operator and local tool lists with environment-lifecycle@v2's own lists. operator-interface@v1
(frozen later, V1-09) adds `get_guide`, `get_template` and `read_logs` to those registries and freezes them in
`docs/specs/operator-interface/v1/fixtures/registry/*.json`. Step 1 now compares with those fixtures and still requires the seven
environment-lifecycle@v2 operator tools and no lifecycle tool in the local context.

## First full host run (2026-12-31, linux/amd64, Docker 29.10.2 with the containerd image store)

- **LC-351, real product defect.** The pinned CLI 0.89.0 names its second Compose override `docker-compose.devcontainer.containerFeatures-<ms>-<uuid>.yml`. LC-351 (`interfaces.json` `config_files`, versions 1 to 5) allows digits only, so every sidecar failed the rule, was counted as shared (LC-338) and `stop`, a second `up` and `remove` of a Compose environment with a sidecar ended with `ambiguous_environment`. The product now accepts the UUID after the time, for this file only. The frozen text still holds the narrower pattern; a new version of the specification has to correct it.
- **J-LC-32, "the built image still exists".** `up` builds again and moves the tag; the containerd image store then drops the untagged image of the first `build` with no call of aibox. The premise is now the image list directly before `remove`: the image of the removed container and every other image must exist after it.
- **J-LC-39, mounts.** The workspaces are named `<run dir>-<name>`, so a substring test for the run directory matched the workspace itself. Paths are now compared by components.
- **J-LC-41 step 5.** (a) The purge of `aibox-home-shared` by its own name is `failed` with `invalid_input`: the closed request schema of LC-318 rejects the name before the proofs of LC-312 (`volume_not_proven` for the exact home name of that environment is still required). (b) `up` with the home volume of another environment needs the approval of LC-073; the harness now gives it.
- **Leftover home volumes.** `remove` keeps the home volume. The harness had recorded it only in some journeys, so the inventory after the run differed. It now records the volumes of every container that it proves its own.
