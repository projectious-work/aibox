# Readings of the V1-12 acceptance suite

Written from `spec/workspace-theme/v1`, `spec/terminal-workspace/v3` and `spec/operator-interface/v3` alone. Where the text leaves room the
suite makes one reading and names it here. Where a requirement and a fixture or journey disagree, the requirement wins. A SPEC DEFECT is
for the owner of the spec to close; the suite follows the reading until then.

## Spec defects

- **TH-D1 (J-TH-09 against TH-091 and `interfaces.json`).** J-TH-09 says the fake aibox receives `refresh --scope tmux --config-path <configPath>`;
  TH-091 and `executables.aibox-theme.runs` say `--config <configPath>`. The requirement wins: `--config`.
- **TH-D2 (TH-025 against `theme-status.schema.json`).** TH-025 and `errors.choice_invalid` say `aibox-theme status` reports an invalid choice file,
  but the status schema is closed (`additionalProperties: false`) and has no member for it. The suite reads it in the text format of status (the
  words `choice_invalid` or `choice` and `invalid`) and requires the JSON status to keep validating.
- **TH-D3 (`testSeams`).** `interfaces.json testSeams` names the build tag `thtest` and two seams but no environment names. See TH-R1.
- **TH-D4 (J-TH-14 and the bashrc block).** The block of `/etc/bash.bashrc` has no specified marker text. The suite looks for a block bounded by
  `# >>> aibox-theme` and `# <<< aibox-theme` (or `# BEGIN aibox-theme` and `# END aibox-theme`) in `install.sh`; where none is found the check fails.
- **TH-D5 (J-TH-14 and the shell init location).** The shipped copies of `aibox-theme.sh` and `init.sh` are found by name below
  `features/src/workspace/theme/`; the spec fixes only their installed paths.
- **TH-D6 (J-TW-29 belongs to V1-13).** The preview part (TW-290 to TW-292) is written into terminal-workspace@v3, but its content is the V1-13 preview
  Feature. The suite tests it as the contract says (J-TW-29, offline) with the seam `AIBOX_TEST_TW_PREVIEW_MARKER_ROOT` (R-PREVIEW-SEAM below).

## Readings

| ID | Reading |
|---|---|
| TH-R1 | Test seams. The marker root of both Features is the shared `AIBOX_TEST_TW_MARKER_ROOT` (it holds `terminal/feature.json` and `theme/feature.json`; TW v3 `delivery.feature.testSeams`). The directory with the `aibox` and `tmux` that `aibox-theme` runs is `AIBOX_TEST_TH_BIN_DIR`, given to `aibox-theme` only (the `aibox` settings loader rejects an unknown `AIBOX_*` name). Products are built with `-tags "twtest thtest"`. |
| TH-R2 | `aibox-theme list --format json` has no schema. The suite takes the variant ids from the first list of objects that carry an `id` (or from `variants`), requires them to equal the 82 of the catalog, and `--family F` to equal that family's variants. |
| TH-R3 | The signal fixtures show outputs only. Reading of the inputs: `recorded` COLORFGBG `0;15`, TERM `xterm-256color`; `rxvt-default` COLORFGBG `15;default;0`; `no-color-empty` NO_COLOR set but empty is `noColor` false; `absent-defaults` TERM unset gives `italic` null. |
| TH-R4 | Emphasis fixtures are mapped to variants by minimum: `standard` minimum is gruvbox-dark, `full` with noneAllowed false is contrast-mono-dark-max, mono-dark covers the `standard` family minimum. `overrideClamp` is observed by differential rendering. |
| TH-R5 | The effective layers: user `settings.json` (`workspace`), project (`customizations.aibox.workspace`), env file (`AIBOX_ENV_FILE`, lines `AIBOX_WORKSPACE__THEME=...`), environment (`AIBOX_WORKSPACE__THEME`). The choice file stands between project and environment (fixtures r08, r09). |
| TH-R6 | J-TH-21 checks `@powerkit_custom_theme_path` against `<generation>/tmux/powerkit-theme.sh` after `set -gF` (U3). U5 needs the pinned PowerKit; without `--powerkit` the suite records a note and J-TH-31 (host) decides. This is a gap, not a pass of U5. |
| TH-R7 | J-TH-23: the confirmation menu of `restart-tools --confirm true` is answered with the keys `n` (No) and `y` (Yes); the spec names the entries Yes and No but no shortcut. The pane `files` is a fake `yazi` (a copy of `sleep` named yazi) with the pane option `@aibox_role=files`; `lnav` is another copy started by command; the shell pane has `yazi 3600` typed into it; "restarted by its wrapper" is observed as a new `#{pane_pid}`. |
| TH-R8 | J-TH-14 sources the shipped `aibox-theme.sh` in an interactive bash on a pty; `starship` is a fake that logs its arguments. The pane case sources the extracted bashrc block with `TMUX` set. `AIBOX_THEME_INIT` points the profile script at the shipped `init.sh` (the installed path is absolute); the init must honour a pre-set path only if it does so itself, otherwise the shipped copy is sourced directly. |
| TH-R9 | J-TH-18 symbolic `XDG_CONFIG_HOME`: accepted with `symlinked_parent` where it resolves to a directory owned by the user and not writable by others (TW-014). |
| TH-R10 | J-TH-13 compares `workspace/runtime` with `origin/main`; builds of `cmd/aibox-theme` with `-tags thtest` run twice for linux/amd64 only (arm64 is covered by the build of the terminal Feature in V1-11). The installer run against fakes of `dpkg`, `curl` and the archive is **not** performed offline (open work). |
| TH-R11 | J-TH-17 reads the built HTML as text: ids must appear in accessible names `<id>: <mode> theme of the family <family>`, colour values and ratios as text, the examples after whitespace normalisation. The v0 site build comparison is left to V1-02's suite (a note in the evidence). |
| TH-R12 | J-TH-02 and the `check-specs --base origin/main` step need refs that a clone without a remote lacks. They fail with `missing input`, never skip. |
| TH-R13 | J-TW-27/28/29 and the changed v3 journeys use `Home.write_theme_marker`, `Home.write_preview_marker` and `Home.write_signals` of the shared sandbox. The preview seam name `AIBOX_TEST_TW_PREVIEW_MARKER_ROOT` is read from TW v3 `delivery.feature.testSeams`. |
| TH-R14 | The hook-input replay (TW-300, TW-301) runs the helper with `STATE --harness H --hook-input` and the case's stdin; `background` is the pane option `@aibox_attention_background` equal to `1`; `stored: false` means the whole fake-tmux state is unchanged and no notification is written; the canary `CANARY-TASK` must be in no option, tmux argument or output. |
| TH-R15 | `fixtures/render/digests.json` does not say how a variant is selected; its generator (`scripts/spec/build-theme-goldens.py`, step 4b) selects it by the choice file (`from: choice`), as r08. J-TH-07 does the same: choice file naming the variant, no theme in the settings. Selecting by `theme` and `mode` in the project settings gives `from: settings` in `selection.json` and a different digest of that file only. |
| TH-R16 | The v0 gallery file of a variant is named after its id, hyphens dropped for `hc` and numbers (`projectious-hcdark.png`, `synthwave84.png`, `vs-code-dark-plus.png`); J-TH-02 compares the ids with hyphens removed, so TH-011 (76 screenshots, six variants without one) is checked as written. |
| TH-R17 | J-TH-01 `check-specs --base origin/main`: `overview.md` says the 91 errors of environment-lifecycle@v2 and harness-state@v2 (their `CHANGES.md` lists directories, the tool wants each file) are upstream and not under this directory. The step passes when the tool exits 0 or every error line names one of those two specs; an error line about any other spec, and an exit without the tool's count line, fails. |
| TH-R18 | A `theme` or `mode` value that fails the settings enum is refused by the settings loader (CFG-021, `invalid_value`) before an operation result exists: exit 2, `aibox: invalid_input: ...` on stderr, empty stdout. J-TH-04 and J-TH-16 read that as the refusal of TH-020/TH-026 and require the message to name the key and the available values (TH-020). A value refused by the usecase (a variant, an emphasis, the prompt) is a JSON result with `error.code` `invalid_input`. |
| TH-R19 | J-TH-18 "the unlisted variables change nothing": `aibox` refuses an `AIBOX_` name that is not registered (CFG-040) and changes nothing; that satisfies "change nothing". `aibox-theme` ignores them (TH-105): its `status`, `list` and `show` output is identical with and without them. The recorder file `bin/calls.jsonl` of the wrappers is the suite's own log and is excluded from "no file changed". |
| TH-R20 | `aibox-theme status` learns that a tmux server runs from `$HOME/.tmux/aibox.sock` (TW-004) and nothing else (it starts no process). A server is a socket that accepts a connection; a socket file without a listener is stale and reads as no server (owner decision of the V1-12 integration). The suite binds a listener (`ThemeHome.listen_server_socket`) wherever a case needs a running server, and a stale socket file (`stale_server_socket`) in J-TH-11. |
| TH-R21 | TH-D4 is closed by running the installer: the block of `/etc/bash.bashrc` is read from the file that `install.sh` writes into a fake root (fakes of `dpkg` and `curl` from `features/test/fakes`, a generated archive, a test pins file through the seam of `install.sh`), as the first line `# >>> ...aibox...theme... >>>` to the matching `# <<< ... <<<`; no marker text is prescribed. J-TH-13 and J-TH-14 stage the package with `scripts/v1-05-features.mjs stage` (node) with stand-in executables; a missing node is a missing input. |
| TH-R22 | J-TH-14 runs bash on a pty with `--login --noprofile --norc -i` (a login shell that reads no `/etc/profile`, which would reset `PATH` and hide the fake `starship`) and sources the installed `profile.d` script itself; the recovery shell and the pane shell are `-i --rcfile` of the block the installer wrote. Bash takes its long options before the short ones. |
| TH-R23 | J-TH-10 "two machines": TW-012 hashes the validated intent, which holds the project name and the pane paths of the session plans, so two runs give equal generation IDs only for the same project path. The second machine is a second sandbox (fresh home, state and markers) whose project is the first one's path. The theme part alone (the files of `generation.themePart.files`) is equal for any project path and is compared in J-TH-15 and J-TH-12. |
| TH-R24 | J-TH-17 counts accessible names as the `aria-label` attributes of the specimens (TH-111: "exactly once"); the gallery page also prints each name as a visible line, which is not a second accessible name. The response examples of `interfaces.json docs.responseExamples` that point to `spec/terminal-workspace/v2/fixtures/results/` are read from there (byte-equal to the v3 files); `fixtures/status/live.json` is read from this spec's `fixtures/`. |
| TH-R25 | The offline-tmux journeys start the server with the session name of the generation's plan (TW-035), so that `sessionRestartRequired` (TW-194) compares the plan with the session it names; press the configured prefix (TW-070, default `C-g`, `C-b` is unbound); and compare `@powerkit_custom_theme_path` after resolving the `current` link. `AIBOX_THEME_ID` of the default variant of a family is the catalog id (`dracula`, not `dracula-dark`). |
| TH-R26 | J-TH-08 "read `starship config`": in Starship 1.28.0 (the pin) `starship config` without arguments opens an editor and fails without one ("Unable to find editor"); the command that reads the effective configuration and logs unknown keys is `starship print-config`, so the journey runs that command on `STARSHIP_CONFIG`, then `starship explain`; the check (no unknown key, no warning, exit 0) is unchanged. |

## Open work

State at the last commit: every offline and offline-tmux journey of workspace-theme@v1 is written (J-TH-01 to J-TH-19, J-TH-21 to J-TH-23) and the host
script covers J-TH-30 to J-TH-36. **No implementation existed for the tests track**, so the suite was never run against a product that has the theme part:
only J-TH-06 (contract only) and J-TH-19 (the Feature absent) pass on `main`; every other journey fails on its checks (no harness exception), which shows
that the checks can fail but not that they can pass. The first run against the implementation will find harness defects; expect to fix them in
`th12/` and `tw11/j_theme.py`, `tw11/j_preview.py`, never to weaken a check.

1. **J-TH-13, not done:** the installer is not run against fakes of `dpkg`, `curl` and the archive (installs exactly the items, marked bashrc block
   appended once and the rest byte-equal, the corrupted binary gives `AIBOX_FEATURE_VERIFICATION_FAILED`, version `0.0.1` refused, marker items from
   `pins.json`); the package builds for both architectures and `SHA256SUMS` are not compared; the "unverified pin refused by the gate" step is only
   the schema check. The static checks, the terminal 1.1.0 manifest and the reproducible `aibox-theme` build are done.
2. **J-TH-17:** the v0 site build comparison is left to the V1-02 suite (a note is recorded).
3. **J-TH-21:** premise U5 needs `--powerkit` (a note otherwise); the pinned PowerKit is not in the gate image.
4. **V1-11 migration, not done:** J-TW-04 (starter atomicity by file state SD-24, the marker validated against `feature-marker.schema.json` SD-25, the pins
   gate with a test pins file SD-27); J-TW-07 (the `d` key splits, no detach key SD-12; the keymap `source` pattern admits `theme` is covered by J-TW-27);
   J-TW-13 profile-hook cases other than the `YAZI_CONFIG_HOME` ones of J-TW-29; J-TW-16 and J-TW-20 read the v3 fixtures through the existing data-driven
   comparisons (message names `terminal/feature.json`, `reload_skipped_no_server`, `file:` paths) but no step was added for SD-02 to SD-08 beyond them;
   the reload commands of `reload-cases.json` are compared only for the theme case (J-TW-28), not for the plain cases of J-TW-15; J-TW-05 reads the
   changed `option-cases.json` data-driven. Done: J-TW-27, J-TW-28, J-TW-29, TW-300 and TW-301 (hook-input replay in J-TW-10), `@aibox_role` (J-TW-13),
   status widths (J-TW-15), TW-302 (J-TW-23), the covers of J-TW-07/10/15/16/20/23, the host script (J-TW-26 results, 1.1.0).
5. **Seam names:** `AIBOX_TEST_TH_BIN_DIR` is a guess (TH-R1). If the implementation chooses another name, change `BIN_DIR` in `th12/lib.py` only.
6. **Run both suites as an ordinary user for the earlier phases** (V1-09 requires it): `setpriv --reuid=65534 --regid=65534 --clear-groups`. Two V1-09 unit
   tests (`test_j07_fails_cleanly_without_the_inputs`, `test_socket_and_self_exec_helpers`) fail in the gate image on the unchanged baseline too.
