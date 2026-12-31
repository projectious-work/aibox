# READINGS: how the specification was read (V1-18 tests track)

Written from `docs/specs/workspace-review/v1` only; moved to `docs/specs/workspace-review/v2` on 2026-12-19 (the integration owner's version 2 states SD-9 to SD-13 and the readings RV-R15, RV-R20 and the SD-11 reading below). The product code was never read. Precedence: schemas > interfaces.json > requirements.md > journeys.md > fixtures.

## Readings

* **RV-R1** Where the contract names terminal-workspace@v2 the suite reads @v3 (only the background-work attention was added). Used for the keymap fixtures of J-RV-16.
* **RV-R2** `sshAliases` in the marker `feature.json` is the option string `alias=host,alias=host`, as the Feature option is.
* **RV-R3** The PATH of git children is the root-prefixed tool search path joined by colons (`R/usr/local/bin:R/usr/bin:R/bin`).
* **RV-R4** `include_path_mismatch` is read from `R/etc/gitconfig`: its `include.path` values against `~/.config/aibox/review/current/gitconfig`.
* **RV-R5** A fake `less` exists in every root, because the doctor goldens do not say whether `less` is present.
* **RV-R6** For `--format json` of `diff` the `pager` member is checked against the schema enum only; the pager decision is checked by the programs started.
* **RV-R7** (closed in round 1) The byte equality of the registry of `aibox` operations is compared live by J-RV-18 on the host (`registry_equal_with_and_without_feature`: the MCP `tools/list` and the CLI `--help` of a project with and of one without the Feature). J-RV-08 of this suite, which has no `aibox` executable, checks the names of operator-interface@v3 only.
* **RV-R8** The invalid theme inputs `colour-*` and `bold-not-boolean` cannot be reached through `selection.json` (colours and bold flags come from the embedded catalog); only `id-injection` and `mode-auto` are driven.
* **RV-R9** The recovery shell is a non-login interactive bash; the profile hook is read by login shells only.
* **RV-R10** The gate image runs as root: mode-0000 and read-only proofs are weak there; they are recorded, not relied on. `unshare -n` is used only if it works.
* **RV-R11** The installation seams of J-RV-15 are not named by the contract. The suite follows V1-12: `AIBOX_FEATURE_ROOT` and the fakes of `features/test/fakes`; the Feature is a staged copy whose `pins.json` is the shipped one with one entry set to `unverified`, which must be refused with `AIBOX_FEATURE_VERIFICATION_FAILED`. The shipped pins are `verified` since the host run J-RV-19 at c55a370e.
* **RV-R12** The profile hook is found as `aibox-review.sh` below `features/src/workspace/review`.
* **RV-R13** Repositories without a remote get `remote.origin.url = http://127.0.0.1:1/o/r.git`, so that no test can reach a real host.
* **RV-R14** `--format json` is probed on `pr fetch` and `dash` only opportunistically (see SD-1).
* **RH-1** The host verifier builds the helper from `./cmd/aibox-review` (the contract names the executable, not its command directory). If the directory is named otherwise, change `PRODUCT_BINARY_CMD` in `scripts/verify-v1-18-host.py`.
* **RH-2** The collisions `C-l`/`C-k` of lazygit are observed in the host run and recorded in diagnostics only: the evidence schema has no enum value for them. The premises U9 likewise.
* **RH-3** "Equal as environment-lifecycle@v2 says" is read as: equal in every member except the request id, the initiator, the evidence and the identifiers of the environment (`normal()` in the verifier).
* **RH-4** For J-RV-20 the removal of the variable is a restart of the container without `GH_TOKEN` in the environment of `aibox up`; `remoteEnv` of the adapted example then resolves to an empty value.
* **RV-R15** (J-RV-10, RV-091) Closed by workspace-review@v2 (SD-9, change C-3): `interfaces.json` `doctor.gitReads` states that besides the version probes doctor starts only `git rev-parse`, `git config` and `git remote`, read-only, with the prefix of RV-012. This is a statement of the specification, no longer a reading.
* **RV-R16** (J-RV-11, RV-065) `web` accepts only GitHub hosts (RV-061), so the remote with a credential for RV-065 names `github.com`; nothing fetches from it.
* **RV-R17** (J-RV-15) The frozen Features are compared with `ACCEPTANCE_FROZEN_BASE` (a commit; default `origin/main`, then `main`): V1-18 can be built on a branch that main has not merged yet.
* **RV-R18** (J-RV-15) A comment of the profile hook that says "no BROWSER" sets nothing: the check reads the lines that are not comments.
* **RV-R19** (J-RV-14, RV-087, RV-088) A native file that appears leaves the generated files as they were: `changed` is false (RV-088); that `--if-stale` rendered is read from doctor, whose `render_stale` finding goes away.
* **RV-R20** (J-RV-05, RV-018) Closed by workspace-review@v2 (SD-10, change C-4): `git diff` rewrites the stat data of a stat-dirty index even with `--no-optional-locks` (git 2.47.3); RV-018 states the equality that holds. The suite proves the byte equality on a refreshed index and repeats every command in a copy whose tracked files were touched: every byte but the `.git/index` bytes is equal and the index lists the same paths, modes and object ids.
* **RV-R21** (J-RV-03, RV-021) The text of `status` lists unmerged paths only (RV-016); `\xNN` for control characters is read from `diff --stat`, which lists every changed path.
* **RV-R22** (J-RV-15, RV-095) "A comment" is any comment of the example; the generated example carries it in its header.
* **RV-R23** (J-RV-09, RV-123) The release binary has no seam, so it finds `gh-dash` only at `/usr/local/lib/aibox/review/gh-dash`: the one proof that the release binary asks the terminal and not the answer file copies the fake there for the duration of that case (the gate image is a throw-away container running as root; the file is never replaced, always removed; a lock serialises J-RV-09 and J-RV-15, which needs the path empty).
* **RV-R24** (J-RV-01, RV-052, SD-6) The suite validator resolves the `$ref` of `log-event.schema.json` to the schema of settings-and-logging; five events that violate only that base schema are rejected, and `tools/crosscheck-log.py` repeats the validation of real `review.log` lines with `jsonschema` and `referencing`.

## Spec defects

* **SD-1** (RV-022, J-RV-06, J-RV-09) `pr fetch` and `dash` have no `--format` in the synopsis, yet RV-022 and the journeys expect error objects (`invalid_input`, `repository_config_unsafe`, `write_not_authorized`), and the stderr texts of the fixtures carry no code token. The suite checks exit codes and message content, probes `--format json` without failing a usage_error exit 2, and reads the reason of a dash refusal from the log.
* **SD-2** (RV-120, J-RV-05, J-RV-08) "fake gh and gh-dash not started" contradicts RV-090/091, where `doctor` runs the version probes of `gh` and `gh-dash`. The suite counts a call whose argv is exactly `["--version"]` as a probe.
* **SD-3** (J-RV-14 and `interfaces.json` `render.refusal`) journeys.md says that a `current` link to a foreign directory is refused with `target_not_owned`; interfaces.json excludes `current` from the symlink refusal and prevails. The suite asserts only that the foreign directory is left untouched.
* Candidates: the string-typed `pr-text` case of `fixtures/web/urls.json` is not runnable from a command line; the doctor golden `git-absent` expects `pager: less` without stating that `less` exists; `docs/required.json` and journeys.md do not say how a page "names the specification" (the suite looks for the text `workspace-review@v2`).

* **SD-9** (RV-091 against `credentials.detection`) closed by workspace-review@v2 C-3 (`doctor.gitReads`); the suite follows the statement.
* **SD-10** (RV-018 against `tasks.gitInvocation`) closed by workspace-review@v2 C-4; the suite follows the statement (RV-R20).
* **SD-11** (RV-012 `diffFlags` against RV-013) closed by workspace-review@v2 C-5 (`tasks.gitInvocation.colorFlag`): `--color=always` is on the content child only on a terminal and on the summary children (`--raw`, `--numstat`, which git never colours) in every run. J-RV-02 checks both runs and the equality of the summaries.
* **SD-12** (premise U1, lazygit 0.66.2 renamed `git.pagers` to `git.diffRenderers` and `pager` to `command` and rewrote the file at its start) closed by workspace-review@v2 C-1 and RV-125: the renderer writes the names that lazygit 0.66.2 writes itself. J-RV-13 starts the real lazygit with every generated file and compares the SHA-256 before and after, then runs `render` (`changed` false); J-RV-19 repeats it on the host.
* **SD-13** (premise U10, lazygit 0.66.2 exits 1 for a listed file that is missing, a directory or a dangling link) closed by workspace-review@v2 C-2 and RV-126: the hook and `aibox-review lazygit` render first and list only regular files or links to one, and leave `LG_CONFIG_FILE` unset where neither exists. J-RV-14 covers the cases, J-RV-13 proves the exit status 1 of the real lazygit for a missing file.

## What was run

* The unit tests pass in the gate image. A dead product (every command exits 70) fails every product journey J-RV-02 to J-RV-14 through checks, with no harness exception.
* The whole suite against the real products (integration of V1-18, 2026-12-19): the first run failed 14 journeys; the causes and their repairs are in the dev note and in `reviews/v118-int1-triage.md`; after the repairs J-RV-01 to J-RV-17 pass (see the logbook of the dev note for the commit).
* Mutants of the security boundary: `mutate.py` breaks a scratch copy of the product (environment allowlist, each group of the repository denylist, the redaction, the write classification, the typed acknowledgement, the no-network rule) and runs the suite; a hang or a timeout counts as not caught. The first pass found four boundary gaps that no check caught (the worktree scope of the denylist, the redaction of a URL query, a fetch from `status`, and the plain `protocol.allow` key); each got a check (J-RV-04, J-RV-05, J-RV-06). Three mutants were equivalent (`--includes` is the default of `git config --list`, the plain `protocol.allow` is listed twice, an opened answer file is unreachable while `answerFile()` is empty); they were replaced by `--no-includes`, by removing both forms and by a release seam that builds its name at run time, which the suite catches.
* The host journeys were run only through `--selftest` (fixtures). They have not run on Docker.

## Verification round 1 (2026-12-19)

* **RV-R27** (J-RV-04, RV-128) The hazard cases of `fixtures/diff/hazards.json` run the RELEASE build against real git (`rv18/hazards.py`). A case that has a protection also has a negative control: the harness runs git alone, without the protection, on the same repository, and the case fails unless the marker, the connection or the changed ref shows up there. The hostile program is a script that writes a file below the marker directory of the world.
* **RV-R28** (J-RV-04, RV-023) Git itself refuses some of the hostile configurations of the cases when a command line carries them, so they are written into the configuration file of the repository (a remote URL of more than 1 MiB, a padding of more than 8 MiB).
* **RV-R29** (J-RV-06, RV-019) `git fetch` prunes only inside the namespaces of the refspecs it is given. With the explicit refspec of `pr fetch` the pruning settings are therefore defence in depth; the negative control shows them with the configured refspec (`git fetch --prune --prune-tags origin`).
* **RV-R30** (J-RV-06, RV-019) `remote.<name>.followRemoteHEAD` exists from git 2.48; in the gate image (git 2.47.3) the setting has no effect, the argv still carries it, and the case records that its control cannot be shown there.
* **RV-R31** (J-RV-10, RV-025) The version probes of doctor run with the environment of tasks.gitInvocation (interfaces.json `versionProbe`), and so carry `GIT_NO_LAZY_FETCH=1` also for delta, lazygit, gh and gh-dash; J-RV-10 expects it.
* **RV-R32** (J-RV-18 to J-RV-20) The self-test of the host verifier runs the command layer of `ReviewHost` against a stand-in `docker exec` (a local `sh -c` without a terminal, only the variables named with `-e`, a login `bash -lic` that writes its job-control messages to standard error). It cannot show that Docker behaves so; the host run does.

## Open work

* Run `run-host.sh` on a disposable host (J-RV-18 to J-RV-20), then set the pins `verified`.

## workspace-review@v2 (2026-12-19)

* **RV-R25** (J-RV-13, RV-125) The check with the real lazygit finds the binary on `PATH`, in `AIBOX_ACCEPTANCE_LAZYGIT` or at `/opt/lazygit/lazygit` (the gate image `localhost/aibox-docs-build:v118`); it needs tmux. Where either is missing the check fails with a named check; it is never skipped. The diff renderer that the generated file names is a pass-through `delta` on the `PATH` of lazygit.
* **RV-R26** (J-RV-14, RV-087, RV-126) The hook is run as an interactive login shell that sources the file; "render first" is shown by a home in which no generation exists before the first login: the list of that login names the generated file that its own render made. A render that fails or hangs does not stop the list: the files that exist are listed, and the variable stays unset where none exists.

## workspace-review@v3 (2026-12-24)

The version in force. It replaces SD-10 and reading RV-R20: no task writes the index, the stat data of a stat-dirty index included, because
every `git diff` child reads a private copy (`tasks.gitInvocation.privateIndex`). J-RV-05 asserts that every byte of the git directory stays
equal, also through a linked index.
