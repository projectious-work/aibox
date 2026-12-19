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

## Open work

See the end of this file for what the suite does not yet cover.
