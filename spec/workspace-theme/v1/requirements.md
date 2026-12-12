# Workspace theme: requirements

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable `aibox` (CLI and `mcp serve`) and the container-local helper `aibox-theme` of the Feature `workspace/theme`. Names in `code` refer to `interfaces.json` unless a path is given. IDs are never reused.

## Precedence and reading rules

- The schemas under `schemas/` prevail over `interfaces.json`; `interfaces.json` (with the catalog data it names) prevails over this file, over `journeys.md` and over the fixtures. A difference is a specification defect fixed in `workspace-theme@v2`. `overview.md` is not normative.
- Chapters 11 and 19 of the v1 product description, the company standards, the frozen specifications and the v0 behaviour (branch `lts/v0`) are provenance. Column **Source** names what a requirement restates or tightens; it adds nothing.
- **Frozen contracts built on** and not edited: `workspace-customization@v1`, `settings-and-logging@v1`, `operation-core@v1`, `terminal-workspace@v1`, `operator-interface@v2`, `tool-catalog@v1`, `native-starters@v1` and `harness-state@v2`. Where this version cannot satisfy a frozen statement together with its own, `interfaces.json` `refresh.supersedes` names the statement and `gaps` records the later version that must change it; the requirement carries the marker `(gap Gn)`.
- **Owner questions.** A requirement that follows a recommendation that the owner has not yet answered carries `(Qn)`; the questions are in the review file named by `SPEC.toml`. This version is a draft: no question is answered.
- **Verified by** names journeys of `journeys.md`. Every requirement is verified by at least one journey. Offline journeys run in the gate image, journeys of kind `offline-tmux` additionally need tmux 3.5a and a pseudo-terminal, host journeys run on a disposable host.
- Out of scope: `interfaces.json` `scope.deferred`.

## Scope, ownership and preservation

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-001 | aibox shall deliver, for roadmap phase V1-12, exactly the surfaces of `scope.delivered` and nothing of `scope.deferred`. | roadmap V1-12; 11 | J-TH-01, J-TH-19 |
| TH-002 | aibox shall deliver every executable, snippet and tool of this version through one opt-in Feature, `workspace/theme` (`delivery.feature`), and shall not change the Features `workspace/runtime` and `workspace/terminal` or `harness-state@v2`; where the Feature is not selected, none of its files, none of the theme part of a generation, no shell init and no change to a shell shall exist, and the behaviour of `terminal-workspace@v1` shall be byte-equal to its goldens (Q10). | owner rule: one opt-in Feature per phase; audio-bridge Q13 | J-TH-13, J-TH-19 |
| TH-003 | aibox shall add no product-specific code, Feature, key or file for a content product or a harness; the names of tools in this version are those of the generic terminal tools of `consumers`. | owner rule: aibox is standalone | J-TH-01, J-TH-19 |
| TH-004 | aibox shall state in `interfaces.json` `v0Mapping.inventory`, one row per v0 behaviour with its v0 source, whether it is `preserved`, `changed` or `dropped`, with the reason for each change and drop and the requirements that realize it; a test shall find no row without disposition and reason, no cited requirement that does not exist and no v0 theme source of `v0Mapping.sources` unmapped. | 11 (preserve ... enumerated in the v0 ledger); feature-trace F26 to F29 | J-TH-01, J-TH-02 |
| TH-005 | aibox shall realize every `workspace` key of `workspace-customization@v1` that names theme, mode, variant, prompt, emphasis, `emphasis_overrides` and `tmux.theme_switch` with the meaning of this version, shall add no `workspace` key, no Feature option and no environment variable for them, and shall validate the values by `schemas/intent.schema.json` (G8). | 19 Placement and defaults; WC-003, WC-015 | J-TH-04, J-TH-16 |
| TH-006 | Where a statement of a frozen version contradicts this version, aibox shall follow `refresh.supersedes` only for the statements listed there; the contradicted frozen text shall not be edited, and each is a gap with a later version named. | spec lifecycle: frozen versions are never edited | J-TH-01, J-TH-10 |

## The catalog

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-010 | The catalog shall hold exactly the 37 families of `catalog/families.json`, whose ids equal the enumeration of `workspace.theme` in `workspace-customization@v1` and the `values` of the settings key `workspace.theme` in `settings-and-logging@v1`, in that spelling (`synthwave84`, `vs-code`). | 11 (37 families); WC-012; CFG-020 | J-TH-03 |
| TH-011 | The catalog shall hold exactly the 82 variants of `catalog/themes.json` (57 dark and 25 light), each with a unique id, its family, its mode and its variant name (null for the default of its mode), valid against `schemas/theme-catalog.schema.json`; the per-family counts shall equal `fixtures/selection/reachable.json` and the table of the documentation. The figure 76 of `docs/product/v1` and `roadmap.yaml` is the screenshot count of the v0 gallery; the six variants without a screenshot (borland, norton, phosphor, classic and optimized) are part of the 82 (Q2). | 11 (all variants); feature-trace F26 | J-TH-03, J-TH-02 |
| TH-012 | Every variant shall define the ten palette slots (`#RRGGBB`, upper case) and the chrome slots of `roles.chromeSlots`, with every derived value materialized and its rule recorded in `derived`, and a test shall recompute each derived value from its rule and find it equal. | feature-trace F27; v0 audited data | J-TH-03 |
| TH-013 | Every variant id shall be reachable by exactly one (family, mode, variant) selection of `fixtures/selection/resolution-table.json`, including the variant `legacy` of the family `projectious` for the v0 concrete theme `projectious` (Q2). | 11; v0 resolve_theme_from_family | J-TH-04 |
| TH-014 | `aibox-theme list --format json` shall print the families and variants of the catalog, filtered by `--family`, equal to the files of `catalog/` and valid against their schemas, and the catalog embedded in the executables shall equal the files by SHA-256 (`catalog.files`). | 15 documentation from data | J-TH-03, J-TH-17 |
| TH-015 | The catalog shall record the v0 commit, the git blob and the SHA-256 of each v0 source file of `sources.files`, and the generator `catalog.generator` shall reproduce `catalog/themes.json`, `catalog/families.json`, `catalog/prompts.json`'s templates and the consumer templates extracted from v0 from those files; every deviation from the v0 values shall be a row of `v0Mapping`. | 19 (provenance); v0 | J-TH-02 |
| TH-016 | The catalog shall keep the variants whose v0 data flags a suspect palette (`catalog.suspectPalettes`) with the flag text in `v0Suspect`, and the gallery shall show the flag (Q11). | v0 aibox-theme-corrections.toml `suspect` | J-TH-03, J-TH-17 |

## Selection

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-020 | aibox shall read `theme` and `mode` from the settings layers of `settings-and-logging@v1` (CFG-020) and `variant`, `prompt`, `emphasis`, `emphasis_overrides` and `tmux.theme_switch` from `customizations.aibox.workspace` of the definition only, and shall refuse a value that fails `schemas/intent.schema.json` or the rules of `resolution` with `invalid_input`, a message that names the key and, where a list exists, the available values, before any change. | 19; CFG-020, CFG-021 | J-TH-04, J-TH-16 |
| TH-021 | Where the Feature is installed and no layer sets `workspace.theme` and no valid choice file exists, aibox shall select the family `gruvbox` with the mode `auto`, the prompt `default` and the emphasis `auto` (Q5, Q6). | v0 defaults (ThemeFamily default, StarshipPreset default) | J-TH-04 |
| TH-022 | The selection of a (family, mode, variant) shall equal every row of `fixtures/selection/resolution-table.json`: the id, the effective mode, the mode source and `variantApplied` for a valid row, and the refusal `invalid_input` for the others, including a mode that the family lacks (a message that lists the available mode) and a variant that the effective mode lacks. | v0 theme_selection_capabilities, resolve_theme_from_family | J-TH-04 |
| TH-023 | The mode `auto` shall resolve from the variable `COLORFGBG` of the process that runs refresh (the last field; 7 and 15 light, another integer dark) and otherwise to `dark`; a family without the effective mode shall keep its only mode; aibox shall query no host appearance, read no `AIBOX_HOST_THEME_MODE` and send no terminal query, and the result shall record `modeSource` as `configured`, `COLORFGBG`, `fallback` or `family` (Q3, Q13). | 11 (auto follows available terminal signals, never queries the host from inside the container); D23 | J-TH-04 |
| TH-024 | With the mode `auto`, a variant name that exists only in the other mode of the family shall select the default of the effective mode and record `variantApplied` false; with an explicit mode it shall be refused. | v0 validate_theme_selection | J-TH-04 |
| TH-025 | aibox shall give a valid choice file (`overrides.choiceFile`) precedence over `theme`, `mode` and `variant` of the settings and the definition, shall record `from` `choice`, and shall ignore an invalid choice file without deleting it and report it in `aibox-theme status` (`errors.choice_invalid`). | F20 explicit local override; 19 invocation-only overrides (gap G6) | J-TH-09, J-TH-12 |
| TH-026 | aibox shall not accept a v0 concrete theme name (for example `ayu-dark`) as `theme`, and every catalog id shall map to one (family, mode, variant) so that the converter of V1-20 can map a v0 name. | WC-016 | J-TH-04 |

## Semantic roles, consumers and rendering

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-030 | aibox shall define colour by the ten palette slots and the chrome slots of `roles` and decoration by the 35 `roles.decorationRoles` with the five attributes, and every consumer shall be rendered from these and from nothing else of the variant. | F27; v0 semantic roles | J-TH-07 |
| TH-031 | aibox shall render, for the validated intent, exactly the files of `generation.themePart.files`, each byte-equal to `fixtures/render/<case>/files/` for the eight cases and to the reference model for every other input, with the placeholders of the templates replaced by the effective colours and attributes of the variant. | F28; v0 themes.rs | J-TH-07 |
| TH-032 | `tmux/palette.conf` shall hold, and `tmux/tmux.conf` shall hold no colour literal outside it (TW-018): the PowerKit custom theme options, the options `status-style`, `message-style`, `message-command-style`, `pane-border-style`, `pane-active-border-style`, `window-style`, `window-active-style`, `mode-style`, `popup-style`, `popup-border-style`, `menu-style`, `menu-selected-style`, `menu-border-style`, `set-environment -g AIBOX_THEME_ID` and the chooser binding; `tmux/powerkit-theme.sh` shall hold the PowerKit theme array; both shall load in tmux 3.5a without error. | F21; v0 tmux_powerkit_custom_theme; TW-018 | J-TH-07, J-TH-21 |
| TH-033 | `theme/starship.toml` shall be the template of the selected preset with the palette substituted, valid TOML, with the words `bold `, `italic `, `underline `, `dimmed ` and `strikethrough ` removed where the resolved attributes of `active_foreground` lack `bold`. | F29; v0 starship_config_with_style | J-TH-07, J-TH-08 |
| TH-034 | `theme/yazi/theme.toml` shall be the Yazi template with the palette and the decoration flags substituted, valid TOML, with empty tab and status separators as v0 ships. | F28 Yazi | J-TH-07 |
| TH-035 | `theme/lnav/configs/aibox/theme.json` shall be the lnav theme document of the reference model, valid JSON with sorted keys and a final newline, with `ui.theme` equal to `aibox`. | F28 lnav | J-TH-07 |
| TH-036 | `theme/env.sh` shall export `AIBOX_THEME_ID`, `FZF_DEFAULT_OPTS` (the base value saved once in `AIBOX_FZF_BASE`, so that re-sourcing never duplicates), `EZA_COLORS`, the `LESS_TERMCAP_*` variables, `GROFF_NO_SGR`, `AIBOX_ERROR_SGR` and the conditional `STARSHIP_CONFIG` of `consumers.list.shell`, and shall be idempotent when sourced twice. | F28 fzf, eza, less; v0 theme-env.sh | J-TH-07, J-TH-14 |
| TH-037 | aibox shall substitute into any generated file only a value from a closed set: a catalog colour (`^#[0-9A-F]{6}$`), a catalog id, an enumerated attribute, a role name of `roles.decorationRoles`, a prefix key matching `^[A-Za-z0-9]$` and a theme id of the catalog; no string of the definition, the settings or the environment shall reach a generated file otherwise, and a test shall find injected shell, tmux and TOML metacharacters in every key refused before any change. | 13 security; standard-security | J-TH-16, J-TH-18 |
| TH-038 | aibox shall generate no Vim colour scheme, LazyGit file, bat or delta theme and no file of a harness (Claude Code, Gemini, OpenCode, Aider, Codex, Tau, Hermes, Copilot, Continue, Cursor), these remaining in the phases named in `scope.deferred` or with the harness (Q4). | v0 F28 consumers; owner Q4 | J-TH-19 |

## Emphasis and accessibility

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-040 | aibox shall accept the emphasis values `auto`, `full`, `standard`, `minimal` and `none`, and shall resolve `auto` as `emphasis.auto` states (NO_COLOR gives `none`, the terminfo of `TERM` gives `standard` with italic and `minimal` without, a failed probe gives `standard`), equal to `fixtures/emphasis/cases.json` `resolution`. | F27; v0 resolved_emphasis | J-TH-05 |
| TH-041 | The attributes of every decoration role shall equal `fixtures/emphasis/cases.json` `roleAttributes` for each level, and an override shall be clamped to the level as `emphasis.roleRule` states (`overrideClamp`). | F27; v0 clamp_attributes | J-TH-05 |
| TH-042 | aibox shall accept in `emphasis_overrides` only the 35 role names and the five attributes, and shall refuse any other with `invalid_input` before any change; the explicit level `none` shall disable the overrides. | v0 validate_emphasis_overrides | J-TH-05, J-TH-16 |
| TH-043 | Where a variant has an `emphasisMin`, `auto` shall be raised to it (`emphasisRaised` true) and an explicit lower level shall be refused with `invalid_input`; a variant with `noneAllowed` false shall refuse `none` (Q7). | v0 `emphasis_min` data (documentation only in v0) | J-TH-05 |
| TH-044 | Where `NO_COLOR` is present, `auto` shall resolve to `none` unless the variant's minimum is higher, and aibox shall keep the palette colours (the secondary channel only is disabled, as v0). | no-color.org; v0 | J-TH-05 |
| TH-045 | The catalog shall satisfy, for every variant, the checks of `accessibility.checks` against the floors of `accessibility.floors` (and the variant floors), computed by the WCAG 2.1 ratio, except exactly the eight checks of `fixtures/accessibility/contrast.json` `exceptions`; a test shall recompute all ratios, find each catalog ratio equal to two decimals and find no failing check outside the list (Q7). | F27 (contrast); standard-ui-design accessibility | J-TH-06, J-TH-33 |
| TH-046 | The families `mono`, `contrast` and `contrast-mono` shall meet the floors of `accessibility.families` for every text slot (4.5, 7 and 12) and carry the minima of emphasis they state; `contrast-mono` and every `max` variant shall carry `emphasisMin` `full` and `noneAllowed` false. | 11 (accessibility modes) | J-TH-06, J-TH-33 |
| TH-047 | The selection surface of every variant shall meet `selectionFloor` of its mode and its inactive-pane text shall meet 3:1, except the exceptions of TH-045. | v0 selection_floor, floors | J-TH-06 |
| TH-048 | No semantic distinction shall rest on colour alone in the variants whose roles share a colour (`mono`, `contrast-mono`, the retro families): their decoration roles shall carry the attributes of the variant `attributes` data at the levels from their minimum up. | standard-ui-design (not colour alone) | J-TH-05, J-TH-06, J-TH-33 |
| TH-049 | The gallery shall show, per variant, the minimum text ratio, the emphasis minimum and the exceptions that apply, and the page `themes` shall explain the accessibility families and `NO_COLOR`. | 15; standard-ui-design | J-TH-17 |

## Prompt presets

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-050 | aibox shall offer exactly the eight presets `default`, `plain`, `minimal`, `nerd-font`, `pastel`, `powerline-pastel`, `bracketed` and `arrow` (the enumeration of `workspace.prompt`), with `default` as the default (Q6). | 11 (eight Starship presets); F29 | J-TH-08, J-TH-34 |
| TH-051 | The rendered file of each preset shall be the template of `catalog/presets/<id>.toml.tmpl` with the slots substituted; `pastel` and `powerline-pastel` shall render byte-equal files (Q6); the seven distinct templates shall equal the v0 Rust strings by the generator. | F29; v0 starship_config | J-TH-08, J-TH-02 |
| TH-052 | Each preset shall have the font class of `prompts.fontClasses`, computed over the rendered bytes, shown in the documentation and reported by `aibox-theme status` (`promptFontClass`); aibox shall install no font. | 11 (font/powerline fallbacks) | J-TH-08, J-TH-17, J-TH-34 |
| TH-053 | aibox shall not accept `pastel-powerline` as `prompt`; it is a name for the converter only. | WC-016 | J-TH-04, J-TH-16 |
| TH-054 | The shell init shall make Starship read the generated file by `STARSHIP_CONFIG` and shall leave `STARSHIP_CONFIG` unset where `$XDG_CONFIG_HOME/starship.toml` is a regular file (`overrides`); Starship's own prompt init shall run once per interactive bash. | F29 native Starship config | J-TH-14, J-TH-12 |
| TH-055 | The Feature shall install the Starship executable at the version and checksum of `pins.json` (`delivery.pins`), and a prompt shall not require any other tool. | 08; TOOL-041 | J-TH-13 |

## Generation and refresh

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-060 | Where the marker of the Feature exists and names the feature version of the executable, `aibox refresh` shall render the theme part into the same generation as the tmux files, list its files in `manifest.json` with owner `aibox`, mode `0644`, source and output hashes, and apply to it the staging, validation, atomic pointer switch, retention and recovery rules of `terminal-workspace@v1` (TW-010 to TW-017, TW-197) (gap G3). | 19 (stage, validate, switch); TW-010 | J-TH-10 |
| TH-061 | The bytes of the theme part shall depend only on the validated intent and the catalog (`generation.determinism`), so that equal inputs give equal bytes and an equal generation ID, and never on a native override, the home state, the time or a previous generation. | TW-012; 19 deterministic | J-TH-10, J-TH-12 |
| TH-062 | The scopes `tmux` and `all` shall render the theme part where the Feature is installed; the scope `theme` and the invocation values `theme` and `mode` shall remain refused as `terminal-workspace@v1` TW-199 states; the warning `theme_deferred` shall be emitted on `all` only where the Feature is not installed (gap G1, Q1). | 18 refresh scopes; TW-199 | J-TH-10, J-TH-15, J-TH-35 |
| TH-063 | The generated `tmux/tmux.conf` of a generation that contains `tmux/palette.conf` shall end with the line `generation.tmuxInclude.line`; a reload shall, before the `source-file` of the new generation, reset the options and the environment variable that the previous `palette.conf` set and the chooser key it bound, so that the running server equals a server started from the new generation, and a generation without `palette.conf` shall leave no option of the previous palette set (gap G4). | TW-201; 11 (reload without stale state) | J-TH-10, J-TH-22 |
| TH-064 | `changedFiles` shall list every created or replaced file of the theme part, and a refresh whose generation ID equals the selected one shall return `no_change` with `changedFiles` `[]` and no write. | TW-193 | J-TH-10 |
| TH-065 | `rebuildRequired` shall be true if and only if the definition selects the Feature `workspace/theme` and its marker is absent or names another feature version than the selected one; in that case aibox shall write no theme file and shall not fail; in every other case, including a change of theme, mode, variant, prompt, emphasis or override on an installed Feature, it shall be false (gap G2, Q1). | 18 refresh (rebuild vs live); AC-UX live edit not misreported | J-TH-11, J-TH-31, J-TH-35 |
| TH-066 | `sessionRestartRequired` shall not be set by any change of the theme part (TW-194 lists no such item). | TW-194 | J-TH-11, J-TH-22 |
| TH-067 | A theme or prompt change shall not kill, create or restart a pane, window, process or container; where aibox cannot make a surface current it shall report the surface state of `liveness.states`, never a restart. | TW-195; 09 no implicit restart | J-TH-22, J-TH-31 |
| TH-068 | The CLI result and the MCP result of the same logical `refresh_workspace` request shall be equal as TW-200 states, for a request that renders the theme part, and both shall be valid against `terminal-workspace` `schemas/local-operation-result.schema.json`. | 03 parity; TW-200 | J-TH-15, J-TH-35 |
| TH-069 | A theme intent that fails validation, an unreadable catalog or a render error shall make `refresh` refuse with `invalid_input` before any change and shall never leave a generation with a tmux part and no theme part. | TW-195 (failed validation leaves working config) | J-TH-16 |

## Live versus rebuild

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-070 | aibox shall report for each surface of `liveness.surfaces` one state of `liveness.states` chosen by `liveness.table`, equal to `fixtures/liveness/cases.json`, and shall report every surface as `rebuild` where `rebuildRequired` is true. | 18; 11 | J-TH-11 |
| TH-071 | `aibox-theme status --format json` shall be valid against `schemas/theme-status.schema.json`, read the current generation, the marker, the choice file and the native paths by `stat` only, and change no file, record or tmux state, make no network connection and start no process except its own tmux query. | 18 diagnostics read-only | J-TH-11, J-TH-18 |
| TH-072 | The shell init shall define `__aibox_theme_sync` as `liveness.shellSync` states, shall source `theme/env.sh` again at a prompt only when `generated/current` points to another generation, and shall send no key to any pane. | v0 refresh-theme tier 1 (replaced) | J-TH-14 |
| TH-073 | No command of this version shall use `send-keys` to a pane that it does not own. | 13 security | J-TH-18, J-TH-23 |
| TH-074 | The documentation shall present the table of `liveness.table` and a test shall find every state of it and every surface of `liveness.surfaces` in the page `live-versus-rebuild`. | 15; AC-UX | J-TH-17 |

## Overrides and the choice file

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-080 | aibox shall apply the native override of each consumer by the path and rule of `overrides.consumers` (tmux `user.conf` layered, Starship `starship.toml` replaces, Yazi `yazi` directory replaces, lnav `config.json` layered), shall count a native path only if it is of the stated kind and no symbolic link, shall report any other as `ignored` and never follow it, and shall equal `fixtures/overrides/cases.json` (Q8). | 08 and 19 (durable user override: tool-native user files in persistent home) | J-TH-12 |
| TH-081 | aibox shall never create, modify, delete, chmod or read the content of a native override file, and the SHA-256 of every native override file and of the choice file shall be equal before and after any number of refreshes, `choose` calls without them, and a rebuild. | 19 (user files last, never overwritten); TW-015 | J-TH-12, J-TH-32 |
| TH-082 | The overrides shall survive a rebuild where the home is persistent (`overrides.premises.P1`), and the documentation shall say that without a persistent home they do not. | 08 (persistent home); native-starters | J-TH-32, J-TH-17 |
| TH-083 | `aibox-theme show CONSUMER` shall print the generated file of the current generation of that consumer, byte-equal, so that a user can start a native override from it, and shall fail with exit 1 and a message where there is no generation. | 08 native files never copied back | J-TH-12 |
| TH-084 | Where the definition sets `emphasis_overrides`, aibox shall apply them as the project-level override and shall give them precedence over the authored attributes of the variant (TH-041). | F27 | J-TH-05 |
| TH-085 | The choice file shall be written by `aibox-theme choose` only, as `overrides.choiceFile` states, and shall be deleted by `choose --clear` only. | 19 | J-TH-09, J-TH-12 |

## The chooser

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-090 | Where `tmux.theme_switch.enabled` is true (default), `palette.conf` shall bind `prefix-key` (default `T`) in the prefix table to the menu of the chooser (`chooser.menu`) listing the configured theme ids, the mode toggle where `include-mode-toggle` is true, the restart item and Cancel, equal to `fixtures/chooser/cases.json` `menus` and to the block of the render goldens; where disabled it shall bind nothing (Q9, gap G7). | v0 theme_switch_binding; TW-074; F20 | J-TH-09, J-TH-21 |
| TH-091 | `aibox-theme choose --theme ID` shall write the choice file from the family, mode and variant of the catalog id and then run `aibox refresh --scope tmux`; `--toggle-mode` shall flip the effective mode, keep the family, drop the variant and refuse (exit 1, `invalid_input`) a family without that mode; `--clear` shall remove the file and refresh; each result shall equal `fixtures/chooser/cases.json` `apply`. | F20; v0 theme_cmd | J-TH-09 |
| TH-092 | `aibox-theme restart-tools` shall list the open panes that run `yazi`, `lnav` or `lazygit` in the tmux server of the session, ask for consent with a menu unless `--confirm false` (set by `confirm-restart-tuis`), and respawn only the consenting panes with `respawn-pane -k` and their own start command; it shall never touch a harness pane, the pane that runs it or a pane of another user and shall use no `send-keys` (Q9). | v0 tier 2; 13 | J-TH-23, J-TH-31 |
| TH-093 | aibox shall refuse a `theme_switch.themes` entry that is not a catalog id, a duplicate, more than 32 entries and a `prefix-key` that is not one ASCII letter or digit, with `invalid_input` before any change. | v0 validation; TH-037 | J-TH-16, J-TH-18 |

## Delivery

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-100 | The Feature `workspace/theme` shall have the manifest of `delivery.feature` (id, options, `installsAfter`, no forbidden metadata, targets debian-13 amd64 and arm64), and its documentation shall name that the theme part needs `workspace/terminal`. | tool-catalog TOOL-040; 08 | J-TH-13 |
| TH-101 | `install.sh` shall run as root, read `/etc/os-release` and `dpkg --print-architecture` first, install exactly the items of `delivery.feature.installs` with modes 0755 (executables) and 0644 (data), select binaries by architecture and verify each SHA-256 against `SHA256SUMS`, fail with `AIBOX_FEATURE_VERIFICATION_FAILED` on a mismatch, run no command at container start and fetch no third-party item except those of `pins.json`. | TOOL-040, TOOL-041; terminal-workspace TW-008 | J-TH-13 |
| TH-102 | `features/src/workspace/theme/pins.json` shall be valid against `schemas/pins.schema.json`; the installer shall fail the build for an unverified entry; `fixtures/delivery/pins.draft.json` shall be the draft with every unverifiable value null and `unverified`; the acceptance gate shall refuse an unverified pin. | TW-022 | J-TH-13 |
| TH-103 | The shell init shall behave as `delivery.shellInit.behaviour` states, shall change nothing in a non-interactive shell, shall be absent without the Feature, and shall leave the recovery shell of `aibox attach` working when `generated/current` is absent, dangling or broken. | TW-007; LC-148 | J-TH-14, J-TH-36 |
| TH-104 | The marker `feature.json` shall record the feature version and the items of `pins.json`; `aibox` shall compare its own feature version with it before it renders the theme part and `aibox-theme --version` shall equal the feature version. | TW-020 | J-TH-13, J-TH-11 |
| TH-105 | `aibox-theme` shall honour no directory, home, socket or binary override from the environment except `executables.aibox-theme.inputsFromEnvironment`, shall make no network connection, shall write only the choice file, and shall bound every read (a native path by `stat`, the generation files to 1 MiB each). | TW-004; harness-state D23 | J-TH-18 |
| TH-106 | `examples/customized` shall select the Features `workspace/terminal` and `workspace/theme` and set `customizations.aibox.workspace` to the `delivery.example.documentedChoice` with a comment that names the page of the documentation, and the example shall remain valid against `workspace-customization@v1`. | roadmap V1-12 demo | J-TH-30, J-TH-01 |

## Documentation and acceptance

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| TH-110 | The documentation shall hold the pages of `docs.pages`: the theme page (families, modes, variants, accessibility), the gallery, the prompt page (eight presets with samples, font class and Nerd Font note), the native-overrides page and the live-versus-rebuild page with the refresh and status examples of `docs.responseExamples`, and the v1 site shall build with every page in the navigation. | roadmap V1-12 docs; 15 | J-TH-17 |
| TH-111 | The gallery shall list exactly the 82 variants with the content of `docs.gallery.each`, generated from the catalog, and a test shall find each id once and no variant missing. | roadmap V1-12 docs | J-TH-17 |
| TH-112 | The documentation shall state that the scope `theme` is not offered, that a theme change needs `aibox refresh` and that `aibox refresh` outside the container is refused (terminal-workspace TW-019). | OI-345 | J-TH-17 |
| TH-120 | The phase V1-12 shall not be accepted while a journey of kind `offline-tmux` (J-TH-21 to J-TH-23) is skipped, and host evidence shall follow `schemas/host-evidence.schema.json` with booleans, counts, versions and digests only. | TW-202; standard-spec-driven-development §8 | J-TH-21, J-TH-22, J-TH-23, J-TH-30 |
| TH-121 | The unverified premises U1 to U4 and P1 shall be verified by their checks before the phase is accepted; a premise that fails shall be recorded as a gap in the evidence and shall not be reported as working. | standard-spec-driven-development (verify independently) | J-TH-21, J-TH-31, J-TH-32 |
