# READINGS: how the specification was read (V1-18 tests track)

Written from `spec/workspace-review/v2` only. The product code was never read. Precedence: schemas > interfaces.json > requirements.md > journeys.md > fixtures.

## Readings

* **RV-R1** Where the contract names terminal-workspace@v2 the suite reads @v3 (only the background-work attention was added). Used for the keymap fixtures of J-RV-16.
* **RV-R2** `sshAliases` in the marker `feature.json` is the option string `alias=host,alias=host`, as the Feature option is.
* **RV-R3** The PATH of git children is the root-prefixed tool search path joined by colons (`R/usr/local/bin:R/usr/bin:R/bin`).
* **RV-R4** `include_path_mismatch` is read from `R/etc/gitconfig`: its `include.path` values against `~/.config/aibox/review/current/gitconfig`.
* **RV-R5** A fake `less` exists in every root, because the doctor goldens do not say whether `less` is present.
* **RV-R6** For `--format json` of `diff` the `pager` member is checked against the schema enum only; the pager decision is checked by the programs started.
* **RV-R7** The byte equality of the registry of `aibox` operations (J-RV-08) needs the `aibox` executable, which the suite does not receive. The suite checks the names in operator-interface@v3; the live comparison is part of J-RV-18 on the host.
* **RV-R8** The invalid theme inputs `colour-*` and `bold-not-boolean` cannot be reached through `selection.json` (colours and bold flags come from the embedded catalog); only `id-injection` and `mode-auto` are driven.
* **RV-R9** The recovery shell is a non-login interactive bash; the profile hook is read by login shells only.
* **RV-R10** The gate image runs as root: mode-0000 and read-only proofs are weak there; they are recorded, not relied on. `unshare -n` is used only if it works.
* **RV-R11** The installation seams of J-RV-15 are not named by the contract. The suite follows V1-12: `AIBOX_FEATURE_ROOT` and the fakes of `features/test/fakes`; the pins file is the shipped (unverified) one, which must be refused with `AIBOX_FEATURE_VERIFICATION_FAILED`.
* **RV-R12** The profile hook is found as `aibox-review.sh` below `features/src/workspace/review`.
* **RV-R13** Repositories without a remote get `remote.origin.url = http://127.0.0.1:1/o/r.git`, so that no test can reach a real host.
* **RV-R14** `--format json` is probed on `pr fetch` and `dash` only opportunistically (see SD-1).
* **RH-1** The host verifier builds the helper from `./cmd/aibox-review` (the contract names the executable, not its command directory). If the directory is named otherwise, change `PRODUCT_BINARY_CMD` in `scripts/verify-v1-18-host.py`.
* **RH-2** The collisions `C-l`/`C-k` of lazygit are observed in the host run and recorded in diagnostics only: the evidence schema has no enum value for them. The premises U9 likewise.
* **RH-3** "Equal as environment-lifecycle@v2 says" is read as: equal in every member except the request id, the initiator, the evidence and the identifiers of the environment (`normal()` in the verifier).
* **RH-4** For J-RV-20 the removal of the variable is a restart of the container without `GH_TOKEN` in the environment of `aibox up`; `remoteEnv` of the adapted example then resolves to an empty value.
* **RV-R15** (J-RV-10, RV-091, spec defect SD-9) `interfaces.json` `credentials.detection` has doctor read the git configuration (`git config --get-all`) and the repository state, while RV-091 allows "no tool other than the version probes". The interface prevails (schemas > interfaces.json > requirements): the git children of doctor are the version probe and the read-only subcommands `rev-parse`, `config` and `remote` with the prefix of RV-012; every other tool is started only with `--version`.
* **RV-R16** (J-RV-11, RV-065) `web` accepts only GitHub hosts (RV-061), so the remote with a credential for RV-065 names `github.com`; nothing fetches from it.
* **RV-R17** (J-RV-15) The frozen Features are compared with `ACCEPTANCE_FROZEN_BASE` (a commit; default `origin/main`, then `main`): V1-18 can be built on a branch that main has not merged yet.
* **RV-R18** (J-RV-15) A comment of the profile hook that says "no BROWSER" sets nothing: the check reads the lines that are not comments.
* **RV-R19** (J-RV-14, RV-087, RV-088) A native file that appears leaves the generated files as they were: `changed` is false (RV-088); that `--if-stale` rendered is read from doctor, whose `render_stale` finding goes away.
* **RV-R20** (J-RV-05, RV-018, spec defect SD-10) `git diff` of the frozen argument prefix rewrites the stat data of a stat-dirty index even with `--no-optional-locks` (git 2.47.3), so "no index refresh" cannot hold for T1, T3 and T4 in such a repository. The byte equality of the whole repository is proved on a refreshed index; a separate case proves, on a stat-dirty index, that every other byte is equal and that the index lists the same paths, modes and object ids.
* **RV-R21** (J-RV-03, RV-021) The text of `status` lists unmerged paths only (RV-016); `\xNN` for control characters is read from `diff --stat`, which lists every changed path.
* **RV-R22** (J-RV-15, RV-095) "A comment" is any comment of the example; the generated example carries it in its header.
* **RV-R23** (J-RV-09, RV-123) The release binary has no seam, so it finds `gh-dash` only at `/usr/local/lib/aibox/review/gh-dash`: the one proof that the release binary asks the terminal and not the answer file copies the fake there for the duration of that case (the gate image is a throw-away container running as root; the file is never replaced, always removed; a lock serialises J-RV-09 and J-RV-15, which needs the path empty).
* **RV-R24** (J-RV-01, RV-052, SD-6) The suite validator resolves the `$ref` of `log-event.schema.json` to the schema of settings-and-logging; five events that violate only that base schema are rejected, and `tools/crosscheck-log.py` repeats the validation of real `review.log` lines with `jsonschema` and `referencing`.

## Spec defects

* **SD-1** (RV-022, J-RV-06, J-RV-09) `pr fetch` and `dash` have no `--format` in the synopsis, yet RV-022 and the journeys expect error objects (`invalid_input`, `repository_config_unsafe`, `write_not_authorized`), and the stderr texts of the fixtures carry no code token. The suite checks exit codes and message content, probes `--format json` without failing a usage_error exit 2, and reads the reason of a dash refusal from the log.
* **SD-2** (RV-120, J-RV-05, J-RV-08) "fake gh and gh-dash not started" contradicts RV-090/091, where `doctor` runs the version probes of `gh` and `gh-dash`. The suite counts a call whose argv is exactly `["--version"]` as a probe.
* **SD-3** (J-RV-14 and `interfaces.json` `render.refusal`) journeys.md says that a `current` link to a foreign directory is refused with `target_not_owned`; interfaces.json excludes `current` from the symlink refusal and prevails. The suite asserts only that the foreign directory is left untouched.
* Candidates: the string-typed `pr-text` case of `fixtures/web/urls.json` is not runnable from a command line; the doctor golden `git-absent` expects `pager: less` without stating that `less` exists; `docs/required.json` and journeys.md do not say how a page "names the specification" (the suite looks for the text `workspace-review@v2`).

* **SD-9** (RV-091 against `credentials.detection`) see RV-R15.
* **SD-10** (RV-018 against `tasks.gitInvocation`) see RV-R20: the contract's `--no-optional-locks` does not keep `git diff` from refreshing the index.
* **SD-11** (RV-012 `diffFlags` against RV-013) `--color=always` is a flag of every diff child in `tasks.gitInvocation`, but RV-013 colours only on a terminal. Read: the content child is coloured on a terminal only; the two summary children (`--raw`, `--numstat`, which git never colours) carry `--color=always` as the other flags of the list.
* **SD-12** (premise U1, found with the pinned lazygit 0.66.2) lazygit 0.66.2 renamed `git.pagers` to `git.diffRenderers` and `pager` to `command`; at start it migrates the file named by `LG_CONFIG_FILE` and **rewrites it** ("Config file saved successfully"). The generated `lazygit.yml` (RV-049, goldens byte for byte) uses the old names, so the first lazygit start changes the generation file, and every later `aibox-review render` refuses with `target_not_owned` ("does not match its manifest", RV-086). The contract cannot be met without a new version of the specification.
* **SD-13** (premise U10, found with lazygit 0.66.2) lazygit exits 1 ("stat ...: no such file or directory") when any file of `LG_CONFIG_FILE` is missing; it creates nothing. RV-087 has the profile hook list the native path "always, whether the file exists or not", so in the default case (no native lazygit file) a plain `lazygit` started from a login shell does not start. The contract's `ifFalse` ("lazygit creates an empty native file") is not what happens. `aibox-review lazygit` (RV-055: native file last "where it exists") is not affected.

## What was run

* The unit tests pass in the gate image. A dead product (every command exits 70) fails every product journey J-RV-02 to J-RV-14 through checks, with no harness exception.
* The whole suite against the real products (integration of V1-18, 2026-12-19): the first run failed 14 journeys; the causes and their repairs are in the dev note and in `reviews/v118-int1-triage.md`; after the repairs J-RV-01 to J-RV-17 pass (see the logbook of the dev note for the commit).
* Mutants of the security boundary: `mutate.py` breaks a scratch copy of the product (environment allowlist, each group of the repository denylist, the redaction, the write classification, the typed acknowledgement, the no-network rule) and runs the suite; a hang or a timeout counts as not caught. The first pass found four boundary gaps that no check caught (the worktree scope of the denylist, the redaction of a URL query, a fetch from `status`, and the plain `protocol.allow` key); each got a check (J-RV-04, J-RV-05, J-RV-06). Three mutants were equivalent (`--includes` is the default of `git config --list`, the plain `protocol.allow` is listed twice, an opened answer file is unreachable while `answerFile()` is empty); they were replaced by `--no-includes`, by removing both forms and by a release seam that builds its name at run time, which the suite catches.
* The host journeys were run only through `--selftest` (fixtures). They have not run on Docker.

## Open work

* Run `run-host.sh` on a disposable host (J-RV-18 to J-RV-20), then set the pins `verified`.
