# Workspace theme: acceptance journeys

Normative. `interfaces.json`, the schemas and the catalog prevail over this file. Journeys come in three kinds:

- **Offline** journeys (J-TH-01 to J-TH-19) run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox` and `aibox-theme` executables, with temporary home, state and configuration directories, no container engine and no network. J-TH-02 needs the git ref `origin/lts/v0` and fails (it is not skipped) where the ref is missing.
- **Offline-tmux** journeys (J-TH-21 to J-TH-23) add tmux 3.5a (owner decision of terminal-workspace Q13) and a pseudo-terminal; the phase is not accepted while one is skipped (TH-120). J-TH-08 needs the pinned Starship of `pins.json` in the gate image (a prerequisite of the same kind).
- **Host** journeys (J-TH-30 to J-TH-36) run on a disposable `linux/amd64` Docker host that a human confirms (`targets`), with the pinned Dev Container CLI of native-starters@v1, native `docker` and the Feature test registry of tool-catalog@v1 extended for `workspace/theme` and `workspace/terminal`. J-TH-33 and J-TH-34 need a human at a terminal (Ghostty and an xterm-compatible terminal; a Nerd Font for J-TH-34). Evidence follows `schemas/host-evidence.schema.json`: booleans, digests, counts and fixed identifiers only.

## Common setup (offline)

- `P` is a copy of `examples/customized` in a new temporary directory. `XDG_CONFIG_HOME`, `XDG_STATE_HOME` and `HOME` are temporary and empty; the marker files of the Features `workspace/terminal` and `workspace/theme` are written by the test seam of terminal-workspace (build tag `twtest`) and its twin for this Feature. No developer setting, credential or network is used.
- Goldens are compared byte for byte; JSON results are compared as canonical JSON. Placeholders (`/ROOT`, generation IDs) are replaced as in terminal-workspace.

## Journeys

### J-TH-01: Contract coherence

- **Kind:** offline.
- **Covers:** TH-001, TH-003, TH-004, TH-106.
- **Steps:** Run `uv run --script scripts/spec/check-theme-fixtures.py`, `uv run --script scripts/spec/validate-contracts.py` and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is Draft 2020-12 with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/spec/workspace-theme/v1/schemas/<name>`. The catalog files validate against their schemas. Every fixture of `fixtures/INDEX.json` validates (valid) or is rejected (invalid); the result, keymap, signal and refresh fixtures of the theme part belong to `terminal-workspace@v2` and are validated by its checks. Every golden equals `scripts/spec/workspace_theme_reference.py`. Each `v0Mapping` row cites existing requirements and has a reason unless preserved; each requirement cites existing journeys and each journey is cited. `check-specs` reports no error for a path under `spec/workspace-theme/` or `spec/terminal-workspace/v2/`. `examples/customized` validates against `workspace-customization@v1` and holds the documented choice. The files under `fixtures/` equal INDEX.json and are tracked.

### J-TH-02: v0 provenance

- **Kind:** offline (needs `origin/lts/v0`).
- **Covers:** TH-004, TH-011, TH-015, TH-051.
- **Steps:** Run `python3 scripts/spec/build-theme-catalog.py --check`; compare the git blobs and SHA-256 of `sources.files` with `git show origin/lts/v0:<path>`; list the Theme enum, the ThemeFamily enum and the StarshipPreset enum of `cli/src/config.rs` and the keys of `[themes.*]` of the corrections file; count the `*.png` files (not `manifest.json`) of `docs-site/static/img/themes/variants/` at the v0 ref.
- **Expected:** The generator reproduces the catalog, the families, the seven distinct preset templates and the Yazi and PowerKit templates exactly. The enums list 82 concrete themes, 37 families and 8 presets, equal to the catalog; the gallery holds 76 screenshots and the six variants without one are borland, norton and phosphor, classic and optimized. Every row of `v0Mapping.inventory` names a source of `v0Mapping.sources`, and every behaviour of the v0 themes sources found by the listed searches (theme_cmd, theme_switch, refresh-theme, theme-env) has a row.

### J-TH-03: The catalog

- **Kind:** offline.
- **Covers:** TH-010, TH-011, TH-012, TH-014, TH-016.
- **Steps:** Validate `catalog/themes.json`, `families.json` and `prompts.json`. Count families, variants, modes and presets. Recompute every derived value from its rule. Compare the families with the enumeration of `customization.schema.json` and with the settings key `workspace.theme`. Run `aibox-theme list --format json` and with `--family`, and compare with the files and the SHA-256 of the embedded catalog.
- **Expected:** 37 families, 82 variants (57 dark, 25 light), eight presets; the family ids equal both enumerations; every colour is `#RRGGBB` upper case; every derived value recomputes equal; the five suspect palettes carry their flag; the CLI output equals the files.

### J-TH-04: Selection

- **Kind:** offline.
- **Covers:** TH-005, TH-013, TH-020, TH-021, TH-022, TH-023, TH-024, TH-026, TH-053.
- **Steps:** For every row of `fixtures/selection/resolution-table.json` run `aibox refresh` (build tag `thtest`, markers of both Features present) on a project whose definition and settings give the row, with `terminal-signals.json` written by the test, and read `theme/selection.json`; in a second run give a legacy name, `pastel-powerline` and an unknown family; run a project with the Feature and no theme setting; run the layer cases of `fixtures/render/r08-choice-over-project-settings` and `r09-environment-over-choice` with a valid choice file.
- **Expected:** Every valid row yields the id, effective mode, mode source and `variantApplied` of the golden; every other row is refused with `invalid_input` and a message that names the key and lists the available modes or variants; the default is `gruvbox` with `auto` and the prompt `default`; the legacy and alias names are refused; every catalog id is reached once (`fixtures/selection/reachable.json`: 82 ids); the choice file wins over the project layer and loses to the environment layer; no host appearance and no environment variable of the refreshing process is read (a recorder finds no access to gsettings, defaults, the registry or a terminal query, and a changed `COLORFGBG` of the process changes nothing).

### J-TH-05: Emphasis and decoration roles

- **Kind:** offline.
- **Covers:** TH-040, TH-041, TH-042, TH-043, TH-044, TH-048, TH-084.
- **Steps:** Run every row of `fixtures/emphasis/cases.json` `resolution` (the test writes the recorded signals); render the decoration roles at each level and the override clamp rows; refuse unknown roles and attributes; render the variants `contrast-mono-dark-max`, `phosphor-classic` and `mono-dark` with each requested level, and `gruvbox-dark` with `noColor` true.
- **Expected:** Levels, raised flags and refusals equal the golden; role attributes equal `roleAttributes` for the four levels; an override is clamped as the golden `overrideClamp`; `none` disables overrides; an explicit level below a variant minimum and `none` for a variant with `noneAllowed` false are refused with `invalid_input`; an `auto` below the minimum is raised; under `noColor` `auto` is `standard` (never `none`) and the decoration attributes are present in the tmux, Starship and Yazi files; project overrides win over authored attributes.

### J-TH-06: Contrast and accessibility

- **Kind:** offline.
- **Covers:** TH-045, TH-046, TH-047, TH-048.
- **Steps:** Recompute every check of `accessibility.checks` for the 82 variants with an independent implementation of the WCAG 2.1 ratio; compare with `fixtures/accessibility/contrast.json`; check the family rules of `accessibility.families`.
- **Expected:** Every catalog ratio equals the golden to two decimals; the failing checks are exactly the eight exceptions (four `surface.step` of Projectious variants and four `selection.step` of dark mono and contrast variants); the text slots of `mono` are at least 4.5, of the `high` variants at least 7 and of the `max` variants at least 12; `contrast-mono` and `max` variants carry `emphasisMin` `full` and `noneAllowed` false.

### J-TH-07: Rendering every consumer

- **Kind:** offline.
- **Covers:** TH-030, TH-031, TH-032, TH-033, TH-034, TH-035, TH-036, TH-044.
- **Steps:** For each case of `fixtures/render/` give its `input.json` to `aibox refresh` (scope `tmux`) and read the theme part of the generation; compare each file with `files/` and its SHA-256 with `sha256.json`; compare the SHA-256 of the theme part of every variant with `fixtures/render/digests.json`; parse `starship.toml` and `yazi/theme.toml` as TOML and the lnav and selection files as JSON; check `palette.conf`, `chooser.tmux` (as tmux configuration) and `env.sh` with a syntax check (`bash -n`).
- **Expected:** Every file is byte-equal to the golden and every digest of the 82 variants matches; the parsers accept every file; `selection.json` validates; no colour literal exists in `tmux.conf` and no binding in `palette.conf`; `env.sh` sourced twice in a fresh bash gives the same `FZF_DEFAULT_OPTS` and sets the Yazi and lnav variables; under `noColor` it sets no fzf or eza colour; the cases cover light, dark, contrast and all consumers.

### J-TH-08: Prompt presets

- **Kind:** offline.
- **Covers:** TH-033, TH-050, TH-051, TH-052, TH-120.
- **Steps:** Render each of the eight presets for three variants (gruvbox-dark, snazzy-light, contrast-mono-dark-max at `full`) at emphasis `standard` and `none`; compute the font class over the bytes; compare `pastel` with `powerline-pastel`; compare the templates with the v0 strings by the generator; run the TOML parser; run the pinned `starship` of `pins.json` (a prerequisite of the gate image, TH-120) with `STARSHIP_CONFIG` on each file in a scratch repository and read `starship config` and `starship explain`.
- **Expected:** Eight files parse; their classes are those of `prompts.fontClasses`; `pastel` and `powerline-pastel` are byte-equal; at `none` no decoration word remains; Starship accepts every file without a warning of an unknown key.

### J-TH-09: Chooser and choice file

- **Kind:** offline.
- **Covers:** TH-025, TH-085, TH-090, TH-091.
- **Steps:** Render the menus of `fixtures/chooser/cases.json` `menus` and source `theme/chooser.tmux` in a private tmux. Run `aibox-theme choose --theme ID`, `--toggle-mode` and `--clear` against rows of `apply` with a fake `aibox` that records its full argument vector and a fake tmux. Corrupt the choice file and run `aibox-theme status` and a refresh.
- **Expected:** The menus equal the goldens (the reserved keys `q` and `R` are never given to a theme; the toggle gets `l`); the choice file equals the golden choice after each action, is valid against the schema, mode 0600 in a 0700 directory, written by rename; the fake `aibox` receives exactly `refresh --scope tmux --config-path <configPath>` once per action (the path of the terminal marker); the actions report with `display-message`; a toggle on a single-mode family exits 1; a corrupt file is ignored by refresh, reported by status and left in place.

### J-TH-10: The theme part of the generation

- **Kind:** offline.
- **Covers:** TH-060, TH-061, TH-062, TH-063, TH-064.
- **Steps:** Run `aibox refresh` (scope `tmux`, then `all`) twice on `P` with both markers present and selected; run it with only the terminal marker and with the Feature not selected; change `theme` and run again; inject a failure between staging and selection; run `refresh --scope theme`. The rules under test are those of terminal-workspace TW-280 to TW-283.
- **Expected:** The generation holds the files of `generation.themePart.files` and the tmux files, all in `manifest.json` with owner, mode and both hashes; the second run is `no_change` with no write; equal inputs give equal generation IDs on two machines; `changedFiles` of the first run equals the golden of `spec/terminal-workspace/v2/fixtures/results/refresh-theme-succeeded.json`; scope `all` carries no `theme_deferred` where the theme part was rendered and carries it without the Feature marker; the failure leaves the previous generation selected and no generation with a missing part; the include line of `palette.conf` stands before the first plugin `run-shell` of the tmux.conf, and only where `palette.conf` exists (`spec/terminal-workspace/v2/fixtures/render/palette-include.json`); `--scope theme` is `usage_error` exit 2.

### J-TH-11: Liveness and rebuild report

- **Kind:** offline.
- **Covers:** TH-065, TH-066, TH-070, TH-071, TH-104.
- **Steps:** For each case of `fixtures/liveness/cases.json` build the state (marker absent, compatible or incompatible; Feature selected or not; fake tmux server; native files), run `aibox refresh` and, where the helper exists, `aibox-theme status --format json`.
- **Expected:** The refresh result flags and the status surfaces equal `expected`; the status validates against `schemas/theme-status.schema.json` and equals `fixtures/status/*.json` where the case matches; `rebuildRequired` is true only for the cases with a selected Feature whose marker is absent (no helper: the flag is the whole report) or incompatible (every surface `rebuild`), and nothing of the theme part is written; the deselected case has no selection and every surface `unavailable`; `sessionRestartRequired` is false in every case; `aibox-theme status` under a recorder changes no file, starts no process and opens no network connection.

### J-TH-12: Overrides survive

- **Kind:** offline.
- **Covers:** TH-025, TH-054, TH-061, TH-080, TH-081, TH-083, TH-085.
- **Steps:** For each case of `fixtures/overrides/cases.json` create the native paths (including symbolic links to a file and a directory, a dangling link, a directory named `starship.toml`), run five refreshes with changing themes and a `choose`, compute SHA-256 of every native file, link target and the choice file before and after, run `aibox-theme status` and `show`; source `theme/env.sh` in a bash whose rc set `STARSHIP_CONFIG` and `EZA_COLORS`.
- **Expected:** All hashes and link texts are equal before and after; the status reports each consumer as `expected` says (`native` with `symlink` true for a link that resolves to the expected kind, `ignored` for a dangling link or the wrong kind), and `env.sh` agrees with the status for Starship (the `-f` test), and the hook of terminal-workspace TW-291 agrees for Yazi (J-TW-29); the generation bytes are equal with and without the native files; `show starship` prints the generated bytes; a refresh creates, modifies and deletes no file outside `generated/**` and the files of terminal-workspace.

### J-TH-13: The Feature

- **Kind:** offline.
- **Covers:** TH-002, TH-055, TH-060, TH-100, TH-101, TH-102, TH-104.
- **Steps:** Read `features/src/workspace/theme/devcontainer-feature.json`, `install.sh` and `pins.json`; run the installer against fakes of `dpkg`, `curl` and the archive; build the Feature packages of `workspace/theme` and `workspace/terminal` twice for both architectures; corrupt one packaged binary; run the installer with the version option `0.0.1`; select no theme Feature and run the starters' inspection; compare terminal-workspace goldens; compare the `workspace/terminal` package with the contract of terminal-workspace@v2 TW-008.
- **Expected:** The theme manifest equals `delivery.feature` and declares none of the forbidden metadata; the installer installs exactly the items listed (one marked block in `/etc/bash.bashrc`, appended once and the rest of the file byte-equal), with their modes, selects by architecture, fails on the corrupted binary with `AIBOX_FEATURE_VERIFICATION_FAILED`, refuses `0.0.1`, writes the marker with the items of `pins.json` and fails the build for an unverified pin; two builds give equal SHA-256; `pins.json` validates and the draft is refused by the gate; the `workspace/runtime` manifest is unchanged byte for byte; the `workspace/terminal` package differs from V1-11 exactly as TW-008 states (`featureVersion` and `version` option `1.1.0`, the executable `aibox` with the embedded renderer and `--version` equal to `1.1.0`, its `SHA256SUMS`), and its installer and marker are otherwise unchanged; without the theme Feature no file of this version exists.

### J-TH-14: The shell init

- **Kind:** offline.
- **Covers:** TH-036, TH-054, TH-072, TH-081, TH-103.
- **Steps:** In a pseudo-terminal source `/etc/profile.d/aibox-theme.sh` in an interactive login bash with a fake `starship` that records its arguments; run it in a non-interactive bash in an interactive non-login bash with `TMUX` set (a pane) and with `TMUX` unset (the recovery shell of `aibox attach`), and read `env` of a child of each for the guard variable; replace `generated/current` by another generation and press Enter; remove the link; make it dangling; set `AIBOX_THEME_AUTOLOAD=0`; create a native `starship.toml`; source `env.sh` twice; let the rc file set `EZA_COLORS` and `FZF_DEFAULT_OPTS` after the init, change the generation and press Enter; then run `type lnav`; `echo $YAZI_CONFIG_HOME` is checked by terminal-workspace J-TW-29.
- **Expected:** The login shell has `STARSHIP_CONFIG` pointing at the current generation, runs `starship init bash` once, defines `__aibox_theme_sync` and `lnav` as a function that passes `-I`; the generation change is picked up at the next prompt; the values that the rc file set are still in place after the change; the non-login bash with `TMUX` set (a pane) behaves like the login shell, with the guard variable not exported to its children; the non-interactive shell and the non-login shell with `TMUX` unset print and set nothing and run no starship; a missing or dangling link and an opt-out change nothing and print nothing; the native `starship.toml` leaves `STARSHIP_CONFIG` unset, and `env.sh` never sets or unsets `YAZI_CONFIG_HOME`; no key is sent to any pane.

### J-TH-15: CLI and MCP parity

- **Kind:** offline.
- **Covers:** TH-023, TH-061, TH-062, TH-068.
- **Steps:** Run the refresh of J-TH-10 through the CLI and through `mcp serve --context local` (`refresh_workspace`) on two copies with the same `terminal-signals.json`, once from processes whose own `COLORFGBG`, `NO_COLOR` and `TERM` differ from each other and from the recorded signals; validate both results against `local-operation-result.schema.json` of terminal-workspace@v2; run scope `theme` through both.
- **Expected:** The results and the generations (hashes of the theme part) are equal in every member except `actors.initiator` and `requestId`, although the environments differ; the written files and records are equal as TW-200 states; scope `theme` is `usage_error` exit 2 on the CLI and -32602 on MCP.

### J-TH-16: Invalid input is refused first

- **Kind:** offline.
- **Covers:** TH-005, TH-020, TH-037, TH-042, TH-053, TH-069, TH-093.
- **Steps:** For each invalid fixture of `fixtures/intent/invalid/` and each row of `fixtures/render/invalid-inputs.json` run `aibox refresh` and the MCP tool; before and after hash the XDG tree.
- **Expected:** Each run returns `refused` or `failed` with `invalid_input`, the error code of the golden and a message that names the key; the XDG tree is byte-equal before and after; no partial generation exists.

### J-TH-17: Documentation and gallery

- **Kind:** offline.
- **Covers:** TH-014, TH-016, TH-049, TH-052, TH-074, TH-082, TH-110, TH-111, TH-112.
- **Steps:** Build the v1 site with the local Hugo build of V1-02. Parse the generated pages; compare the gallery with `fixtures/docs/gallery.json` (accessible names and colour values as text included); search the pages for each state and surface of the liveness table, each prompt font class and the strings of TH-112 and TH-082.
- **Expected:** The build succeeds; the five pages exist in the workspace navigation; the gallery lists 82 entries once each with ratio, minimum, exceptions and suspect flags; eight prompt entries with font class and Nerd Font note; the live-versus-rebuild page holds the table, the refresh and status examples equal to the fixtures; the v0 site build is unchanged.

### J-TH-18: Security and bounds

- **Kind:** offline.
- **Covers:** TH-037, TH-071, TH-073, TH-093, TH-105.
- **Steps:** Put shell, tmux, TOML and path metacharacters (`$(`, backticks, quotes, newlines, `;`, `#{`, `..`) in every theme key and in `theme_switch.themes` and `prefix-key`; set environment variables `AIBOX_THEME_DIR`, `XDG_CONFIG_HOME` to a symbolic link outside the home and `AIBOX_HOST_THEME_MODE`; run `aibox-theme` under a recorder of network, process and file writes; feed a native override of 50 MiB.
- **Expected:** Every metacharacter value is refused before any change and no generated file contains it; the unlisted variables change nothing; the symbolic `XDG_CONFIG_HOME` is refused or accepted as terminal-workspace TW-014 states; `aibox-theme` makes no connection, writes only the choice file and reads native paths by `stat` only; no `send-keys` is issued.

### J-TH-19: Absent Feature and deferred surfaces

- **Kind:** offline.
- **Covers:** TH-001, TH-002, TH-003, TH-038.
- **Steps:** Run every terminal-workspace@v2 offline journey that has a golden on a project without the Feature `workspace/theme`; search every generated file and every directory of a refresh with the Feature for a Vim colour scheme, LazyGit, bat or delta theme and harness files.
- **Expected:** The terminal-workspace results and generation bytes equal their goldens (the warning `theme_deferred` on `all`); no file of the deferred surfaces exists; a workspace without the Feature has no shell init, no theme part and no change in the keymap and the key help.

### J-TH-21: The palette loads in tmux

- **Kind:** offline-tmux.
- **Covers:** TH-032, TH-090, TH-120, TH-121.
- **Steps:** Start a private tmux 3.5a server (`-f /dev/null`, `exit-empty off`) with the pinned PowerKit and `source-file` a generation's `tmux/tmux.conf` whose include line stands before the plugin lines; read `#{E:status-format[0]}`, the effective options and `list-keys -T prefix`; open the chooser key (`source-file theme/chooser.tmux`) through a client of the pseudo-terminal; load `powerkit-theme.sh` in bash.
- **Expected:** No error; the options of `palette.conf` have the golden values (`show-options -g`), including the expansion of `#{d:current_file}` in `@powerkit_custom_theme_path` (premise U3); on this fresh server PowerKit's status line already carries the palette colours of the case (premise U5); the menu shows the configured entries with the golden shortcut keys; `powerkit-theme.sh` defines the arrays without error.

### J-TH-22: Reload recolours without killing

- **Kind:** offline-tmux.
- **Covers:** TH-063, TH-066, TH-067, TH-120.
- **Steps:** Start a session with two windows and a long-running process in each pane; run `aibox refresh` changing the theme; run it again with the Feature `workspace/theme` removed from the definition (a generation without `palette.conf`); read the options, the keymap and the processes.
- **Expected:** After the first refresh the options equal a server started from the new generation; no pane, window or process was killed, created or restarted; `sessionRestartRequired` is false; after the second refresh no option of the previous palette, no chooser key and no `AIBOX_THEME_ID` remain, and the user options set outside the palette are untouched.

### J-TH-23: The chooser and restart-tools

- **Kind:** offline-tmux.
- **Covers:** TH-073, TH-090, TH-091, TH-092, TH-120.
- **Steps:** Press the key of the keymap row through the pseudo-terminal with the real `aibox-theme menu --client` (premise U6: the menu and the message appear on the client that pressed the key, also with a second client attached) and with a fake `aibox-theme` that logs; run the real `aibox-theme restart-tools` in a session created by `aibox-tmux session` (the files pane has `@aibox_role` `files` and a fake Yazi as its foreground process), with a window with `lnav` (a fake executable), a harness pane, a shell pane in which `yazi` was typed, the pane that runs the command and a pane running `lazygit`, with `--confirm true` answering No and then Yes, and `--confirm false`.
- **Expected:** Each menu entry runs `aibox-theme choose` with the golden arguments under `run-shell -b`; with No nothing is respawned; with Yes and `--confirm false` only the plan's files pane (restarted by its wrapper) and the `lnav` pane are respawned, and the harness pane (`@aibox_role` `harness`), the shell pane, the `lazygit` pane and the pane that runs the command are not; no `send-keys` was issued.

### J-TH-30: Demo on a host

- **Kind:** host.
- **Covers:** TH-106, TH-120.
- **Steps:** Build and start `examples/customized` with both Features on the host; attach (the entry of terminal-workspace); run `aibox refresh --project examples/customized --format json` and the MCP `refresh_workspace` with the same request; run `aibox-theme status --format json`; read the colours and the prompt in the running workspace.
- **Expected:** The documented choice appears: the tmux status line and panes carry the palette of `projectious-deep`, the prompt is the `powerline-pastel` preset, Yazi and lnav started from the shell use the theme, and `aibox-theme status` reports the surfaces as documented; the refresh result validates and is equal for CLI and MCP; the evidence has `paletteVisible`, `promptChanged` and `rebuildTruthful` true.

### J-TH-31: Live versus rebuild, truthfully

- **Kind:** host.
- **Covers:** TH-065, TH-067, TH-092, TH-121.
- **Steps:** In the running workspace change `theme` and `prompt` in the definition and refresh; observe the open shell, a running Yazi and a running lnav; start them again; check premises U1 (Yazi reads only the generated `theme.toml` and ignores a `yazi.toml` of `~/.config/yazi`), U2 (lnav `-I`, the user config location and the precedence of a user `ui.theme`) and U4 (Starship reads `STARSHIP_CONFIG` at each prompt) with the pinned binaries; remove the Feature from the definition and add it back without a rebuild; refresh; rebuild with the dev container CLI and refresh.
- **Expected:** After the first refresh tmux is recoloured at once, the shell prompt and `fzf`/`eza` colours change at the next prompt, running Yazi and lnav keep their colours and a new instance has the new ones, as `aibox-theme status` reported before the observation (each `live` and `next_prompt` state is true; premises U1, U2 and U4 hold or are recorded); `rebuildRequired` is false; with the Feature selected but not installed `rebuildRequired` is true, nothing of the theme part is written and, because `aibox-theme` does not exist there, the result flag is the whole report; with an incompatible marker `aibox-theme status` reports every surface as `rebuild`; after the rebuild and a refresh the theme applies and `rebuildRequired` is false; no pane was killed.

### J-TH-32: Overrides survive refresh and rebuild

- **Kind:** host.
- **Covers:** TH-081, TH-082, TH-121.
- **Steps:** Create a native `~/.config/starship.toml` and `~/.config/tmux/user.conf` and run `aibox-theme choose --theme dracula`; hash them; refresh three times; rebuild the container; hash again; read the prompt and status.
- **Expected:** All hashes are equal; the prompt is the user's own Starship configuration, tmux applies the user's `user.conf` after the palette, the choice survives and `status` reports `native_override` and `from` `choice`; with a home that is not persistent (a second run without the volume) the overrides are gone and the documentation says so.

### J-TH-33: Contrast and accessibility modes, by eye

- **Kind:** host, human at a terminal.
- **Covers:** TH-045, TH-046, TH-048.
- **Steps:** In Ghostty and in an xterm-compatible terminal, in a dark and a light terminal, select `contrast-mono` variant `max`, `mono` dark, `github` high contrast and `gruvbox`, with emphasis `auto`, `minimal` and `NO_COLOR` set; read the status line, a Yazi directory with Git states, `ls` through eza, a diff and the prompt.
- **Expected:** The human records, for each combination, `legible` true for the status line, selection, Git states, prompt and file types, and `distinguishable` true for the roles that share a colour in the mono variants (by decoration); the evidence has these as booleans only; a combination that fails is recorded and becomes a gap, not a pass.

### J-TH-34: Prompt presets in real fonts

- **Kind:** host, human at a terminal.
- **Covers:** TH-050, TH-052.
- **Steps:** With a Nerd Font in the terminal, select each of the eight presets and read the prompt in a Git repository and a Python project; repeat with a font without Nerd symbols for `plain`, `minimal` and `bracketed`.
- **Expected:** Each preset shows its documented shape; `plain`, `minimal` and `bracketed` stay legible without a Nerd Font; the human records `shapeAsDocumented` and `legibleWithoutNerdFont` as booleans.

### J-TH-35: The MCP twin on a host

- **Kind:** host.
- **Covers:** TH-062, TH-065, TH-068.
- **Steps:** From an MCP client in the container call `refresh_workspace` for the demo request, with and without a change of `theme`, and after removal of the Feature from the running container's marker (simulated by a copy of the definition).
- **Expected:** The structured results, errors, effects and safety boundaries equal those of the CLI demo (equal as TW-200 states); the result for the missing marker has `rebuildRequired` true; an MCP request with scope `theme` returns -32602.

### J-TH-36: Recovery shell and a broken generation

- **Kind:** host.
- **Covers:** TH-103.
- **Steps:** Corrupt `generated/current` (dangling, then a generation with a broken `env.sh`) in the running container; run `aibox attach`, `aibox attach --harness NAME` and a new login shell.
- **Expected:** The recovery shells start, print nothing from the theme init, keep `STARSHIP_CONFIG` unset and run no `starship`, and `aibox refresh` repairs the state; tmux is not started by `attach` (LC-148).
