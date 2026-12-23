# Environment lifecycle: acceptance journeys

Normative. `interfaces.json` prevails over this file. Journeys come in two
kinds:

- **Offline** journeys run in the gate image from a clean checkout with the
  built `aibox` executable, without a container engine. They use fake
  `devcontainer` and runtime executables written by the test track from the
  `fakes` protocol and the scenarios of `fixtures/scenarios`; a fake that
  receives an argument vector that is not in the scenario records it in
  `unexpected.log`, and the journey fails (LC-269).
- **Host** journeys run on a disposable `linux/amd64` Docker host with the
  pinned Dev Container CLI, driven by `scripts/verify-v1-08-host.py`
  (implementation, not part of this version). The harness writes evidence
  that holds only booleans, digests, counts, versions and fixed identifiers
  (`schemas/host-evidence.schema.json`). A human confirms that the host is
  disposable; the harness never confirms for itself.

## Common setup (offline)

- `P` is a copy of `examples/minimal` in a new temporary directory, canonical.
- `POL` is a copy of `fixtures/policy/operator-policy.valid.json` written with
  mode 0600 outside `P`, with `principal` the effective user, `allowedRoots`
  the temporary parent, `executables` the launchers of the fakes, and the
  context `fake` with the fingerprint of the scenario's engine. A journey that
  needs grants uses `operator-policy.grants.json` with its paths and digests
  replaced.
- Unless a step says otherwise a CLI call is `aibox <command> --project P
  --runtime-context fake --policy POL --format json --log-format jsonl
  --request-id <ID>`; `calls.log` and `unexpected.log` are those of the fakes
  (`fakes`). Results are compared after the normalization of
  `results.normalization`.
- Each journey starts from fresh state and store directories (`XDG_STATE_HOME`
  and `XDG_CONFIG_HOME` set to temporary directories) and a fresh HOME.
- "Mutating call" means a call of `delegation.runtime.argv.stop`, `rm`, `pause`,
  `unpause`, `delegation.devcontainer.argv.build`, `up` or `exec`;
  `read-configuration` is not one.
- An *attack case* is an entry of `fixtures/attacks.json`: both sides run with
  this setup, the string `engine` naming a state of
  `fixtures/engine-states.json`. The attack side ends with `code` and, where
  `code` is a refusal before an effect, with no mutating call; the twin runs
  through, needing only the confirmation that its classification calls for or LC-368
  (`null` `code`: the attack side runs through and `note` says what is checked).

## Common setup (host)

- Every journey uses a copy of an example in `<work-dir>/aibox-v108-<runId>-<name>`
  outside HOME, a fresh HOME, a policy file in the run directory, and the
  recorder shim of `hostHarness.recorder` as the policy's runtime executable.
  Every resource of the run is identified as `hostHarness` defines, and the
  run ends with the cleanup of `hostHarness.cleanup`.
- Canaries are generated per run and written to no file of the checkout.
- The harness refuses to start under the conditions of
  `hostHarness.refusals`; it stops at the first safety failure and still runs
  the cleanup.

## Journeys

### J-LC-01: The upstream gap is real

**Kind:** offline. **Verifies:** LC-030, LC-033.

**Setup:** Gate image with Node. No Docker. The pin is not changed by this journey.

1. **Do:** Extract `tools/vendor/devcontainer-cli-0.89.0.tgz` into an empty directory and compute its SHA-256.  
   **Expect:** The digest equals `delegation.devcontainer.archiveSha256`.
2. **Do:** Run `node package/devcontainer.js --version`.  
   **Expect:** The output, trimmed, is `0.89.0`.
3. **Do:** Run `node package/devcontainer.js --help` and read the list under `Commands:`.  
   **Expect:** The names are exactly `delegation`-listed `gapProof.commands` (ten names), in any order, and no other; no command named `volume`, `compose` or `down` exists.
4. **Do:** Run `node package/devcontainer.js <name>` for each of `gapProof.unknown` (which includes `volume`, the CLI has no command that removes a volume).  
   **Expect:** Each exits 1 and prints `Unknown argument: <name>`.
5. **Do:** Run `up --help`, `build --help`, `exec --help`.  
   **Expect:** `up --help` lists `--remove-existing-container` with the text `Removes the dev container if it already exists.`, `--id-label`, `--frozen-lockfile` and `--build-no-cache`, and no `--container-id`; `build --help` lists `--no-cache` and `--frozen-lockfile`; `exec --help` lists `--container-id`.
6. **Do:** Check that `delegation.devcontainer.neverPassed` contains `--remove-existing-container`, that no vector of `delegation.devcontainer.argv` other than `readConfiguration` contains a member of `neverPassed`, and that `readConfiguration` contains of them exactly `--id-label`, `--include-merged-configuration` and `[--override-config <pinned config>]`.  
   **Expect:** Both hold.

**Evidence:** Booleans: archive digest matches, version matches, command list equal, nine unknown names rejected, five option checks; counts: 10 commands, 9 rejections.

### J-LC-02: The contract is coherent

**Kind:** offline. **Verifies:** LC-302, LC-318.

**Setup:** Gate image.

1. **Do:** Run `node scripts/spec/validate.mjs` and `scripts/spec/validate-contracts.py`.  
   **Expect:** Both exit 0. The second validates `schemas/*.schema.json` as Draft 2020-12, every fixture of `fixtures/INDEX.json` (valid ones accepted, `fixtures/results/invalid` rejected), the scenario files against `fake-scenario.schema.json`, the record fixtures against `operation-record.schema.json`, the policy fixtures against `operator-policy.schema.json`, and the host evidence example against `host-evidence.schema.json`.
2. **Do:** Compare `interfaces.json` `errors.codes` with the `error.code` enum of `schemas/operation-result.schema.json`, and each code's category, retryable and nextAction with the schema's rules.  
   **Expect:** They agree, code by code.
3. **Do:** Compare `interfaces.json` `cli.commands` operations and `mcp.tools` with the request union of `operation-core@v1`.  
   **Expect:** Every tool input member exists in the union branch; no member is added.
4. **Do:** Compute the devcontainerId of `fixtures/devcontainer-id/golden.json` (SHA-256 of the sorted-key JSON of the two id labels, base 32, padded to 52) for each case.  
   **Expect:** Each equals the golden value; the home volume name of every fixture equals `aibox-home-` plus the value for `/ROOT`.
5. **Do:** Check that every requirement ID of `requirements.md` names a journey that exists and that every journey names only requirements that exist.  
   **Expect:** Both hold; each requirement is verified by a journey or states a component test.
6. **Do:** Check each row of `interfaces.json` `parity` against `ledger/v0-parity/commands.json` and `command-arguments.json`.  
   **Expect:** Each `row` exists there, and each listed requirement exists.

**Evidence:** Counts of schemas, fixtures valid and invalid, scenarios, requirements and journeys; no value.

### J-LC-03: Build delegates and reports an inspected image identity

**Kind:** offline. **Verifies:** LC-010, LC-011, LC-014, LC-015, LC-017, LC-018, LC-048, LC-130, LC-131, LC-269.
**Scenarios:** `fixtures/scenarios/s01-build-success.json`, `fixtures/scenarios/s02-build-child-failure.json`.

1. **Do:** Write the policy (`fixtures/policy/operator-policy.valid.json` with the fake launchers). Run `aibox build --project P --runtime-context fake --policy POL --format json --log-format jsonl --request-id lc03-a` against scenario S01.  
   **Expect:** stdout is one line that parses as one envelope valid against the result schema: operation `build_environment`, outcome `succeeded`, `data.images` with one item `{kind image, id <S01 image ID>, role artifact, state built, owned false, names, architecture amd64, os linux}`, `changedResources` `[image:<ID>]`, `evidence` `[operation-record:lc03-a]`, `target` with `scope` `operator`, `runtimeContext` `fake` and no `resourceId`, an `inputDigest`. Exit 0.
2. **Do:** Read `calls.log` of the fakes.  
   **Expect:** The argument vectors are, in order: `<devcontainer> --version`; runtime `context inspect ...`; runtime `info ...`; discover (empty), discover (empty, under the lock); the list of running containers; runtime `image ls ...`; `<devcontainer> build --workspace-folder <P> --config <P>/.devcontainer/devcontainer.json --docker-path <runtime> --frozen-lockfile` with working directory `<P>`; runtime `image inspect <name>` for each name of `imageName`. `unexpected.log` is empty. No argument of `neverPassed` appears. The environment names of the build call are `HOME`, `LANG`, `PATH` and nothing else (LC-018).
3. **Do:** Run again with `--no-cache --no-frozen-lockfile` and a new request ID.  
   **Expect:** The build argument vector is `... --docker-path <runtime> --no-cache`, without `--frozen-lockfile`.
4. **Do:** Run scenario S02 (the fake `build` exits 1 and prints `{"outcome":"error",...}`).  
   **Expect:** Outcome `failed`, error `child_failed` (category `child_failure`, retryable false, next action `inspect_operation`), exit 5, no `data`; stderr holds `child.finished` with `fields.exitCode` `1`; no image is reported as success; the record is `failed` with empty effect lists.
5. **Do:** Make the fake `build` print an `imageName` that lists two tags of one image.  
   **Expect:** One item in `data.images` with both names sorted in `names`.

**Evidence:** Booleans per check, counts of calls (9 for step 1) and of items; image IDs only as equality results.

### J-LC-04: Input binding, guards and classification

**Kind:** offline. **Verifies:** LC-016, LC-070, LC-071, LC-072, LC-073, LC-074, LC-075, LC-076, LC-103.

**Setup:** Fake runtime; definitions from `fixtures/definitions`; the table `expected.json` gives name, command, flags, outcome, code and exit.

1. **Do:** For each definition of `fixtures/definitions/expected.json` whose name does not start with `compose`, run `aibox status` and `aibox build` with `--yes --expected-input-digest <D from status>` where the table says so.  
   **Expect:** Each result has the outcome, code and exit that the table states:  `runtime-socket`, `privileged`, `host-namespace`, `broad-bind` refused `sensitive_request_refused` (exit 3) even with `--yes`; `host-hook` accepted by `build`, which runs no hook; `features-nolock` refused `lockfile_missing` (exit 2) and, with `--no-frozen-lockfile`, accepted with the warning `features_not_inspected`; `credential-file-bind-home`, `foreign-home-volume`, `foreign-home-runargs-volume`, `foreign-home-runargs-mount` and `foreign-home-workspace-mount` refused `not_authorized` without `--yes` and accepted with it; a definition runs with the `environment` of its row, where `<hostDir>` is a directory outside the root and `<hostDir>/credential` a file that the harness writes there; `credential-file-bind` and `credential-file-bind-unset` refused `unsupported_definition` (exit 4, LC-389) with a message that names `EXAMPLE_CREDENTIAL_FILE` and not its value, the variable set or not, because it is not passed on and the source is empty; `minimal` accepted. In every refusal `calls.log` shows no `build` or `up` call, and for the four sensitive kinds and `lockfile_missing` no call at all. `--allow-host-hooks` fails with `usage_error`.
2. **Do:** Use a `host-hook` definition whose `initializeCommand` is `./scripts/init.sh` (the script would create the file `pwn`); run `build`, then `up --no-input`, then `rebuild --no-input`.  
   **Expect:** `build` succeeds and `pwn` does not exist; `up` and `rebuild` are `refused` `not_authorized` with no delegated call; the same for a Compose definition. The approved run is J-LC-54.
3. **Do:** Run `aibox status` for `host-hook`.  
   **Expect:** `data.declared.hostHooks` is `["initializeCommand"]`, `composeBased` false, `classification` lists `host_hook:sensitive`.
4. **Do:** Compute the digest D of `minimal`, change one byte of `.devcontainer/Dockerfile`, compute again; then change a file outside the declared set (`README` in the root, or a subdirectory file of the build context).  
   **Expect:** The digest changes for the first change and does not change for the second.
5. **Do:** Run `aibox build --expected-input-digest <old D>` after the byte change.  
   **Expect:** Outcome `refused`, error `input_changed`, exit 2, no call in `calls.log`, no record file.
6. **Do:** Change the Dockerfile between the pre-lock digest and the lock (the fake `devcontainer --version` rewrites it).  
   **Expect:** Outcome `refused`, `input_changed`, exit 2; the record is `refused`, no `build` call.
7. **Do:** Create 513 regular files in the build context, a file over 32 MiB, and a symbolic link to a file outside the root.  
   **Expect:** Each yields `invalid_input` (exit 2), and no message contains a file content.
8. **Do:** Compare `data.declared.classification` of `status` with the `credentialDelivery` of `aibox inspect --context local --effective-config` for the same file.  
   **Expect:** The same kinds and classes, except for the foreign home volumes of `inputSet.foreignHome` (`foreign-home-volume`, `foreign-home-runargs-volume`, `foreign-home-runargs-mount`, `foreign-home-workspace-mount`).

**Evidence:** Counts of definitions checked (12, the non-Compose rows; J-LC-29 takes the `compose` rows), refused-before-child (10), and booleans for digest changes; digests as equality results.

### J-LC-05: Start: create, no change, restart, rebuild required

**Kind:** offline. **Verifies:** LC-010, LC-011, LC-014, LC-132, LC-133, LC-134, LC-135, LC-136.
**Scenarios:** `fixtures/scenarios/s03-up-create.json`, `fixtures/scenarios/s04-up-running-no-change.json`.

1. **Do:** Run `aibox up` against S03 (no container).  
   **Expect:** Outcome `succeeded`; `data.resources` holds the container (kind container, role primary, state running, owned true, `imageId`) and its image; `data.retainedData` lists the container's home volume as `volume:<name>`; `target.resourceId` is the container ID; `changedResources` is `[container:<ID>]`. Calls after the probes: discover (empty), discover (empty, under the lock), the list of running containers, `devcontainer read-configuration` (vector `readConfiguration`), `devcontainer up --workspace-folder <P> --config <C> --docker-path <runtime> --mount-workspace-git-root false --frozen-lockfile`, discover, inspect `<C1>`. Record state `succeeded` with the input digest.
2. **Do:** Run `aibox up` again with a new request ID (S04).  
   **Expect:** Outcome `no_change`, exit 0, no `up` call, no warning.
3. **Do:** Delete the record of step 1 from the store and run again.  
   **Expect:** Outcome `no_change` with the warning `input_binding_unproven`.
4. **Do:** Change the Dockerfile and run again.  
   **Expect:** Outcome `rebuild_required`, no error, exit 6, `data.rebuild` `{reason input_changed_since_create, recordedInputDigest <old>, currentInputDigest <new>}`, no `up` call, `changedResources` `[]`.
5. **Do:** Stop the container in the fake (state exited), restore the Dockerfile and run `aibox up`.  
   **Expect:** An `up` call; the same container ID, running; outcome `succeeded`.
6. **Do:** Stop it again, change the Dockerfile, run `aibox up`.  
   **Expect:** An `up` call; the container is running; outcome `rebuild_required`; `changedResources` `[container:<ID>]`.

**Evidence:** Booleans per outcome; counts of `up` calls (1, 0, 0, 0, 1, 1).

### J-LC-06: Stop: exact, idempotent, never a substitute

**Kind:** offline. **Verifies:** LC-031, LC-043, LC-049, LC-137, LC-140.
**Scenarios:** `fixtures/scenarios/s05-stop-running-and-again.json`.

1. **Do:** Run `aibox stop --resource-id <C1> --expected-input-digest <D>` against S05 (C1 running).  
   **Expect:** Outcome `succeeded`, `data.previousState` `running`, the container `stopped`, `retainedData` as in S05. Calls after the probes: discover, inspect `<C1>`, then (after the lock) discover, inspect `<C1>`, `stop --time 10 <C1>`, inspect `<C1>`.
2. **Do:** Run it again with a new request ID.  
   **Expect:** Outcome `no_change`, `previousState` `stopped`, no `stop` call.
3. **Do:** Use `--resource-id` with a name, a 12-character prefix, an upper-case ID and a 63-digit ID.  
   **Expect:** Each fails with `invalid_input`, exit 2, no runtime call.
4. **Do:** Use a well-formed ID that discovery does not return.  
   **Expect:** Outcome `refused`, `identity_changed`, exit 3, no `stop` call, and `calls.log` holds no `stop` for any ID.
5. **Do:** Make the fake report the container's `devcontainer.local_folder` label as another path.  
   **Expect:** Outcome `refused`, `identity_changed`; no `stop` call.
6. **Do:** Make the container `paused`.  
   **Expect:** Outcome `refused`, `unsupported_state`, exit 2.
7. **Do:** Make the fake `stop` exit 0 but leave the container running, then exit 1 and leave it running.  
   **Expect:** Outcome `partial` with `postcondition_failed`, and outcome `failed` with `child_failed`.

**Evidence:** Counts of `stop` calls per step (1, 0, 0, 0, 0, 0, 1, 1); booleans for outcomes and codes.

### J-LC-07: Remove: exact, retaining, idempotent only with proof

**Kind:** offline. **Verifies:** LC-031, LC-138, LC-139, LC-141, LC-311.
**Scenarios:** `fixtures/scenarios/s06-remove-running-and-again.json`, `fixtures/scenarios/s12-retained-data.json`.

1. **Do:** Run `aibox remove --resource-id <C1> --expected-input-digest <D> --yes` against S06 (C1 running).  
   **Expect:** Outcome `succeeded`, `previousState` `running`. The native calls are exactly `stop --time 10 <C1>`, inspect `<C1>`, `rm <C1>`, then `ps -a --no-trunc --filter id=<C1> --format {{.ID}}`. No `rm` argument starts with `-`. `data.resources` shows the container `absent`.
2. **Do:** Run the same command with a new request ID.  
   **Expect:** Outcome `no_change`, `previousState` `absent`, no native call except reads.
3. **Do:** Delete the record of step 1, then run it again.  
   **Expect:** Outcome `refused`, `identity_changed`, exit 3.
4. **Do:** Against S12 (stopped container with a named volume, a bind source, an anonymous volume, two networks `bridge` and `custom-net`), run remove.  
   **Expect:** No `stop` call. `retainedData` equals the sorted list `bind:<source>`, `image:<id>`, `network:custom-net`, `volume:<named>`, `volume:<anonymous>` and contains no `network:bridge`. The calls contain no `volume`, `network`, `image rm` or `-v` argument; the fake's volumes, networks and images are unchanged.
5. **Do:** Add to the fake an unlabelled container with the same name and a container of another project with the same name; remove.  
   **Expect:** Neither ID appears in `calls.log`.
6. **Do:** With C1 already stopped (`exited`), make `rm` exit 1 with the container intact; then, with C1 running, make `rm` exit 0 with the container intact.  
   **Expect:** The first: outcome `failed` `child_failed` (no effect confirmed, `partialMatrix` `rm-exit1-intact`). The second: outcome `partial` `postcondition_failed`, with `container:<C1> stop` completed and `container:<C1> remove` unknown (`rm-exit0-present`). With C1 running, `rm` exit 1 is `partial` `child_failed` as well, because the stop was confirmed (LC-161).

**Evidence:** Counts of calls by subcommand; booleans for absent forbidden arguments and unchanged fake resources.

### J-LC-08: Exact identity, decoys, contexts

**Kind:** offline. **Verifies:** LC-006, LC-008, LC-040, LC-041, LC-042, LC-043, LC-044, LC-045, LC-046, LC-048, LC-103.
**Scenarios:** `fixtures/scenarios/s07-identity-swap.json`, `fixtures/scenarios/s08-ambiguous-and-decoys.json`.

1. **Do:** Against S08 (two containers carry the project's labels), run `aibox status`, `aibox up`, `aibox stop --resource-id <C1>`.  
   **Expect:** `status`: state `ambiguous`, both containers listed with `owned` false, `candidateCount` 2. `up` and `stop`: outcome `refused`, `ambiguous_environment`, exit 2, no `up`, `stop` or `rm` call.
2. **Do:** Against a fake with one true container and decoys (same name, other `devcontainer.local_folder`; same name, no labels), run status, stop, remove.  
   **Expect:** `status` reports one candidate; the decoys' IDs never appear in `calls.log`.
3. **Do:** Create two project copies P1 and P2 with the same directory name in different parents, each with its own container.  
   **Expect:** Operations on P1 never name P2's container ID in `calls.log`, and the reverse.
4. **Do:** Run with `--runtime-context ctxA` while the fake engine's ID matches `ctxB`.  
   **Expect:** Outcome `refused`, `identity_changed`, exit 3, no mutating call.
5. **Do:** Run against S07 (the fake replaces C1 by C2, same name and labels, between the pre-lock and the under-lock discovery).  
   **Expect:** Outcome `refused`, `identity_changed`; no `stop` or `rm`; C2 is unchanged; the record of the request is `refused` (an under-lock refusal leaves a record, LC-103).
6. **Do:** Run against a variant that replaces C1 by C2 after the under-lock inspection and before `rm`.  
   **Expect:** `rm <C1>` is issued by ID and fails; outcome `partial` with `child_failed`; C2 is unchanged and never appears in an effect.
7. **Do:** Run `aibox stop` in the CLI without `--resource-id`.  
   **Expect:** The normalized request in the record holds the discovered ID; with two candidates the outcome is `ambiguous_environment`; with none, `identity_changed`.

**Evidence:** Counts: decoy IDs in calls (0), effects on other IDs (0); booleans for refusals.

### J-LC-09: CLI approval

**Kind:** offline. **Verifies:** LC-007, LC-008, LC-071, LC-073, LC-075, LC-076, LC-080, LC-081, LC-082, LC-083, LC-086, LC-087, LC-357.

**Setup:** Pseudo-terminal harness for the typed confirmation.

1. **Do:** Run `aibox up` with no policy file at the default path, then with each invalid policy of `fixtures/policy/invalid.json`.  
   **Expect:** Each: outcome `refused`, `not_authorized`, exit 3, no record, and the child fakes were never started (a `calls.log` that does not exist counts as empty). The cases are: absent, relative allowed root, unknown member, group-writable, owned by another user, inside the project, principal of another user, executable inside the project, root outside `allowedRoots`, operation missing from `operations`, unknown runtime context.
2. **Do:** Run `aibox up` with a policy that names two contexts and no `--runtime-context`.  
   **Expect:** `invalid_input`, exit 2, outcome `failed`.
3. **Do:** Run `build`, `up`, `stop` with no confirmation flag.  
   **Expect:** Each succeeds with `via` `cli_invocation` in `operation.authorized`.
4. **Do:** Run `aibox remove --resource-id <C1> --expected-input-digest <D>` with no terminal and no `--yes`.  
   **Expect:** `refused`, `not_authorized`, exit 3, no effect.
5. **Do:** Run `remove --yes` without `--resource-id`, and `remove --yes --resource-id` without the digest.  
   **Expect:** Each fails before the operation starts with the rejection reason `usage_error`, exit 2.
6. **Do:** Run `remove --yes --resource-id <C1> --expected-input-digest <D>`.  
   **Expect:** Success; the record holds `grantId` `cli-<requestId>` and `policyDigest` equal to the SHA-256 of the policy file; `operation.authorized` has `via` `cli_confirmation`.
7. **Do:** Run `remove` under a pseudo-terminal (stdin and stderr terminals). Type a wrong text, then run again and type the first 12 characters of the container ID.  
   **Expect:** stderr shows the summary members of `approval.summary`, with the full container ID and full input digest, before the prompt; the wrong text gives `not_authorized`; the right text succeeds. With `--no-input`, no prompt appears and the result is `not_authorized`.
8. **Do:** Run `aibox build --project ./sub/.. --config ./.devcontainer/../.devcontainer/devcontainer.json` and then `--project .`.  
   **Expect:** The first result's `evidence` holds `source-path:./sub/..` and `source-config:...` besides `operation-record:<id>`; the second holds neither; in both the recorder, the lock key and the record use only the canonical root.
9. **Do:** With a file `credential` in `HOME`, run `build` on the `credential-file-bind-home` definition without and with `--yes --expected-input-digest`; and with `--allow-host-hooks`.  
   **Expect:** `not_authorized`; success; `usage_error` (the flag does not exist).
10. **Do:** Under a pseudo-terminal run `up` on a `host-hook` definition; type a wrong text, then run again and type the first 12 hexadecimal digits of the input digest.  
   **Expect:** The summary shows the complete command and `hostHook.sentence` before the prompt; the wrong text gives `not_authorized` with no child call; the right text runs `up`.

**Evidence:** Counts: 20 invalid policies of `fixtures/policy/invalid.json` refused with zero child calls; booleans for approval paths; the policy digest as an equality result.

### J-LC-10: MCP registry and grants

**Kind:** offline. **Verifies:** LC-003, LC-004, LC-074, LC-075, LC-080, LC-081, LC-084, LC-085, LC-086, LC-087, LC-240, LC-241, LC-242, LC-243, LC-245, LC-318.

**Setup:** A test MCP client over stdio.

1. **Do:** Start `aibox mcp serve --context operator --policy POL --requester agent-1`, initialize, list tools.  
   **Expect:** The names are exactly the seven of `mcp.contexts.operator`; annotations equal `mcp.tools` (LC-242); no tool named `approve`, `grant`, `exec` or similar. With `--context local` the list is `[inspect_workspace]` and `inspect_workspace` still validates as in `operation-core@v1`.
2. **Do:** Start `mcp serve --context operator` without `--policy`, and with a relative path.  
   **Expect:** Exit 2, nothing on stdout, one diagnostic line on stderr with the rejection reason `usage_error`.
3. **Do:** Call `inspect_environment`; take `inputDigest` D. Call `build_environment` with D and a policy that has no grant.  
   **Expect:** `isError` true; outcome `refused`, `not_authorized`; no child call.
4. **Do:** Reload the server with a grant that matches everything (the grant names D, the `inputDigest` taken in step 3 before the grant was written); call `build_environment`.  
   **Expect:** `isError` false; the call's `inputDigest` is D (adding the grant did not change it; changing any other policy member, such as an `endpointFingerprint`, does); outcome `succeeded`; `operation.authorized` has `via` `policy_grant` and the grant ID; the record holds `grantId`.
5. **Do:** For each of requester, project root, configuration path, operation, runtime context, digest, resource ID (on `stop_environment`), change that one grant member; and set `expiresAt` in the past.  
   **Expect:** Each: `refused`, `not_authorized`; the expired grant: `approval_expired`. No child call.
6. **Do:** Use a `host_hook` definition and call `start_environment` with a grant without, then with, `allowHostHooks` true.  
   **Expect:** `not_authorized` with no child call; then `succeeded`. `build_environment` succeeds with either grant.
7. **Do:** Call a tool with an extra member `requester`, `policy`, `executable`, `env`, `actor`; call `remove_environment` with `acknowledgeDisruption` false.  
   **Expect:** Each is an SDK protocol error; no envelope, no effect. A container name as `resourceId` returns `invalid_input` (outcome `failed`).
8. **Do:** Edit the policy file on disk to add a grant while the server runs, and call again.  
   **Expect:** The call is still refused until the server restarts; the tool list is unchanged.
9. **Do:** Check stdout of the server during the session.  
   **Expect:** Only MCP protocol messages; events are on stderr as jsonl.

**Evidence:** Counts: tools listed (7 and 1), refusals with zero child calls (10); booleans for annotations.

### J-LC-11: Locking and concurrency

**Kind:** offline. **Verifies:** LC-100, LC-101, LC-102.
**Scenarios:** `fixtures/scenarios/s03-up-create.json`.

1. **Do:** Against a fake whose `up` takes 3 seconds, start `aibox up` (A1) and, after 0.5 seconds, `aibox up` with `AIBOX_EXECUTION__LOCK_WAIT_SECONDS=1` (A2) on the same project.  
   **Expect:** A2: outcome `refused`, `busy`, exit 5, `retryable` true, `evidence` holds `operation-record:<A1's request ID>`, no record of its own, stderr holds `lock.waiting`.
2. **Do:** Repeat with the default wait.  
   **Expect:** A2 waits, then returns `no_change` (the container is running) after A1 finished; `calls.log` shows exactly one `up`.
3. **Do:** Run `up` on two different projects at once.  
   **Expect:** The two `up` calls overlap in time (the fake logs start and end times), and both succeed.
4. **Do:** Run `aibox status` and `aibox operation status` while A1 holds the lock.  
   **Expect:** Both return at once; no lock file is created or waited on by them.
5. **Do:** After A1 ends, check the lock directory.  
   **Expect:** The lock file for the environment still exists with mode 0600 (OPC-064).

**Evidence:** Booleans for ordering and overlap; counts of `up` calls; lock file mode as a boolean.

### J-LC-12: Operation record, steps and replay

**Kind:** offline. **Verifies:** LC-086, LC-103, LC-104, LC-105, LC-106, LC-107, LC-108, LC-136, LC-204.
**Scenarios:** `fixtures/scenarios/s01-build-success.json`.

1. **Do:** Run `aibox build --request-id r1` with the fake taking a snapshot of the record directory when `devcontainer build` starts.  
   **Expect:** The snapshot holds `r1.json` in state `executing`, `lastConfirmedStep` `revalidated`, `unknownEffects` `[{image:unresolved, build, unknown}]`, `completedEffects` `[]`. The final record is `succeeded`, `lastConfirmedStep` `inspected`, `completedEffects` `[{image:<id>, build, confirmed}]`, `unknownEffects` `[]`, `result` equal to stdout, valid against `operation-record.schema.json`; the directory has mode 0700 and the file 0600.
2. **Do:** Compute `requestFingerprint` from the normalized request without `requestId`.  
   **Expect:** It equals the record's.
3. **Do:** Run the same command again with `--request-id r1`.  
   **Expect:** The same envelope with the warning `replayed_result` appended; no child call at all (not `--version`, `context inspect`, `info` or `ps`: the replay lookup precedes the probe, `approval.order`); no lock file touched; the record unchanged. `inspect_operation` returns the same data for `r1` without a grant.
4. **Do:** Run with `--request-id r1` and `--no-cache`; and with `r1` after a Dockerfile change.  
   **Expect:** `refused`, `request_id_reused`, exit 2.
5. **Do:** Make the operations directory read-only before the lock.  
   **Expect:** `refused`, `operation_record_unavailable`, exit 5, no `build` call.
6. **Do:** Run with `--log-level off` and `--log-file` unset.  
   **Expect:** The record is written as in step 1.
7. **Do:** Grep the record and the log of step 1 for argument vectors, child output and environment values.  
   **Expect:** None is found (LC-204).

**Evidence:** Booleans for record states and modes; the fingerprint as an equality result.

### J-LC-13: Crash recovery after every recorded step

**Kind:** offline. **Verifies:** LC-045, LC-104, LC-109, LC-120, LC-121, LC-122, LC-146, LC-164, LC-165, LC-319, LC-348, LC-353, LC-354, LC-355.
**Scenarios:** `fixtures/scenarios/s06-remove-running-and-again.json`.

1. **Do:** Against S06 for `remove`, kill the `aibox` process (SIGKILL, by the fake) at each point P of `fixtures/INDEX.json` `crashPoints`: before the first write-ahead, before and after the `stop`, before and after the `rm`, before the terminal save.  
   **Expect:** After each kill the record is non-terminal (or absent at the first point) and holds the write-ahead `unknownEffects` for the interrupted step.
2. **Do:** Run `aibox operation status <id>`.  
   **Expect:** `data.stale` true, the state, the last confirmed step and effects of the record, `data.observed` giving the observation of each unknown effect (`running`, `stopped`, `absent`); the record file is byte-identical afterwards; exit 0.
3. **Do:** Run a fresh `aibox remove` with a new request ID.  
   **Expect:** The old record becomes `partial` (or `failed` if it was `validated` or `authorized`) with `reconciled` as last step, an unknown `remove` or `stop` whose postcondition is observed (container absent, container stopped) moved to `completedEffects` `confirmed` (LC-354), a `container:unresolved` `up` attributed to the one candidate whose `Created` is not earlier than the record or dropped from `unknownEffects` where none exists (LC-353), and a `build` entry left unknown, the observed effects and an embedded `result`; the new result has the warning `interrupted_operation_reconciled`; the new request continues by its own checks (`no_change` where the removal is proven by the reconciled record, else the remaining steps).
4. **Do:** After a kill after `rm`, make the fake create a container with the same name and a new ID C2; run `remove --resource-id <C1>`.  
   **Expect:** `identity_changed`; C2 is not stopped, removed or named in an effect.
5. **Do:** Make the fake's `inspect` fail during reconciliation.  
   **Expect:** `refused`, `recovery_required`, exit 6; the old record stays non-terminal.
6. **Do:** After the kill after `rm` of the Compose scenario S17 with the primary already gone, run `remove` again.  
   **Expect:** The member list comes from the record (LC-355): only recorded IDs that still exist and carry the recorded labels are acted on; no discovery by project or service name.
7. **Do:** Hold the lock from another process and run `operation status`.  
   **Expect:** `stale` false.
8. **Do:** Run the same request ID as a stale record.  
   **Expect:** With the lock free the record is reconciled and its saved result returned under LC-107; with the lock held, `busy`.

**Evidence:** Counts: crash points (11), reconciled records, calls that name C2 as a target (0); booleans for byte-identical record after `operation status`.

### J-LC-14: Cancellation

**Kind:** offline. **Verifies:** LC-161, LC-181, LC-182, LC-183.
**Scenarios:** `fixtures/scenarios/s11-cancel-during-up.json`.

1. **Do:** Against S11 (the fake `up` creates a container, then hangs), send SIGINT to `aibox` after `child.started`.  
   **Expect:** The fake receives SIGTERM to its process group; `aibox` exits 130 with outcome `partial`, error `operation_cancelled` (category `interrupted`, retryable false, next action `inspect_operation`), `completedEffects` holding `container:<id>` `up` `confirmed`; the record is `partial`; stderr holds `operation.cancelled`.
2. **Do:** Make the fake hang before it creates anything; send SIGTERM.  
   **Expect:** Outcome `cancelled`, error `operation_cancelled`, next action `none`, exit 130; the record is `cancelled`; both effect lists empty.
3. **Do:** Make the fake ignore SIGTERM.  
   **Expect:** SIGKILL follows after 5 seconds (±1 second); the result is returned within 5 + 10 seconds plus 2 seconds slack.
4. **Do:** Make the fake runtime's `inspect` fail after the cancellation.  
   **Expect:** Outcome `partial`, `unknownEffects` `[{container:unresolved, up, unknown}]`.
5. **Do:** Cancel an MCP `build_environment` call with a cancellation notification at the same points.  
   **Expect:** The same records and outcomes; `inspect_operation` returns them afterwards.
6. **Do:** Check that no volume, image or network command was run after the cancellation.  
   **Expect:** True.

**Evidence:** Booleans for exit code, signal received, outcome; counts of calls after cancellation (reads only).

### J-LC-15: Time limits

**Kind:** offline. **Verifies:** LC-161, LC-180, LC-181.

1. **Do:** Run `aibox up --timeout 2` against a fake `up` that hangs before any effect.  
   **Expect:** Outcome `timed_out`, error `operation_timeout` (category `timeout`, retryable false, next action `none`), exit 124; the record `timed_out`.
2. **Do:** Repeat with a fake that creates the container first.  
   **Expect:** Outcome `partial`, `operation_timeout`, next action `inspect_operation`, exit 124.
3. **Do:** Hold the lock for 3 seconds with another process and run `aibox up --timeout 1`.  
   **Expect:** Outcome `timed_out` after about 1 second, exit 124, no record, no child call.
4. **Do:** Run with `--timeout 0` and `--timeout 86401`.  
   **Expect:** Each fails with the rejection reason `invalid_value` (settings-and-logging@v1).
5. **Do:** Check the default.  
   **Expect:** C: `TestMutatingClassDefault` shows 3600 seconds for the mutating class.

**Evidence:** Booleans for outcomes and exit codes; elapsed seconds as a count within bounds.

### J-LC-16: Partial-failure matrix and recovery evidence

**Kind:** offline. **Verifies:** LC-014, LC-015, LC-130, LC-143, LC-160, LC-161, LC-162, LC-163, LC-164.

1. **Do:** Run each row of `fixtures/INDEX.json` `partialMatrix` (one scenario variation each): `up` exit 0 with no container; `up` exit 1 with a created container; `up` exit 1 without one; `up` containerId different from the discovered; two candidates after `up`; `stop` exit 0 container still running; `stop` exit 1 running; `stop` exit 1 gone; `rm` exit 0 still present; `rm` exit 1 intact; `build` without `imageName`; `build` with an `image inspect` failure; a record save failing after an effect.  
   **Expect:** Each result has the outcome, error code, `completedEffects`, `unknownEffects`, exit code and next action of its row; every `partial` has next action `inspect_operation` (or `manual_recovery` for the record failure) and `retryable` false.
2. **Do:** Run `aibox operation status <id>` for each `partial`.  
   **Expect:** The same effect lists as the result, `stale` false.
3. **Do:** Check `calls.log` of every row.  
   **Expect:** No mutating command ran twice; no `volume`, `network`, `image rm`, `-f` or `-v`; no `up` after a failed `up`.

**Evidence:** Counts: 17 rows, 0 retries, 0 forbidden commands; booleans per row.

### J-LC-17: Channels, logging and the required sink (N-b)

**Kind:** offline. **Verifies:** LC-105, LC-200, LC-201, LC-202, LC-203, LC-204, LC-205, LC-206, LC-207, LC-208, LC-209.

1. **Do:** Run `aibox build --format json --log-format jsonl --log-level debug`.  
   **Expect:** stdout is exactly one line; it parses as the envelope. Every stderr line is a jsonl event valid against `log-event.schema.json`; `sequence` runs 0, 1, 2, ... without gap; the event names follow `logging.eventOrder`; `operation.finished` is last; every `child.started` precedes its `child.finished`; `initiator` `cli`, `executor` `aibox`.
2. **Do:** Make the fake write `CHILD-STDERR-MARK` to its standard error and exit 0, then exit 1.  
   **Expect:** The text is on neither stdout nor, for exit 0, anywhere; for exit 1 it is inside `fields.stderrTail` of `child.finished` on stderr only, at most 2048 characters.
3. **Do:** Run the matrix of `fixtures/INDEX.json` `requiredSinkMatrix` (level, required, file state): `off`/true/none; `off`/true/writable file; `off`/false; `info`/true/writable; `info`/true/unwritable directory; `info`/true/no file; `error`/true/writable; `info`/false/unwritable.  
   **Expect:** `off`/true/none, `off`/true/writable, `info`/true/unwritable and `info`/true/no file: outcome `refused`, `operation_record_unavailable`, exit 5, no child call, no effect, and no record. The other four: success, with the warning `log_sink_degraded` for `info`/false/unwritable. In `off`/false the stderr is empty and the record is written.
4. **Do:** Run `aibox status` with `off`/true/none.  
   **Expect:** It succeeds (a read-only operation is not refused).
5. **Do:** Pass `--log-level info` over a settings file that says `logging.required` true.  
   **Expect:** The refusal stays; a flag cannot lower `logging.required` (it has no flag).
6. **Do:** Run `--format human` and `--format yaml` for the same request.  
   **Expect:** The human text contains the members of `output.humanContains`; the YAML parses to the JSON value.
7. **Do:** Run with the stderr reader closed.  
   **Expect:** The envelope is still written and the exit code unchanged (LOG-032 applies).

**Evidence:** Booleans for stream purity and ordering; counts of events; the eight matrix rows as booleans.

### J-LC-18: Redaction and credential boundary

**Kind:** offline. **Verifies:** LC-011, LC-018, LC-203, LC-221, LC-280, LC-281.

1. **Do:** Run `up`, `stop`, `remove` with `GH_TOKEN`, `FOO_SECRET`, `SSH_AUTH_SOCK`, `DOCKER_CONFIG`, `DOCKER_CONTEXT` set in the environment of `aibox`, the first two to canaries.  
   **Expect:** The fakes' `calls.log` records the environment names of every child: exactly the names of `environment.child` that apply, `PATH` equal to `<runtime dir>:/usr/local/bin:/usr/bin:/bin`; none of the five names.
2. **Do:** Make the fake print a canary, split across two writes, on standard error with exit 1.  
   **Expect:** Redacted in `stderrTail`, in `error.message`, in the record and in the human format.
3. **Do:** Scan stdout, stderr, the log file, every file of the operations directory and `calls.log` for each canary and for each option of `neverPassed`.  
   **Expect:** No match.
4. **Do:** Set `DOCKER_HOST=unix:///fake.sock` and `tcp://x`.  
   **Expect:** The first is passed to children as `DOCKER_HOST`; the second is refused `remote_runtime_unsupported`.

**Evidence:** Counts of matches (0) per location; booleans for the environment names.

### J-LC-19: CLI and MCP give the same result

**Kind:** offline. **Verifies:** LC-001, LC-241, LC-243, LC-244.

1. **Do:** For each of the seven operations and each of the cases success, `no_change`, `not_authorized`, `identity_changed`, `input_changed`, run the same logical request through the CLI and through the MCP tool, from the same fake state, with a grant that matches the MCP request.  
   **Expect:** Outcome, error, `target`, `inputDigest`, `data`, `changedResources`, `warnings`, `evidence` are equal after the normalization of `results.normalization` and after removing `observedAt` and the request IDs; `calls.log` argument vectors are equal; the records are equal except `grantId` and the approval path.
2. **Do:** Check exit codes and `isError`.  
   **Expect:** The CLI exit code is the one of `errors`; `isError` is true exactly where the outcome is not `succeeded` or `no_change`.
3. **Do:** Send a malformed MCP call.  
   **Expect:** An SDK protocol error; no envelope; the CLI with the same defect fails with the rejection reason `usage_error` or `invalid_value` (OUT-006).

**Evidence:** Counts of compared pairs (35) and of differences (0).

### J-LC-20: Exit codes and error table

**Kind:** offline. **Verifies:** LC-149, LC-220, LC-221, LC-222.

1. **Do:** For every code of `errors.codes` except `internal_error`, run the scenario that `fixtures/INDEX.json` `errorCodeScenarios` names for it.  
   **Expect:** The result validates against the result schema; its `category`, `retryable`, `nextAction`, outcome and the process exit code equal the table.
2. **Do:** Validate the fixtures `fixtures/results/invalid/*.json` (a code with the wrong category, a `partial` without effects, `rebuild_required` without `data.rebuild`, a container resource ID that is not 64 hexadecimal digits, an image that is `owned` true).  
   **Expect:** Each is rejected by the schema.
3. **Do:** Run an unparseable CLI call and an unparseable MCP call.  
   **Expect:** `invalid_request`, outcome `failed`, no `target`, no `inputDigest`, exit 2, for the CLI with `--format json` on the command line.
4. **Do:** Check `internal_error`.  
   **Expect:** C: `TestInternalErrorMapping`, because no input causes it.

**Evidence:** Counts: 24 codes exercised, exit codes as booleans, 5 invalid fixtures rejected.

### J-LC-21: Rebuild

**Kind:** offline. **Verifies:** LC-017, LC-032, LC-142, LC-143, LC-144.
**Scenarios:** `fixtures/scenarios/s10-rebuild-preflight-failure.json`.

1. **Do:** Against S10, run `aibox rebuild --resource-id <C1> --expected-input-digest <D> --yes` where the fake `build` exits 1.  
   **Expect:** Outcome `failed`, `child_failed`, exit 5; `calls.log` holds no `stop` and no `rm`; the container is running; the record `failed`.
2. **Do:** Run it where the preflight succeeds and `up` creates C2.  
   **Expect:** Calls in order: probes, discovery, the list of running containers, `pause <C1>`, `read-configuration`, build (preflight), `unpause <C1>`, stop `<C1>`, rm `<C1>`, up (`sequences.rebuild`); outcome `succeeded`, `data.previousResourceId` C1, `data.resources` C2 running, `data.preflightImages` non-empty, `retainedData` unchanged, `target.resourceId` C2; completed effects in the order build, stop, remove, up.
3. **Do:** Run with `--no-cache`.  
   **Expect:** The preflight has `--no-cache`, the `up` has `--build-no-cache`; the result does not call the preflight an image swap.
4. **Do:** Make `up` exit 1 with no container after the removal.  
   **Expect:** Outcome `partial`, completed `[stop C1, remove C1]`, unknown `[container:unresolved up]`, `child_failed`, exit 5; no further command; `aibox up` afterwards creates a container.
5. **Do:** Run `rebuild --resource-id <C1>` when C1 is absent.  
   **Expect:** `identity_changed`, exit 3.
6. **Do:** Run `rebuild` without `--yes`, no terminal.  
   **Expect:** `not_authorized`.

**Evidence:** Booleans for call order; counts of calls per subcommand.

### J-LC-22: Dependencies, executables and runtime guards

**Kind:** offline. **Verifies:** LC-003, LC-007, LC-012, LC-013, LC-018, LC-046, LC-047, LC-352, LC-357.

1. **Do:** Point `executables.devcontainer` at a missing file; at a launcher that prints `0.88.0`.  
   **Expect:** `not_authorized` for the unresolvable path (policy check), and `dependency_incompatible` (exit 4) for the version; a launcher that cannot start gives `dependency_missing` (exit 4).
2. **Do:** Make the fake runtime's `context inspect` print `tcp://10.0.0.1:2375`.  
   **Expect:** `remote_runtime_unsupported`, exit 4, no further call.
3. **Do:** Use a policy context of kind `podman`.  
   **Expect:** `dependency_incompatible`, exit 4.
4. **Do:** Make the fake engine ID differ from the policy fingerprint.  
   **Expect:** `identity_changed`, exit 3.
5. **Do:** Put a decoy `docker` and `devcontainer` first in `PATH` and in the project directory.  
   **Expect:** They are never run.
6. **Do:** Use a project path with spaces, a semicolon and `$(touch pwn)`.  
   **Expect:** The argument vectors carry the path intact; the file `pwn` does not exist.
7. **Do:** Use an executable that is group-writable, or inside the project.  
   **Expect:** `not_authorized`.
8. **Do:** For a Compose definition, put a decoy `docker-compose` first in `PATH` and in the project directory, then run `build`, `up` and `exec`; then remove `executables.compose` from the policy.  
   **Expect:** Every `devcontainer` call of the recorder holds `--docker-compose-path <resolved executables.compose>`; the decoy never runs; without `executables.compose`: `dependency_missing` (exit 4), no call.
9. **Do:** Name as launcher a script with `#!/usr/bin/env node`, with the `node` of the case beside it and another one on the `PATH` of the aibox process.  
   **Expect:** The child is the `node` beside the launcher with the launcher as its first argument, and the other one is not started (operation-core@v2 J-OC-07).

**Evidence:** Booleans per refusal; counts of children started (0 where refused).

### J-LC-23: Attach

**Kind:** offline. **Verifies:** LC-002, LC-010, LC-147, LC-148, LC-184, LC-358.

1. **Do:** Under a pseudo-terminal, run `aibox attach --project P --policy POL --runtime-context fake` with a container running.  
   **Expect:** The fake `exec` is called with `... exec --workspace-folder <P> --config <C> --docker-path <runtime> --mount-workspace-git-root false --container-id <C1> bash`; `TERM` is in its environment names; its banner appears on stdout; no envelope; exit equals the fake's exit status (7).
2. **Do:** Run with `--format json` and with `--format yaml`.  
   **Expect:** Rejection reason `usage_error`, exit 2, one diagnostic line, no child call.
3. **Do:** Run with a stopped container, with none, and with two candidates.  
   **Expect:** The last line of stderr is `aibox: unsupported_state: ...`, `aibox: identity_changed: ...`, `aibox: ambiguous_environment: ...`; stdout is empty; exits 2, 3, 2.
4. **Do:** Send SIGINT to `aibox`.  
   **Expect:** It reaches the child as for a foreground process; `aibox` exits with the child's status; no envelope.
5. **Do:** Run `aibox attach --harness claude`, then `--harness openai`, then `--harness continue`, then `--harness cursor`, `--harness mistral` and `--harness nosuch`.  
   **Expect:** stderr first holds the briefing with the container ID, its state, the canonical root and the native recovery commands; then the fake `exec` is called with `... --container-id <C1> /usr/local/bin/claude`, then `/usr/local/bin/codex` (the alias), then `/usr/local/bin/cn`, never a bare name; `cursor`, `mistral` and `nosuch` are `invalid_input` (exit 2) with no child call; no tmux, Yazi or status command in any case. The table of identities equals `harnesses.identities` of harness-state@v1 (its `binaryPath` values).
6. **Do:** Check `calls.log`.  
   **Expect:** No `tmux`, `yazi` or status command; without `--harness` the argument vector ends with `bash`.

**Evidence:** Booleans for argv, exit codes and stream purity.

### J-LC-24: Status and operation status

**Kind:** offline. **Verifies:** LC-088, LC-145, LC-146, LC-165, LC-339.

1. **Do:** Run `aibox status` for: no container, running, stopped, paused, two candidates.  
   **Expect:** `data.state` is `absent`, `running`, `stopped`, `unknown`, `ambiguous`; `resources`, `declared` (`configPath`, `inputFiles` sorted, `hostHooks`, `composeBased`, `classification`), `observed` and `observedAt` are present; `inputDigest` is present; `target.resourceId` only for exactly one candidate.
2. **Do:** Check `calls.log` and the lock directory.  
   **Expect:** Only read-only argument vectors (`engineId`, `endpoint`, `discover`, `inspectContainer`); no lock file created; no record written.
3. **Do:** Run `status --resource-id <unknown ID>` and `effectiveConfig` true through MCP.  
   **Expect:** `refused` `identity_changed`; `invalid_input` (outcome `failed`).
4. **Do:** Run `aibox operation status <id>` for a terminal record, an unknown ID and a record of another project root.  
   **Expect:** The record's state, steps and effects with `stale` false; `unknown_operation` (exit 2) twice.
5. **Do:** Compare the bytes and modification time of the record before and after.  
   **Expect:** Equal.

**Evidence:** Booleans per state; counts of read calls; zero writes.

### J-LC-25: The host harness refuses and cleans only its own

**Kind:** offline. **Verifies:** LC-031, LC-044, LC-261, LC-262, LC-263, LC-264, LC-266, LC-331.

1. **Do:** Run `scripts/verify-v1-08-host.py --list`, `--plan` and `--selftest` with a fake runtime that holds decoys: containers labelled with other run IDs, unlabelled containers, containers with another `devcontainer.local_folder`.  
   **Expect:** `--plan` prints the run ID (8 hexadecimal digits), the run directory, the patterns it may create and remove and the policy it would write, and runs no mutating call.
2. **Do:** Run without `--confirm-disposable`; with `DOCKER_HOST=tcp://x`; on a non-`linux/amd64` host (the fake `uname`); as root without `--allow-root`; with a run directory inside HOME.  
   **Expect:** Each refuses with exit 2 before any runtime call; the fake's `calls.log` is empty.
3. **Do:** Run a complete selftest in which the fake holds the decoys and a swap (the fake relabels a container between the harness's listing and its removal).  
   **Expect:** The harness removes exactly the containers, images and volumes it created, by full ID; each decoy and the swapped container remain; the cleanup report counts them as refused by proof.
4. **Do:** Make a fake `aibox` issue `rm -f <id>` and `volume rm`.  
   **Expect:** The recorder shim fails the run and records the counts.
5. **Do:** Make the evidence contain a canary; make a leftover remain.  
   **Expect:** The writer refuses the evidence; the run fails with `leftovers` above zero.
6. **Do:** Validate the evidence of a run against `schemas/host-evidence.schema.json`.  
   **Expect:** Valid; every value is a boolean, digest, count, version or fixed identifier.

**Evidence:** Counts of refusals (5), decoys intact (all), forbidden calls detected.

### J-LC-26: Documentation

**Kind:** offline. **Verifies:** LC-282, LC-300, LC-301.

1. **Do:** Check that every page of `docs.pages` exists with the level-2 headings and anchors of `docs.sections`.  
   **Expect:** They exist.
2. **Do:** Check that every command example of the pages is one of `docs.examples` and that each of those is a command of J-LC-32 or J-LC-38 byte for byte.  
   **Expect:** True.
3. **Do:** Check the phrases of `docs.mustMention` on each page.  
   **Expect:** Present: retention of the home volume; no revocation of tokens; the home volume is sensitive data; images are never removed by aibox; the native tools as the diagnosis path; the limits of the input digest; the operation record and `operation status`; the CLI confirmation and the policy file.
4. **Do:** Build the v1 site with the gate image.  
   **Expect:** The build succeeds with no broken link.

**Evidence:** Counts of pages, sections and phrases; booleans.

### J-LC-30: Premises probe (record only)

**Kind:** host. **Verifies:** LC-268, LC-349.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** With the pinned CLI, run `devcontainer up --workspace-folder W --config C` directly on a copy of `examples/minimal`; inspect the container.  
   **Expect:** P1 (labels), P2 (JSON on stdout), P5 (`exec ... bash` with a pipe), P6 (`context inspect`), P4 (`stop` and `rm` exit codes) are recorded as booleans; P3 from a direct `build`; P7 from J-LC-31; P8 from a direct `devcontainer up` of the `compose` definition (labels of the primary and of every member); P9 from `docker ps --filter volume=` and `docker volume rm` of a harness volume (referenced: refused, unreferenced: exit 0).
2. **Do:** Record engine facts.  
   **Expect:** Engine version, rootful or rootless, architecture `amd64`, buildx version, CLI version `0.89.0`, host and container UID.
3. **Do:** Clean up exactly the resources of this journey.  
   **Expect:** Leftovers zero.

**Evidence:** Booleans P1 to P9, versions, counts. A false P1, P2, P3 or P6 blocks the dependent journeys and is reported as a defect of this version.

### J-LC-31: Direct and wrapped build

**Kind:** host. **Verifies:** LC-130.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Run the direct `devcontainer build --workspace-folder W --config C --docker-path <shim>`; read `imageName`; inspect.  
   **Expect:** Image ID I1; names N1.
2. **Do:** Run `aibox build --project W --format json`.  
   **Expect:** Outcome `succeeded`; the set of `names` of `data.images` equals N1; architecture `amd64`, os `linux`; each reported image ID exists in `docker image inspect`; `changedResources` equals the set of image IDs absent from the harness's own before-listing.
3. **Do:** Run `aibox build --no-cache --project W`.  
   **Expect:** Outcome `succeeded` with at least one image.
4. **Do:** Compare I1 with the reported ID.  
   **Expect:** `sameImageId` is recorded as a boolean (P7), not required.

**Evidence:** Booleans and counts; image IDs only as equality results.

### J-LC-32: The demo: build, start, status, attach, stop, remove

**Kind:** host. **Verifies:** LC-131, LC-147, LC-260, LC-264.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** `aibox build --project W --format json --policy POL --runtime-context disposable`.  
   **Expect:** The V1-08 demo command on a disposable copy: `succeeded`, at least one inspected image identity with `architecture` `amd64`; `docker image inspect` confirms the ID.
2. **Do:** `aibox status --project W --format json`.  
   **Expect:** State `absent`.
3. **Do:** `aibox up --project W --format json`.  
   **Expect:** `succeeded`; container C1 running; `docker inspect` agrees on ID, state `running` and the labels `devcontainer.local_folder` and `devcontainer.config_file` (P1); `retainedData` lists the home volume.
4. **Do:** `aibox status`.  
   **Expect:** State `running`, `target.resourceId` C1.
5. **Do:** `printf 'echo aibox-demo-ok\n' | aibox attach --project W ...`.  
   **Expect:** stdout contains `aibox-demo-ok`; exit 0.
6. **Do:** `aibox stop --project W --format json`.  
   **Expect:** `succeeded`; `docker inspect` shows `exited`.
7. **Do:** `aibox stop` again.  
   **Expect:** `no_change`.
8. **Do:** `aibox up`.  
   **Expect:** `succeeded` with the same ID C1, running.
9. **Do:** `aibox remove --project W --resource-id C1 --expected-input-digest D --yes --format json`.  
   **Expect:** `succeeded`; `docker ps -a` lists no C1.
10. **Do:** `aibox remove` again.  
   **Expect:** `no_change`, `previousState` `absent`.
11. **Do:** `aibox status`; `docker volume inspect` of the retained home volume.  
   **Expect:** State `absent`; the volume exists.
12. **Do:** Read the recorder log and every record.  
   **Expect:** The calls by `aibox` itself are reads, `stop` and `rm` only, with no forbidden argument; every record is terminal and valid; the image still exists.

**Evidence:** Booleans per step; counts: records (10 mutating), recorder calls by subcommand, native effects (2 stop, 1 rm); IDs only as equality results.

### J-LC-33: The home survives remove and up

**Kind:** host. **Verifies:** LC-141.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** `aibox up`; through `aibox attach`, write a marker file in `/home/aibox`.  
   **Expect:** The write succeeds.
2. **Do:** `aibox stop`, `aibox remove --yes ...`, `aibox up`.  
   **Expect:** A new container C2 differs from C1; `retainedData` of the remove listed the home volume; the new container mounts the same volume name.
3. **Do:** Read the marker through `aibox attach`; write another.  
   **Expect:** The first exists; the home is writable.

**Evidence:** Booleans: same volume name, marker present, new container ID.

### J-LC-34: Decoys and identity swap on a real engine

**Kind:** host. **Verifies:** LC-045, LC-122, LC-265.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Create the decoys of `hostHarness.decoys` with `docker run`; run `aibox up`, `stop`, `up`, `remove`.  
   **Expect:** Every decoy exists in its state afterwards (counts).
2. **Do:** Create `secondCandidate` for the run directory; run `aibox stop --resource-id C1`.  
   **Expect:** `ambiguous_environment`; nothing stopped. Remove the second candidate by the harness, by ID.
3. **Do:** Remove C1 out of band (`docker rm -f C1` by the harness), recreate through a direct `devcontainer up` (C3), run `aibox stop --resource-id C1`.  
   **Expect:** `identity_changed`; C3 still running.
4. **Do:** Run `aibox remove --resource-id C1 ...`.  
   **Expect:** `identity_changed` (no proof); C3 untouched.

**Evidence:** Counts of decoys intact (all), effects on C3 (0).

### J-LC-35: Interrupted start and recovery

**Kind:** host. **Verifies:** LC-182.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Use the definition `slow-build` (`RUN sleep 30`): run `aibox up` and send SIGINT after 8 seconds.  
   **Expect:** Outcome `cancelled`, exit 130, record `cancelled`, no container.
2. **Do:** Use the definition `slow-post-create` (`postCreateCommand: sleep 30`): run `aibox up` and send SIGINT after the container exists.  
   **Expect:** Outcome `partial`, `operation_cancelled`, exit 130, completed effect `container:<id>` `up`; record `partial`.
3. **Do:** `aibox operation status <id>`.  
   **Expect:** The same effects; `stale` false.
4. **Do:** Run `aibox up` again, then kill `aibox` with SIGKILL during a third start.  
   **Expect:** The record is non-terminal; `operation status` says `stale` true; the next `aibox up` has the warning `interrupted_operation_reconciled`.
5. **Do:** Remove the container by `aibox remove`.  
   **Expect:** `succeeded`.

**Evidence:** Booleans for outcomes and exit codes; counts of containers (never more than one candidate).

### J-LC-36: Concurrent commands

**Kind:** host. **Verifies:** LC-102.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Run two `aibox up` for W at once, then `aibox stop` and `aibox up` at once.  
   **Expect:** One runs first; the other waits for the lock and then returns `no_change` or runs after; only one container carries the labels at any time (counts).
2. **Do:** Run `aibox up` for two different copies W1 and W2 at once.  
   **Expect:** Both succeed; two containers.

**Evidence:** Counts of containers; booleans for outcomes.

### J-LC-37: Rebuild with retained state

**Kind:** host. **Verifies:** LC-142.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** `aibox up`; write a marker in the home; `aibox rebuild --resource-id C1 --expected-input-digest D --yes`.  
   **Expect:** `succeeded`; new ID C2; C1 absent; the marker exists; same home volume name.
2. **Do:** `aibox rebuild --no-cache ...`.  
   **Expect:** `succeeded`; the recorder shows `--no-cache` on `build` and `--build-no-cache` on `up`.

**Evidence:** Booleans: marker, volume name, IDs differ.

### J-LC-38: The MCP demo

**Kind:** host. **Verifies:** LC-244.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Start `aibox mcp serve --context operator --policy POL` with a grant for the digest; a test client calls `inspect_environment`, `build_environment`, `start_environment`, `stop_environment`, `remove_environment`.  
   **Expect:** Each result equals the CLI result of the same step on a second copy W2 after normalization; the effects on the engine are the same.
2. **Do:** Call `build_environment` for a copy without a grant.  
   **Expect:** `isError` true, `not_authorized`; the recorder shows no mutating call.

**Evidence:** Counts of compared steps and differences (0); booleans.

### J-LC-39: No credential or host authority reaches the environment

**Kind:** host. **Verifies:** LC-266, LC-280, LC-283.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Run `aibox up`, `stop`, `remove` with canaries in `GH_TOKEN`, `FOO_SECRET` and a canary file in HOME.  
   **Expect:** Scan `docker inspect` (environment, labels, mounts), the image history, stdout, stderr, the log file, the records and the recorder argv: zero matches (counts).
2. **Do:** Inspect the mounts of the container.  
   **Expect:** Only the workspace bind and the home volume; no runtime socket, no policy path, no operations directory.

**Evidence:** Counts of matches (0) per location; booleans for mounts.

### J-LC-40: Refusal, cleanup and inventory

**Kind:** host. **Verifies:** LC-260, LC-261, LC-262, LC-263, LC-266, LC-267.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Run the harness without `--confirm-disposable`.  
   **Expect:** Exit 2; the recorder shows no mutating call.
2. **Do:** Run a full run; read the cleanup report.  
   **Expect:** All containers, images and volumes of the run are removed by full ID after the proof; `leftovers` zero; the run directory removed.
3. **Do:** Compare the engine's inventory before and after for resources outside the run.  
   **Expect:** Counts of containers and volumes equal; the recorder shows no `prune`.
4. **Do:** Validate and scan the evidence file.  
   **Expect:** Valid against the schema; no canary.

**Evidence:** Counts: removed by kind, leftovers (0), inventory difference (0).

### J-LC-27: Purge of the home volume

**Kind:** offline. **Verifies:** LC-031, LC-044, LC-141, LC-310, LC-311, LC-312, LC-313, LC-314, LC-315, LC-316, LC-317, LC-318, LC-319, LC-345, LC-354, LC-356.
**Scenarios:** `fixtures/scenarios/s15-purge-home.json`, `fixtures/scenarios/s16-purge-refusals.json`.

1. **Do:** Against S15 (a stopped container C1 that mounts `aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr` at `/home/aibox`; a record of a succeeded start of this environment lists `volume:aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr`; the volume is local, without options, referenced only by C1), run `aibox remove --resource-id <C1> --expected-input-digest <D> --purge-home --home-volume aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr --yes`.  
   **Expect:** Outcome `succeeded`. The mutating calls are exactly `rm <C1>` then `volume rm aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr`; before them `volume inspect aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr` and `ps -a --no-trunc --filter volume=aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr --format {{.ID}}` ran, and after them `volume inspect` again. `data.purged` is `[volume:aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr]`, `retainedData` lacks it, `changedResources` holds `container:<C1>` and `volume:aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr`, the record holds the effect action `purge`. No `volume` call has an option.
2. **Do:** Run the same request again with a new request ID.  
   **Expect:** Outcome `no_change`, `data.purged` `[]`, no mutating call.
3. **Do:** Run `remove --yes --purge-home` without `--home-volume`; `--home-volume` without `--purge-home`; `--purge-home` on `stop`, `rebuild`, `up` and `build`; `--home-volume` with a name that is not `aibox-home-...`.  
   **Expect:** Each fails with `usage_error` or `invalid_input` (exit 2) before any call.
4. **Do:** Run it at a pseudo-terminal without `--yes`.  
   **Expect:** The summary names the volume `aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr`; typing the first 12 characters of the container ID gives `not_authorized`; typing the volume name exactly succeeds.
5. **Do:** Against S16 variants run the same request when: the name differs from the container's mount; the volume has a label or an option (`type=none`); a second, stopped container that is not removed references it; the creator record is absent; the volume is a sidecar's volume; the definition hard-codes the source `aibox-home-shared` instead of `aibox-home-${devcontainerId}`; a record of another environment lists the volume; the `ps --filter volume=` listing omits the primary.  
   **Expect:** Each: outcome `refused`, error `volume_not_proven`, exit 3, no `rm` and no `volume rm` call, the container still present.
6. **Do:** Make the fake create a second container that references the volume after `rm <C1>`.  
   **Expect:** Outcome `partial`, `postcondition_failed`, completed `[container:<C1> remove]` (the container was already stopped, so no stop effect exists), no `volume rm` call, volume present.
7. **Do:** Make `volume rm` exit 1 with the volume present, then exit 0 with the volume present.  
   **Expect:** `partial` with `child_failed`, then `partial` with `postcondition_failed`; no second `volume rm` call.
8. **Do:** With the container absent (retry), run the purge for a volume `aibox-home-` plus 52 other base-32 characters that an older record of this environment retained.  
   **Expect:** `refused`, `volume_not_proven` (LC-312 f: the name is not the computed devcontainerId); no `volume rm`.
9. **Do:** Run `remove --purge-home --home-volume <anonymous 64-hex name>` and a bind path.  
   **Expect:** `invalid_input` (exit 2), outcome `failed`, before any call (the name does not match the pattern of LC-312 (a)).
10. **Do:** Over MCP: call `remove_environment` with `purgeHome` true and `homeVolume`, with (a) a plain remove grant, (b) a grant with `allowPurgeHome` true and a different `homeVolume`, (c) a matching purge grant; then a plain remove with grant (c).  
   **Expect:** (a) and (b) `not_authorized`, no call; (c) succeeds with `via` `policy_grant`; the plain remove with (c) `not_authorized`.
11. **Do:** Kill `aibox` after the write-ahead of the purge and before `volume rm` returns, then run `aibox operation status` and a new remove with `--purge-home`.  
   **Expect:** `stale` true with `volume:<NAME>` unknown and observed `present` or `absent`; the new request reconciles it and completes the purge by LC-315, and no `volume rm` is run by the reconciliation itself.

**Evidence:** Counts of calls by subcommand; booleans for each refusal with zero mutating calls; the volume name only as an equality result.

### J-LC-28: Compose: members, exact stop and remove, retention

**Kind:** offline. **Verifies:** LC-005, LC-006, LC-044, LC-330, LC-331, LC-332, LC-336, LC-337, LC-338, LC-339, LC-340, LC-341, LC-342, LC-343, LC-344, LC-345, LC-346, LC-347, LC-348, LC-349, LC-350, LC-351, LC-352, LC-355.
**Scenarios:** `fixtures/scenarios/s17-compose-two-services.json`, `fixtures/scenarios/s18-compose-shared-membership.json`.

1. **Do:** Against S17 (project `lcproj`, services `app` (primary) and `db` (sidecar), both running; an orphan container of the project with service `old`; a container of another project with service `db`), run `aibox status`.  
   **Expect:** `data.compose` holds project `lcproj`, service `app`, the files in order, members `app` (role primary) and `db` (role sidecar) with IDs and states; the orphan is listed with `owned` false; the foreign `db` is not listed; `declared.composeBased` true.
2. **Do:** Run `aibox up`.  
   **Expect:** `no_change` with the primary running; the argument vector would have been `devcontainer up ...` unchanged if a start were needed (checked by the stopped variant S17b: one `up`, no `compose` call, no extra option).
3. **Do:** Run `aibox stop --resource-id <APP> --expected-input-digest <D>`.  
   **Expect:** The mutating calls are `stop --time 10 <APP>` then `stop --time 10 <DB>`; nothing for the orphan, the foreign container, a network or a volume; outcome `succeeded`; both members `stopped`.
4. **Do:** Run `aibox remove --resource-id <APP> --expected-input-digest <D> --yes`.  
   **Expect:** The mutating calls are `rm <APP>`, `rm <DB>` each followed by `ps -a --filter id=<ID>`; `retainedData` holds `network:lcproj_default` and every volume of both members; no `compose` call anywhere; outcome `succeeded`.
5. **Do:** Make the fake `stop` of `app` exit 1 (S17c).  
   **Expect:** Outcome `failed` with `child_failed`, no call for `db`, `db` unchanged in `data.resources`.
6. **Do:** Make the fake `rm` of `db` fail after `app` was removed.  
   **Expect:** Outcome `partial`, `completedEffects` has `app` stop, `db` stop and `app` remove, `unknownEffects` empty, `db` still present.
7. **Do:** Make a second environment (another root, same project name) own a container of project `lcproj` (S18).  
   **Expect:** `status` shows shared membership; `up`, `stop`, `remove` give `ambiguous_environment` (exit 2) with no mutating call.
8. **Do:** Between the pre-lock and the under-lock discovery let `db` disappear; separately, let a second container of the declared service `db` appear (a member, as S17 declares two services, `app` and `db`); separately, let a container of an undeclared service (for example `cache`) appear.  
   **Expect:** The first two: `identity_changed`, no mutating call. The third is an orphan (LC-337): the member set is unchanged, the result is not `identity_changed`, it lists the container with `owned` false, and no call names it as a target.
9. **Do:** Run `rebuild` with a failing preflight, then with a succeeding one.  
   **Expect:** `failed` with no `stop` or `rm`; then calls in order pause of the writers, `read-configuration`, build, unpause, stop and rm of all members, up; a Compose environment with the primary only on `attach` calls `exec --container-id <APP> ... bash` and never the sidecar.
10. **Do:** Run `remove --purge-home --home-volume <any aibox-home name>` against the Compose scenario.  
   **Expect:** `refused` `purge_not_supported` (exit 4) before any call; no container removed.
11. **Do:** Against S19 (two checkouts with the same directory name, `/ROOT` and `/OTHER/ROOT`, each Compose; A has containers of project `root_devcontainer`; B has none), run `up` for B; then for A containers with a wrong `config_files` label.  
   **Expect:** B's `up`: `refused`, `ambiguous_environment` (exit 2), the project derived as the pinned CLI does, `ps -a --filter label=com.docker.compose.project=root_devcontainer` and the inspection of A's containers are the only calls after the probes, no `build`, `up` or `stop`; A's containers unchanged. With the wrong label the container is an orphan and the environment shared.
12. **Do:** Against S20 (the same two services, but the primary's `config_files` label lists the project files, then the CLI override `docker-compose.devcontainer.containerFeatures-1700000000000.yml` outside the root; and a sidecar whose label lists an extra file `/etc/override.yml`), run `status` and `stop`.  
   **Expect:** The CLI override entry is accepted: the primary and `db` are members and the environment is exclusive; the sidecar with the foreign extra file is an orphan and the environment is shared, so `stop` is `refused` `ambiguous_environment` with no mutating call (r36).
13. **Do:** Against S21 (the committed `.devcontainer/.env` sets `COMPOSE_PROJECT_NAME=sharedname`; another checkout's containers carry the project `sharedname`) and S22 (`name: ${X}` in the Compose file), run `up`.  
   **Expect:** S21: the derived project is `sharedname`, the pre-up read filters on it, the foreign containers are found, `ambiguous_environment`, no `up`. S22: `unsupported_definition` naming the file, no call at all after the probes.
14. **Do:** Check `calls.log` of the whole journey.  
   **Expect:** No `compose`, `docker-compose`, `down`, `volume rm` or `network rm` call.

**Evidence:** Counts of mutating calls per step; booleans that no orphan, foreign or project-wide call exists.

### J-LC-29: Compose: inspection, classification, uninspectable constructs, digest

**Kind:** offline. **Verifies:** LC-005, LC-332, LC-333, LC-334, LC-335.

**Setup:** Fake runtime; the `compose-*` definitions of `fixtures/definitions`.

1. **Do:** For each definition of `fixtures/definitions/expected.json` that is `compose` or starts with `compose-`, run `aibox status` and `aibox build` with the flags of the table.  
   **Expect:** The table gives the outcome, code, exit and entries: `compose` (two services, override file `compose.local.yaml` listed, which sets `POSTGRES_HOST_AUTH_METHOD`: `db/container_env:sensitive`) refused `not_authorized` without `--yes` and accepted with `--yes --expected-input-digest <D>`; `compose-sensitive` (docker socket in the sidecar) `sensitive_request_refused`; `compose-privileged`, `compose-host-network`, `compose-devices` refused or needing approval as the table says; `compose-env-secret` (`environment: [GH_TOKEN]` pass-through and an `env_file`) needs confirmation and accepts with it; `compose-workspace-bind` (`..:/workspaces/x` in the one `volumes` list of `app` beside the home volume, resolving to the root) accepted as `bind_mount` ordinary (v2 rule 6), `compose-parent-bind` (`../..:/p` in the same single `volumes` list, outside the root) `bind_mount` sensitive needing approval (v2 rule 7), `compose-merge-key` (`<<: *base`) accepted after the merge is resolved, with an empty classification (the top-level volume is not a mount of a service), `compose-build-keys` (`target`, `cache_from`, `network: default`, `platforms`, `tags`, `args`) accepted with the `args` entries classified, `compose-env-name` (a committed `.devcontainer/.env` with `COMPOSE_PROJECT_NAME`) accepted with the project name taken from it, `compose-env-default` (`POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-postgres}`) needs approval as `container_env` sensitive, `compose-volume-merged`, `compose-volume-stricter`, `compose-volume-external`, `compose-volume-name`, `compose-volume-foreign-home`, `compose-secret-merged` and `compose-secret-stricter` (a top-level definition in another file, the stricter of two definitions, an `external: true` volume, a volume with `name:`, a volume with the shape of another environment's home volume, a secret `file`, a secret that is `file` in one file and `external` in another) classified `sensitive` through the merged top-level definitions and needing approval (EL-8), and `compose-volume-unresolved` and `compose-secret-unresolved` (a reference that no file defines; `status` of such a definition answers `refused` `unsupported_definition` too, as for every definition of the `unsupported_definition` rows), `compose-include`, `compose-extends-outside`, `compose-unknown-key`, `compose-interpolated-mount`, `compose-cache-to`, `compose-cache-from-options` (a `cache_from` element that is not an image reference: `sensitive_request_refused`), `compose-name-interpolated` (`name: ${X}`), `compose-bad-yaml` `unsupported_definition`, no child call, and the message names the file, service and key and no value.
2. **Do:** Check `data.declared.classification` of `compose` and `compose-env-secret`, and `data.declared.inputFiles` of `compose`.  
   **Expect:** Entries carry the service name and the kind of the mapping of `compose.classification`, ordered by service, kind and target, each distinct string once (`compose-env-secret` has two `container_env` entries and one string). `inputFiles` of `compose` is `.devcontainer/devcontainer.json`, `.devcontainer/compose.yaml`, `.devcontainer/compose.local.yaml`, `.devcontainer/Dockerfile` (LC-332: configuration first, each file once at its first position).
3. **Do:** Compute the digest D of `compose`; change a byte of the first Compose file, of `compose.local.yaml`, of an `env_file`, of `.env`, of a Dockerfile of a service `build`, and of a file outside the set.  
   **Expect:** D changes for the first five and not for the last.
4. **Do:** Reorder `dockerComposeFile` entries.  
   **Expect:** D changes.
5. **Do:** Remove `compose.local.yaml` from disk while it is listed.  
   **Expect:** `invalid_input`, exit 2, no call.
6. **Do:** Run with a Compose file that holds a symbolic link leaving the root, 513 files, or an alias bomb.  
   **Expect:** Each `unsupported_definition` or `invalid_input` without a content in the message.
7. **Do:** Check that aibox never created or modified `compose.local.yaml`.  
   **Expect:** Its bytes and modification time are unchanged in every journey.

**Evidence:** Counts of definitions checked, refused-before-child, digests changed (5 of 6), booleans for no file written.

### J-LC-41: Purge removes exactly the home volume and refuses others

**Kind:** host. **Verifies:** LC-310, LC-312.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** `aibox up` for W; write a marker through `aibox attach`; `aibox stop`; `aibox remove --resource-id C1 --expected-input-digest D --purge-home --home-volume NAME --yes`.  
   **Expect:** `succeeded`; `docker volume inspect NAME` reports absent; `data.purged` `[volume:NAME]`; the harness's canary volume (created by the harness, labelled with the run ID, unrelated to the environment) and a decoy volume still exist.
2. **Do:** `aibox up` again.  
   **Expect:** A new container and a new home volume of the same name; the marker is gone.
3. **Do:** Create by `docker run` a second container D1 that mounts the home volume NAME of the environment; `aibox stop`; `aibox remove ... --purge-home`.  
   **Expect:** `refused`, `volume_not_proven`; C1 still present; the volume present. Remove D1 by the harness by ID.
4. **Do:** Run a purge request naming a volume that the harness created and the environment does not mount; and one naming a volume with `volume-opt`.  
   **Expect:** Both `refused`, `volume_not_proven`; both volumes present.
5. **Do:** Use a copy whose definition hard-codes the source `aibox-home-shared`, and a second environment whose record lists the home volume of the first; run the purge for each.  
   **Expect:** Both `refused`, `volume_not_proven`; both volumes present.
6. **Do:** Check the recorder log.  
   **Expect:** `volume rm` was called once by aibox with the exact name; no `volume prune`; no other `volume` subcommand than `inspect` and `rm`.

**Evidence:** Booleans: volume absent, decoys present; counts: `volume rm` calls by aibox (1), refusals (3).

### J-LC-42: Compose with a sidecar on a real engine

**Kind:** host. **Verifies:** LC-330, LC-336, LC-340, LC-341, LC-342, LC-344, LC-349, LC-350, LC-351.

**Setup:** Host journeys run on a disposable `linux/amd64` host with Docker (`targets.qualified`), as an ordinary user, through `scripts/verify-v1-08-host.py --confirm-disposable --devcontainer PATH`, with the pinned Dev Container CLI of `native-starters@v1`, a per-run policy file (principal the effective user, one context `disposable` whose fingerprint is the engine's), the recorder shim as the policy's runtime executable, a fresh HOME, and one copy of `examples/minimal` per journey in `aibox-v108-<runId>-<name>` outside HOME.

1. **Do:** Use the example `compose` definition (services `workspace` as primary and `sidecar`, both small images, the override `compose.local.yaml` listed). `aibox build`, then `aibox up`.  
   **Expect:** `succeeded`; two containers; `docker inspect` agrees with `data.compose` on project name, services and IDs and shows the labels of premises P1 and P8.
2. **Do:** Create decoys by `docker run`: a container with the same project label and service `old`, and a container of another project with service `sidecar`.  
   **Expect:** They appear as orphans or not at all in `status`.
3. **Do:** `aibox stop`.  
   **Expect:** Exactly the two members `exited`; both decoys unchanged; the recorder shows two `stop` calls by aibox.
4. **Do:** `aibox up`.  
   **Expect:** `succeeded`; the same two container IDs running.
5. **Do:** `aibox remove --yes ...`.  
   **Expect:** Exactly the two members absent; both decoys unchanged; the Compose network and the volumes exist and appear in `retainedData`; the recorder shows two `rm` and no `compose` call by aibox.
6. **Do:** `aibox up`, then `aibox remove --purge-home --home-volume <any aibox-home name> --yes`.  
   **Expect:** `refused`, `purge_not_supported`; nothing removed; both volumes exist.
7. **Do:** Make a second copy of the project in another parent directory with the same directory name; `aibox up` for it while the first environment runs.  
   **Expect:** `refused`, `ambiguous_environment`; the first environment's containers are unchanged (IDs, start times); the recorder shows no `up` for the second copy.
8. **Do:** Run `aibox build` and `up` on a copy with a sidecar that mounts `/var/run/docker.sock`, then with `--yes`.  
   **Expect:** `sensitive_request_refused`, no container created, even with `--yes`.
9. **Do:** Run on a copy with `include:`.  
   **Expect:** `unsupported_definition`, no container created.

**Evidence:** Counts of members acted on (2 stop, 2 rm), decoys unchanged (all), booleans for the refusals.

### J-LC-43: Local Features, input files and links below the root

**Kind:** offline. **Verifies:** LC-070, LC-072, LC-360.

1. **Do:** Run the attack cases `feature-privileged`, `feature-socket-mount`, `feature-depends-on`, `feature-link`, `feature-deep-edit` of `fixtures/attacks.json`.  
   **Expect:** As the case states. A refusal comes before any child; `feature-deep-edit` needs a new confirmation because a file deep in the Feature directory changed.
2. **Do:** Run `link-outside`, `link-inside`, `link-parent`, `link-absent`, `link-after-create`, `link-secret-source`, `build-context-link`, `build-compose-additional-context-link`.  
   **Expect:** `invalid_input`, no child; the message names the path relative to the root and, for `link-absent`, the path that has to be created. The twins run.
3. **Do:** Run a trtest build with `AIBOX_TEST_TR_SWAP_AFTER_READ` replacing the Dockerfile after it was read, then a release build with that variable set.  
   **Expect:** `inputDigest` and classification describe the bytes that were read (the later comparison of LC-375 answers `input_changed`); the release build refuses the variable.

**Evidence:** Booleans per case; counts of children (0 for each refusal).

### J-LC-44: The metadata check before `up` creates

**Kind:** offline. **Verifies:** LC-010, LC-011, LC-014, LC-015, LC-016, LC-076, LC-132, LC-330, LC-352, LC-361, LC-362, LC-363, LC-381, LC-382, LC-385, LC-386, LC-388, LC-389, LC-390.
**Scenarios:** `fixtures/scenarios/s24-up-metadata-refused.json`, `fixtures/scenarios/s31-up-start-stopped.json`.

1. **Do:** Run S24: `up` where the merged configuration holds `privileged`.  
   **Expect:** `refused`, `sensitive_request_refused` (r40); calls: probes, discovery twice, the list of running containers, `read-configuration` with the vector `readConfigurationOfExisting` and then with `readConfiguration`; no `up`, no `build`.
2. **Do:** Run `metadata-privileged`, `metadata-capadd`, `metadata-socket`, `metadata-sensitive-bind`, `metadata-unparsable`, `metadata-read-fails`, `metadata-substituted-bind`, `metadata-repeats-definition`, `metadata-rebuild`, `metadata-registry-feature`, `metadata-substituted-target`.  
   **Expect:** As the case states. `child_failed` ends `failed`; a failing `rebuild` check leaves the old container running; no grant or flag changes a refusal.
3. **Do:** With a definition that names a registry Feature locked to a digest, run `up`; the fake records `--override-config`.  
   **Expect:** The path is `<lock directory>/preflight/<request ID>/devcontainer.json`; modes 0700, 0700, 0600 also with umask 000 and 077; the content differs from the configuration only in the Feature key; the file and its directory are absent after the call, and no `build`, `up` or `exec` vector holds `--override-config`.
4. **Do:** Repeat with the fake `read-configuration` hanging, once with a time limit and once with SIGINT; then kill `aibox` during the call and run `aibox up` again.  
   **Expect:** After time limit and cancellation the copy is gone when `aibox` returns. After the kill it exists, and the next run removes it under the lock before it makes its own. A symbolic link put in its place is removed or refused without being followed.
5. **Do:** Set the lock directory inside the root.  
   **Expect:** `invalid_input`, no `read-configuration`.
6. **Do:** Run `metadata-lock-drift`.  
   **Expect:** `unsupported_definition` naming the Feature that differs (`registry.example/features/y`) and `devcontainer upgrade`; no `build`, no `up`. The fake names the pinned Feature by the key of the private copy.
7. **Do:** Run `gitroot-worktree`; check the vectors of `up`, `exec` and `read-configuration` in S03 and J-LC-23.  
   **Expect:** Each holds `--mount-workspace-git-root false`; the fake mounts the root. A Compose definition also has `--docker-compose-path` on `read-configuration`.
8. **Do:** Run `jsonc-carriage-return`.  
   **Expect:** `unsupported_definition`, no child; the twin with CR LF runs.
9. **Do:** Run `configuration-differs`, `configuration-differs-existing`, `configuration-differs-remote-user`, `configuration-differs-pinned`, `configuration-extra-member` and `workspace-mount-differs`: the answer of `readConfigurationOfExisting` differs from the files.  
   **Expect:** `sensitive_request_refused` naming the member; no `build`, no `up`; no grant or flag changes it. At the start of the stopped container it stays stopped.
10. **Do:** Run `lock-resolved-local` and `lock-feature-missing`, also with `--no-frozen-lockfile`.  
   **Expect:** `unsupported_definition` naming the Feature, no `up`; for the local `resolved` no child at all.
11. **Do:** Call `build_environment`, `start_environment` and `rebuild_environment` with `frozenLockfile` false and a matching grant; the case `mcp-unfrozen-lockfile`.  
   **Expect:** `not_authorized`, no lock, record or effect; the twin with `frozenLockfile` true runs.
12. **Do:** Run S31: `up` of the stopped container.  
   **Expect:** `succeeded` (r50); one `read-configuration`, with the vector `readConfigurationOfExisting`, then `up`. In S03 both vectors run, `readConfigurationOfExisting` first.
13. **Do:** Give each document of `fixtures/cli-answers` to aibox with the recorded answer of the pinned CLI as the answer of `read-configuration`.  
   **Expect:** The comparison of LC-382 is equal or differs in exactly the members that the fixture names.
14. **Do:** Run `json-proto-key`, `json-constructor-key` and `written-merged-user`.  
   **Expect:** `unsupported_definition`; for the keys no child, for the merged user after `read-configuration` with no `up`; the twins run.
15. **Do:** Run `legacy-feature-name` and `legacy-feature-merged`.  
   **Expect:** `git` with its lockfile entry under `git` passes LC-385; `gradle` is `unsupported_definition` with a message that names `ghcr.io/devcontainers/features/java`.
16. **Do:** Run `image-user-line-break`, `image-user-pulled`, `image-user-from-argument`, `image-user-literal`, `image-user-heredoc` and `image-user-continued`, and give each Dockerfile of `fixtures/cli-generated/image-user.json` to LC-390.  
   **Expect:** `unsupported_definition` naming the primary service, never the user, with no `build` and no `up`; the twins run. `image-user-pulled` has one `pull`, and the twin of `image-user-literal` has no image call before `up`. Each recorded Dockerfile is accepted or refused as its `expect` states, with the arguments, the target and the images of its case; a refusal names the line where `writtenValues.imageUser.undetermined` says so.

**Evidence:** Booleans per case and mode check; no output of `read-configuration` in any sink (canary).

### J-LC-45: The containers after `up` and before a start

**Kind:** offline. **Verifies:** LC-134, LC-135, LC-364, LC-365, LC-367.
**Scenarios:** `fixtures/scenarios/s25-up-forbidden-runtime.json`, `fixtures/scenarios/s28-up-stopped-mount-refused.json`.

1. **Do:** Run S25: the created container is privileged.  
   **Expect:** `partial`, `postcondition_failed` (r41); `stop` of the container, no `rm`; completed effects `up` and `stop`.
2. **Do:** Run `runtime-privileged`, `runtime-namespace`, `runtime-extra-bind`, `runtime-capadd`.  
   **Expect:** `partial`, `postcondition_failed` naming the property; every running member stopped and kept.
3. **Do:** Run S28 and then `mount-foreign-bind` and `mount-removed`.  
   **Expect:** `refused`, `sensitive_request_refused` (r47); the message names the mount target and `aibox rebuild`; no `up`.
4. **Do:** Change the Dockerfile of the environment of step 3 as well and run `up`.  
   **Expect:** The mount refusal, not `rebuild_required`: a member that fails the check is not started.
5. **Do:** Run `compose-sibling-bind`.  
   **Expect:** The bind below the root is `sensitive`: `not_authorized` without confirmation; the twin runs.
6. **Do:** Run `stopped-privileged`, `mount-link-stopped` and `stopped-variable-target`.  
   **Expect:** `sensitive_request_refused` naming the property, and no start; for the link `invalid_input` with outcome `failed` and a record in state `failed`.
7. **Do:** Run `up-cancelled-privileged` and `up-failed-privileged`: `up` creates a privileged container and is then cancelled or exits 1.  
   **Expect:** `partial`, `postcondition_failed` naming the property; the container is stopped and kept.

**Evidence:** Booleans per case; counts of `stop` and `up` calls.

### J-LC-46: Protected paths and build sources

**Kind:** offline. **Verifies:** LC-366.

1. **Do:** Run `protected-policy-file`, `protected-policy-parent`, `protected-record-store`, `protected-record-parent`, `protected-launcher-dir`, `protected-socket`, `protected-link`, `protected-variable-default`, `protected-agent-socket-twin`, `mount-key-case`, `mount-quoted`, `mount-key-repeated`, `protected-socket-variable-target` with `build`, `up` and `rebuild`, with `--yes` and every grant.  
   **Expect:** `sensitive_request_refused` before any child; a neighbour of a protected file and the twins run.
2. **Do:** Run `protected-secret-source`, `protected-ssh-socket`, `protected-compose-secret`, `protected-secret-id`, `protected-secret-id-type-env`, `protected-secret-key-case`, `protected-secret-quoted`, `protected-secret-substituted`.  
   **Expect:** `sensitive_request_refused`; the twins, with an ordinary source, need at most the confirmation of their class.
3. **Do:** Mount the folder of a link to an executable of the policy, and give each case of `fixtures/protected/macos-mounts.json` to the mount rules.  
   **Expect:** `sensitive_request_refused` for the folder of the link, and each case is refused or accepted as it states.

**Evidence:** Booleans per case and operation; no policy path or secret value in any sink.

### J-LC-47: Writers are paused while the root is read

**Kind:** offline. **Verifies:** LC-030, LC-031, LC-049, LC-103, LC-104, LC-120, LC-131, LC-142, LC-143, LC-145, LC-164, LC-183, LC-343, LC-370, LC-372, LC-373, LC-374, LC-375, LC-371.
**Scenarios:** `fixtures/scenarios/s23-build-paused.json`, `fixtures/scenarios/s27-unpause-fails-then-reconciled.json`, `fixtures/scenarios/s29-up-foreign-writer.json`, `fixtures/scenarios/s30-rebuild-paused.json`.

1. **Do:** Run S23: `build` while the primary runs.  
   **Expect:** Calls: discovery twice, the list of running containers, `pause`, inspect, `image ls`, `build`, `unpause`, inspect, `image inspect`; one line on stderr before the pause and one after the unpause; record with `delegatedCall` and no `pausedContainers` at the end (r39).
2. **Do:** Run S30: `rebuild` while the primary runs.  
   **Expect:** The order of `sequences.rebuild`; `read-configuration` and `build` happen while paused; the old container is running again before it is stopped; the summary says the workspace is frozen.
3. **Do:** Run `pause-build`, `pause-build-fails`, `pause-cancelled`, `pause-rebuild`, `pause-already-paused`, `pause-timeout`.  
   **Expect:** Every container that aibox paused is running afterwards, also after failure, cancellation and time limit; a container paused before stays paused and is not named in `pausedContainers`.
4. **Do:** Run S27: the first `unpause` fails, then `aibox stop`.  
   **Expect:** `partial`, `postcondition_failed` naming the ID and `<runtime> unpause <ID>` (r45); the record stays `executing`; the stop unpauses first, inspects, then stops, with `interrupted_operation_reconciled` (r46).
5. **Do:** Run `pause-unpause-fails`, `pause-unpause-repaired`, `pause-crash`, `pause-crash-stop`, `pause-crash-remove`, `pause-crash-rebuild`, `pause-crash-status`.  
   **Expect:** As the case states. `status` prints `paused: <ID> (unpause: ...)` and makes no mutating call; where it refuses the definition the line is appended to the error message with `may be paused`. No container is unpaused because a terminal record lists it.
6. **Do:** Run S29, then `pause-foreign-writer`, `pause-foreign-volume`, `pause-container-gone`, `pause-list-unreadable`.  
   **Expect:** `refused`, `unsupported_state` naming the container before any delegated call (r48); everything paused is unpaused; a read-only mount, a plain volume and a vanished container pass.
7. **Do:** Run `pause-late-change`, `pause-rebuild-change-at-stop`.  
   **Expect:** `input_changed` before the delegated call; after the stop, `partial` with `postcondition_failed`, no `rm`, the stopped members kept.
8. **Do:** Run `pause-refusal-unpause-fails`.  
   **Expect:** `partial` with `postcondition_failed` and empty `completedEffects` and `unknownEffects`; the message names the ID, the unpause command and `input_changed`; the record stays `authorized` with `pausedContainers`.
9. **Do:** Run `pause-member-volume-binds-root`: a running sidecar writes the root through a volume whose driver options bind it.  
   **Expect:** `unsupported_state` before `up`; the twin with a plain volume runs.
10. **Do:** Run `rebuild-unfrozen-lockfile`: the fake `build` of `rebuild --no-frozen-lockfile` writes the lockfile.  
   **Expect:** `partial`, `postcondition_failed`, no `rm`, the stopped members kept; the message names `aibox build --no-frozen-lockfile`.

**Evidence:** Booleans per case; counts of `pause` and `unpause` (equal in every case that does not fail an unpause).

### J-LC-48: A sidecar runs and the primary does not

**Kind:** offline. **Verifies:** LC-221, LC-340, LC-355, LC-371, LC-376.
**Scenarios:** `fixtures/scenarios/s26-compose-sidecar-primary-absent.json`.

1. **Do:** Run S26, step `up`: only the recorded sidecar runs, with a writable bind of the root.  
   **Expect:** `refused`, `unsupported_state` (r42); the message names `aibox stop --resource-id <recorded primary ID>`; no `pause`, no `up`.
2. **Do:** S26, step `stop-without-id`.  
   **Expect:** `identity_changed` (r43): there is no primary to discover.
3. **Do:** S26, step `stop`.  
   **Expect:** `succeeded` (r44): the sidecar is stopped, nothing else.
4. **Do:** Run `stop --resource-id <another ID>` in the same state.  
   **Expect:** `identity_changed`, no mutating call.
5. **Do:** Run `pause-sidecar-up` with the primary present and stopped.  
   **Expect:** The message names `aibox stop`; after it `up` runs.
6. **Do:** Repeat step 1 with no record that holds a primary ID.  
   **Expect:** The message names `<runtime> stop <full ID>` of each running member that can write. A sidecar that no record lists gives `ambiguous_environment` as before.
7. **Do:** Run `project-listing-under-lock`: the Compose project holds a container that is not proven, and no record names containers.  
   **Expect:** `ambiguous_environment` from the listing under the lock, record `refused`, no `up`; where a record names containers, the listing is made before the lock too.

**Evidence:** Booleans per message form; counts of mutating calls.

### J-LC-49: Changed input is confirmed again

**Kind:** offline. **Verifies:** LC-082, LC-135, LC-368, LC-103, LC-383, LC-376.

1. **Do:** Run `changed-edit`, `changed-after-stop`, `changed-after-remove`, `changed-no-record`, `changed-confirmed-once`, `changed-env-hidden` without a terminal and without `--yes`.  
   **Expect:** `not_authorized`, no delegated call, no record; the message names the changed files; the twins run. In `changed-running-up`, `up --no-input` of the running container gives `rebuild_required` and no delegated call.
2. **Do:** Under a pseudo-terminal change the Dockerfile after a successful `up` and run `build`.  
   **Expect:** The summary lists the changed file and, as not compared, every file recorded with null; after the first 12 hexadecimal digits of the input digest are typed, the build runs, and a second `build` asks nothing.
3. **Do:** Name a changed file with U+202E and an escape character in its name.  
   **Expect:** The summary shows `\u{202E}` and `\u{001B}`; no such character reaches the terminal.
4. **Do:** Run `changed-under-lock` and `grant-under-lock`: the primary runs at the discovery before the lock and has exited at the one under it. Run `summary-sidecar-exits`, and `rebuild --yes` once after a crash that left the member paused.  
   **Expect:** `not_authorized`, record `refused`, no `pause`, no delegated call, no hook marker; the message names the container, its two states and the command to go on. With `--yes` and the digest the first run ends in the same way, because the written summary shows the container as running, and the next run succeeds. `summary-sidecar-exits` is `not_authorized` where the primary exits; where the sidecar exits, and after the crash, `rebuild --yes` runs.
5. **Do:** Run `confirmed-other-summary`: `--yes` with the digest, a definition with a hook, and the primary exits between the written summary and the discovery under the lock.  
   **Expect:** `not_authorized`, record `refused`, no hook marker; the summary on standard error held the hook command; the twin, without the change, runs.
6. **Do:** Run `changed-loose-member`: only a sidecar exists, which an older record without `delegatedCall` names.  
   **Expect:** `not_authorized` with `--no-input`; without the sidecar `up` runs.

**Evidence:** Booleans per case; counts of prompts.

### J-LC-50: Variables, build options and `runArgs`

**Kind:** offline. **Verifies:** LC-073, LC-334, LC-335, LC-369, LC-332, LC-379, LC-380, LC-387, LC-389, LC-074.

1. **Do:** Run `variable-compose-file`, `variable-build-context`, `variable-dockerfile`, `variable-compose-source`, `variable-compose-escape`, `variable-compose-build-context`, `variable-compose-cache-from`, `variable-compose-build-short`, `variable-compose-build-privileged`, `variable-before-privileged`, `compose-network-variable`.  
   **Expect:** `unsupported_definition` naming file and key, no value, no child, and no file named by the value is read; the twins (`$$`, literal values) run.
2. **Do:** Run `build-option-output`, `build-option-iidfile`, `build-option-build-context`, `build-option-network-host`, `build-option-allow`, `build-option-target`, `build-cache-from`, `build-compose-cache-from`.  
   **Expect:** `sensitive_request_refused` before any child.
3. **Do:** Run `runargs-pid-container`, `runargs-network-container`, `runargs-network-long-form`, `runargs-volumes-from`, `runargs-variable-flag`, `runargs-restart`, `variable-runargs-network`, `variable-runargs-pid`, `variable-runargs-flag`.  
   **Expect:** As the case states.
4. **Do:** Run `compose-pid-container`, `compose-ipc-container`, `compose-network-host-name`, `compose-network-default-host`, `compose-network-external-name`, `compose-network-hex`, `compose-network-hex-id`, `compose-post-start-privileged`, `compose-pre-stop-privileged`, `compose-gpu-reservation`, `compose-build-privileged-yes`, `compose-build-privileged-other`.  
   **Expect:** As the case states; no child for a refusal.
5. **Do:** With two Compose files in different folders, a `driver_opts.device` and an extended file, run `compose-first-folder`, `compose-extends-own-folder`, `compose-device-home-protected`, `compose-device-relative-protected`.  
   **Expect:** As the case states. The paths of the second file are those below the folder of the first; only the content of the extended file uses its own folder.
6. **Do:** Run `compose-volume-drive-letter`, `compose-volume-fields` and `compose-volume-braces`.  
   **Expect:** `unsupported_definition` naming file, service and key, no child; the twins run.
7. **Do:** Run `runservices-option`, `runservices-undeclared` and `image-option`.  
   **Expect:** `unsupported_definition`, no child; the twins run and the pinned CLI is given no value that starts with `-`.
8. **Do:** Run the cases `written-*` (`written-target-variable` and `written-ordinary-values` among them) and `compose-device-unresolved`.  
   **Expect:** `unsupported_definition` naming the member, never its value, and no child; no confirmation changes it; the twins run. `written-cap-add` and `written-security-opt` are `sensitive_request_refused` (LC-074 comes first) and have no twin. `fixtures/cli-generated/compose-override.json` shows what the pinned CLI writes for three of them.
9. **Do:** Without a Feature, run `base-label-next-line-character`, `base-label-form`, `base-label-from-heredoc`, `written-version-comment-next-line`, `written-version-behind-space`, `written-primary-image`, `written-compose-mount-characters`.  
   **Expect:** `unsupported_definition` with no `build` and no `up`; the twins run.
10. **Do:** Run `line-end-separator-in-value`, `line-end-paragraph-separator-in-command`, `line-end-in-extension-key`, `line-end-carriage-return`, `line-end-from-env-file`, `line-end-from-env-escape`, `line-end-from-dot-env`.  
   **Expect:** `unsupported_definition` naming the file and the code point, with no `build` and no `up`; the twins run.

**Evidence:** Booleans per case. The classification itself is verified by the journeys of credential-transfer@v3.

### J-LC-51: Text from children and project files is made harmless

**Kind:** offline. **Verifies:** LC-203, LC-377.

1. **Do:** Make the fake `build` fail with standard error that holds a canary secret split by an escape sequence.  
   **Expect:** The canary is in no sink, in `stderrTail` neither whole nor joined.
2. **Do:** The same with coloured text without a secret.  
   **Expect:** The words are kept; the escape sequences are gone in events and human output.
3. **Do:** Make the output hold C0, C1 and Cf characters (U+202E among them) and line breaks.  
   **Expect:** No log event or human line holds them; the line breaks that aibox writes itself stay.
4. **Do:** Run with output longer than the 2048-character cut where a secret crosses the cut.  
   **Expect:** No part of the secret appears.

**Evidence:** Booleans per sink.

### J-LC-52: Records of an older aibox, and a downgrade

**Kind:** offline. **Verifies:** LC-378.

1. **Do:** Seed the store with the record fixtures of version 2 and run `status`, `operation status` and `up`.  
   **Expect:** Each is read; the home creator and removal proofs still hold; no record is rewritten.
2. **Do:** With such records and an existing container, run `build` without a terminal.  
   **Expect:** `not_authorized` once (LC-368, no earlier delegated run recorded); with `--yes --expected-input-digest <D>` it runs; with no container the first `up` asks nothing.
3. **Do:** Validate `fixtures/records/record.executing-paused.json` against the record schema of version 2.  
   **Expect:** It is invalid: an older aibox refuses it, as `compatibility.downgrade` says.
4. **Do:** Search the documentation for the downgrade statement.  
   **Expect:** `recovery.md` states what `compatibility.downgrade` says.

**Evidence:** Counts of records read; booleans.

### J-LC-53: The checks on a real engine

**Kind:** host. **Verifies:** LC-361, LC-364, LC-370.

1. **Do:** On the disposable host run `up` for a definition with a local Feature and one with a registry image whose metadata adds a mount; then for a harmless registry image and Feature.  
   **Expect:** The first two are refused before a container exists; the third runs; `mergedConfiguration` held every mount and property that `docker inspect` reports (premise P9).
2. **Do:** Run `build` while a marker process in the workspace writes to the root.  
   **Expect:** The recorder shows `pause` and `unpause` around the build; the container is running afterwards and the process continued.
3. **Do:** Compare `docker inspect` of the created container with the property names of `forbiddenRuntime`.  
   **Expect:** Each member aibox reads exists under that name; the harmless container has none of them.

**Evidence:** Booleans per check; counts of pause and unpause calls.

### J-LC-54: Host hooks run only after approval

**Kind:** offline. **Verifies:** LC-070, LC-072, LC-075, LC-082, LC-384.

**Setup:** The fake `up` runs the `initializeCommand` of the configuration in the project folder, as the pinned CLI does; the hook of a case writes a marker file outside the root.

1. **Do:** Run `hook-devcontainer`, `hook-string`, `hook-compose` and `hook-flag` of `fixtures/attacks.json`.  
   **Expect:** Without approval `not_authorized`, no delegated call and no marker; with `--yes` and the digest the marker exists after `up`.
2. **Do:** Run `hook-changed`, `hook-file-changed`, `hook-file-variable`, `hook-file-cd`, `hook-file-array-space`, `hook-file-quoted-space`.  
   **Expect:** After a change of the command or of a named file the next `up` is `not_authorized`; after a change of an unnamed file it runs without a new approval.
3. **Do:** Run `hook-build-is-no-approval`.  
   **Expect:** `build` succeeds and leaves no marker; the following `up` still needs the approval.
4. **Do:** Run `hook-grant` and `hook-grant-covers-cli`.  
   **Expect:** `not_authorized` with `allowHostHooks` false; success with true. After an approved CLI `up`, a `stop` and the removal of the container, `start_environment` for the unchanged definition is still `not_authorized` with false. In the other direction, after a start by a grant a CLI `up` of the same digest needs no approval, and one after an edit of a named file is `not_authorized`.
5. **Do:** Put an escape character and U+202E into the command and run `up` under a pseudo-terminal.  
   **Expect:** Both are shown as visible escapes; no result, record or log event holds the command.
6. **Do:** Run `hook-yes-shows-command`, `hook-file-link` and `hook-creates-source`.  
   **Expect:** With `--yes` standard error holds the summary with the complete command before the first child call, and the files that were found or that none was found. A link gives `invalid_input`. An absent bind source that the hook would create gives `invalid_input` before the hook runs, with a message that says the path has to be created.
7. **Do:** Run `hook-too-long` and, under a pseudo-terminal, `summary-escapes`.  
   **Expect:** A command of 16385 bytes is `unsupported_definition` with no child; one of 16384 bytes is shown complete. A container name with U+202E is shown as `\u{202E}`.

**Evidence:** Booleans per case; marker present or absent.
