# READINGS: how the specification was read (V1-18 tests track)

Written from `spec/workspace-review/v1` only. The product code was never read. Precedence: schemas > interfaces.json > requirements.md > journeys.md > fixtures.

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

## Spec defects

* **SD-1** (RV-022, J-RV-06, J-RV-09) `pr fetch` and `dash` have no `--format` in the synopsis, yet RV-022 and the journeys expect error objects (`invalid_input`, `repository_config_unsafe`, `write_not_authorized`), and the stderr texts of the fixtures carry no code token. The suite checks exit codes and message content, probes `--format json` without failing a usage_error exit 2, and reads the reason of a dash refusal from the log.
* **SD-2** (RV-120, J-RV-05, J-RV-08) "fake gh and gh-dash not started" contradicts RV-090/091, where `doctor` runs the version probes of `gh` and `gh-dash`. The suite counts a call whose argv is exactly `["--version"]` as a probe.
* **SD-3** (J-RV-14 and `interfaces.json` `render.refusal`) journeys.md says that a `current` link to a foreign directory is refused with `target_not_owned`; interfaces.json excludes `current` from the symlink refusal and prevails. The suite asserts only that the foreign directory is left untouched.
* Candidates: the string-typed `pr-text` case of `fixtures/web/urls.json` is not runnable from a command line; the doctor golden `git-absent` expects `pager: less` without stating that `less` exists; `docs/required.json` and journeys.md do not say how a page "names the specification" (the suite looks for the text `workspace-review@v1`).

## What was run

* The unit tests (18) pass in the gate image. A dead product (every command exits 70) fails every product journey J-RV-02 to J-RV-14 through checks, with no harness exception.
* J-RV-01 against this checkout: the contract checks pass; `check-specs --base origin/main` cannot run in this clone (no `origin`), recorded as a missing input.
* J-RV-07 with the classify stand-in passes; with a wrong class it fails.
* The product was not run: no journey has been shown to pass against it.
* The host journeys were run only through `--selftest` (fixtures). They have not run on Docker.

## Open work

* Run the whole suite against the real `rvtest` and release builds and repair checks that rest on a wrong reading (the suite was written blind; expect corrections to fixture shapes of `j_diff`, `j_boundary`, `j_web`).
* J-RV-15 install checks use `features/test/fakes` and `AIBOX_FEATURE_ROOT` (RV-R11); adjust to the seam the implementation exposes.
* J-RV-17 reads the pages when they exist; until then it fails with named missing files.
* Run `run-host.sh` on a disposable host (J-RV-18 to J-RV-20), then set the pins `verified`.
