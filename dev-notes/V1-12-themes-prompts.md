# V1-12 restore themes and prompts

V1-12 implements the frozen specifications `workspace-theme@v1`, `terminal-workspace@v3` (code of V1-11 was at v1; v2 and v3
deltas are done here) and `operator-interface@v3` (re-pointed from v2; v4 belongs to a later phase and is not implemented).
Implementation commits never change `spec/`. Branch: `feat/v1-12-impl` (implementation track; the acceptance suite
`tests/acceptance/v1-12` is written by a separate track and was not read here).

## Plan and status

| Package | Delivery | Where | Status |
|---|---|---|---|
| WP1 | terminal-workspace v1 to v3: `@aibox_role`, status-format reshape, palette include and reset, terminal signals, preview part, attention background work, `-u` for tmux clients, feature version 1.1.0 | `internal/terminal/*`, `cmd/aibox-tmux`, `cmd/aibox-agent-signal`, `features/src/workspace/terminal` | done (see Open work) |
| WP2 | theme core (37 families, 82 variants, selection, emphasis, contrast, renderers), theme part of the refresh, `aibox-theme` | `internal/theme`, `internal/terminal/{render,refresh}`, `cmd/aibox-theme` | done |
| WP3 | opt-in Feature `workspace/theme`, verified Starship pin, shell init, example | `features/src/workspace/theme`, `features/test/theme.test.mjs`, `examples/customized` | done |
| WP4 | documentation, generated gallery and prompt tables, offline gate, this note | `docs-site/content/docs/workspace`, `scripts/spec/build-theme-docs.py`, `scripts/spec/check-theme-docs.py`, `scripts/verify-v1-12.sh` | done |

## Requirement trace

| Requirement | Code | Test |
|---|---|---|
| TW-051 (`@aibox_role`) | `internal/terminal/session/build.go` setRole | `session_test.go` |
| TW-018, TW-201 (palette include, reset of palette options and `AIBOX_THEME_ID`) | `render/conf.go`, `render/reload.go`, `render/api.go` ReloadSteps(prevPalette) | `render/theme_part_test.go`, `golden_test.go`, `tmux_test.go` |
| TW-074, TW-075, TW-282 (chooser row, keys text, lnav `-I`) | `render/keymap.go` KeymapWithTheme, `cmd/aibox-tmux` | `render/theme_part_test.go` (fixtures `keymap/theme*.json`) |
| TW-190 to TW-199, TW-280, TW-281 (parts, `rebuildRequired`, `theme_deferred`) | `refresh/parts.go`, `refresh/execute.go` | `refresh/parts_test.go` (`theme-cases.json`) |
| TW-283 (terminal signals) | `internal/terminal/signals`, `session/start.go` | `signals_test.go` |
| TW-290 to TW-292 (preview part, Yazi version) | `refresh/parts.go`, `internal/terminal/seam` | `refresh/parts_test.go` (`preview-cases.json`, `yazi-version-cases.json`) |
| TW-291 (`YAZI_CONFIG_HOME`) | `features/src/workspace/terminal/profile.d/aibox-tmux.sh` | `features/test/terminal.test.mjs` (`yazi-config-home-cases.json`) |
| TW-300 to TW-302 (background work) | `attention/{model,driver}.go`, `session/backend.go`, `cmd/aibox-agent-signal` | `main_test.go` TestHookInputReplay (19 cases) |
| TW-020 (feature version) | `internal/terminal/featureversion`, `devcontainer-feature.json`, `lib/catalog.sh` | `cmd/aibox-status`, `terminal.test.mjs` |
| TH-001 to TH-049 (catalog, selection, emphasis, accessibility) | `internal/theme/*.go` | `internal/theme/golden_test.go`, `rules_test.go` (82 digests, 10 render cases, contrast audit) |
| TH-060 to TH-069 (theme part in the generation) | `refresh/parts.go`, `render/generate.go` | `refresh/parts_test.go` |
| TH-070, TH-071, TH-083, TH-085, TH-090 to TH-093, TH-105 | `cmd/aibox-theme/main.go` | `cmd/aibox-theme/main_test.go` (status fixtures, chooser cases) |
| TH-072, TH-103 (shell init) | `features/src/workspace/theme/init/init.sh`, `profile.d`, `install.sh` | `features/test/theme.test.mjs` |
| TH-100 to TH-102, TH-104 | `features/src/workspace/theme`, `scripts/v1-05-features.mjs` | `features/test/theme.test.mjs` |
| TH-106 | `scripts/spec/render-devcontainer-examples.mjs`, `examples/customized` | `validate-examples.mjs`, `cmd/aibox` TestV104StarterCLIMCPParity |
| TH-049, TH-074, TH-110 to TH-112 | `docs-site/content/docs/workspace/*.md` | `scripts/spec/check-theme-docs.py` |
| TW-302 (docs) | `attention.md#background` | `check-terminal-docs.py` |

## Readings

- **R-1 status rows.** `status-format[0]` and `[1]` follow the v3 golden exactly (`#{?narrow,LEFT,LEFT+right}`); the V1-11 work-around `wideForm` was removed.
- **R-2 tmux `-u`.** Every tmux client of the helpers (`refresh/tmuxops.go`, `session/start.go`) passes `-u`: without it a non-UTF-8 locale makes tmux 3.5a replace TAB and non-ASCII by `_`. No argv golden fixes an invocation without `-u`, so this is not a spec defect. Test: `TestRealTmuxOutputIsUTF8UnderCLocale` (LC_ALL=C).
- **R-3 authored attributes.** The renderers follow the goldens: the reference model renders with `authored=None`, so variant `attributes` do not enter the decoration roles (see SD-1).
- **R-4 `aibox-theme choose --client`.** The synopsis has no `--client`, but TH-091 says the outcome is reported with `display-message -c <client>`. `menu --client NAME` therefore rewrites the commands of `chooser.tmux` to pass `--client NAME` to `choose` and `restart-tools` (the name matches `^[A-Za-z0-9/._:@%+=-]{1,128}$`, so it needs no quoting) and runs the rewritten menu with `source-file -` on stdin, `display-menu -c NAME`. `--client` is optional on `choose` and `restart-tools`.
- **R-5 `restart-tools` consent.** Without `--confirm false` the command opens a `display-menu` Yes/No on the client whose Yes runs `restart-tools --confirm false`; it never respawns before consent. Eligibility follows TH-092 (role `files` and command `yazi`; or `argv[0]` basename `yazi`/`lnav` equal to the process name of the pane PID); `$TMUX_PANE` is never respawned.
- **R-6 `status` source of truth.** `status` reads only the marker, `theme/selection.json`, the choice file and `stat` of native paths. "A tmux server runs" is a connection to the TW-004 Unix socket that is opened and closed at once (owner decision: a socket file is not trusted); no process is started, and a stale socket file reports `tmuxServer` false. Tests: `TestStatusReadsTheSocketByConnecting` and the "stale tmux socket" case of J-TH-11.
- **R-7 defaults.** `--format` of `status` and `list` defaults to `text`; `json` is explicit.
- **R-8 preview assets.** The test seam `AIBOX_TEST_TW_PREVIEW_MARKER_ROOT` (twtest) replaces the preview root; in a twtest build the assets must be owned by the running user, because a test cannot create root-owned files (`seam.AssetOwner`).
- **R-9 `requires`.** `workspace/theme` lists `workspace/terminal` as `installsAfter` only (a soft order, `optionalAfter` of the catalog row): `requiresMeaning` says the installer does not enforce it.

## Spec defects

- **SD-1 (TH-048, `emphasis.roleRule` against `fixtures/emphasis/cases.json` and `fixtures/render`).** The requirement and the rule say that the authored `attributes` of a variant enter the role attributes; the Python reference (`workspace_theme_reference.py` `role_attrs(..., authored=None)`) and every golden render without them. The goldens win in the code (the digest of every render case depends on it). The variant `attributes` member is read and validated but does not change the output. **Decision of the integration owner:** keep the goldens; the contradiction between `emphasis.roleRule` and the goldens is recorded here for workspace-theme@v2, which must either change the rule or regenerate the goldens (and the Python reference).
- **SD-2 (`interfaces.json errors.choice_invalid` against `schemas/theme-status.schema.json`).** The text says that `status` reports `choiceIgnored`; the status schema closes the top level without such a member. The JSON stays valid against the schema; the text form of `status` prints "choice file: ignored".
- **SD-3 (`chooser.menu` against `fixtures/render/*/files/theme/chooser.tmux`).** The interface says the menus use `display-menu -c NAME`; the golden file has no `-c`. See R-4: the file is generated as the golden and `aibox-theme menu` adds the client.
- **SD-4 (`delivery.feature` of workspace-theme against terminal-workspace TW-020).** `interfaces.json` writes "workspace/terminal 1.1.0 (terminal-workspace@v2)", the version of `terminal-workspace@v3` is the same 1.1.0; no conflict, noted because the text names v2.
- **SD-5 (`fixtures/render/reload-theme-cases.json` `previousOptions` against TW-201 and `option-cases.json`).** TW-201 resets every option name that the previous `tmux.conf` sets; the list omits `@aibox_status_hide_right_below`, `@aibox_status_single_row_below` (set since the TW-093 conditionals), `@aibox_layout` and `@vim_navigator_mapping_down`. The product resets them (the requirement wins); J-TW-28 accepts exactly these extra `set-option -gu` commands (V1-11 READINGS R-RESET-OPTIONS). For terminal-workspace@v4.
- **SD-6 (J-TH-08 "read `starship config`").** In Starship 1.28.0 `starship config` without arguments starts an editor; the journey reads `starship print-config` (READINGS TH-R26). For workspace-theme@v2.
- **SD-7 (`operator-interface@v3` `interfaces.json` `parity` against terminal-workspace).** It names the `tw:` scenarios of terminal-workspace@v2; v3 has the same bytes, and the V1-09 suite now reads them from v3.
- **SD-8 (`check-specs`).** `check-specs --base origin/main` reports 91 errors in the frozen `CHANGES.md` of environment-lifecycle@v2 and harness-state@v2; `overview.md` calls them upstream (READINGS TH-R17).

## Round 2: findings of the independent verification

Decisions are those of the integration owner. Each fix has a test that fails without it.

- **B1 (registry).** settings-and-logging@v2 registers `AIBOX_THEME_` and `AIBOX_FZF_BASE`; `internal/settings/registered.go` and its drift test follow the v2 fixture. Tests: `TestCFG045EveryExportedNameIsRegistered` (scans every `AIBOX_` name that generated files and Features export), `TestJCFG25ThemedWorkspaceEnvironment`, J-CFG-25 in the V1-06 suite (now v2), J-TH-23 (the real `aibox refresh`, `inspect`, `mcp serve` and `aibox-theme choose` in a themed pane of real tmux, plain and after sourcing `env.sh`, in an environment that is not cleaned; the real menu picks a theme). `AIBOX_TEST_TH_BIN_DIR` is read only by `aibox-theme` and is not registered for `aibox`, so the journey runs `aibox` through a shim that removes it.
- **M1 (mark outlives the done TTL).** J-TW-10 checks that the background mark stays after the done TTL and after an older done timer fires; the mutant "expire also clears working with background" fails 5 checks. Unit: `TestExpireLeavesBackgroundWorkingAlone`.
- **M2 (YAZI_CONFIG_HOME).** The contract wins: the profile hook exports it in every interactive shell, also with `AIBOX_TMUX_AUTOSTART=0` and inside tmux (TW-291, TW-021). R-YAZI-HOOK of the V1-11 readings is corrected; `terminal.test.mjs` and J-TW-29 check the three conditions.
- **M3, M4 (host script).** `scripts/verify-v1-12-host.py`: shell checks on a pty; `refresh_workspace` over MCP sends `expectedInputDigest` (TW-191) with a positive control for scope `tmux`; status read after the tmux server starts; `native_override`/`native` expected; `openTools` check dropped; pane ids and pids compared before and after (not a window count); schemas checked with the V1-11 validator; J-TH-32 clears its choice and native files at its end. `--selftest` runs every journey against a stand-in for a correct product (must pass) and against 17 single-defect variants (the named check must fail); without the pty the self-test fails. **No host run has been made (no Docker here).** Named gaps in `host-run.json`: premise U1 (Yazi ignores a `yazi.toml`), premise U2 (precedence of a user `ui.theme` in lnav; the generated config and the `lnav` function are checked), the rebuild step of J-TH-31 (J-TH-32 rebuilds), and in J-TH-36 the host `aibox attach` itself, which needs a V1-08 policy file and an aibox-labelled container: the delegated `docker exec -it CONTAINER bash` of LC-147 is run on a pty, and `--harness` is not run.
- **M5 (limit, no code change).** A context compaction can clear the background mark until the next prompt (the SessionStart event resets the state); whether Claude sends that event in the middle of a turn has not been observed. Documented in `attention.md#background` (checked by `check-terminal-docs.py`). Candidate for terminal-workspace@v4: a SessionStart with source `compact` leaves a `working` mark alone.
- **Minor findings.** (1) `;` message and (2) separator value in a pane path: the tmux backend escapes a trailing `;` as `\;` and splits with a limit; (3) race between refresh and a signal: `evaluate` settles in up to three passes and the done-to-idle step is a conditional `if-shell -F` on state and timestamp (`ExpirePane`); (4) the chooser shows only the `aibox: ` reason and doubles `#` (display-message expands formats); (5) rollback resets the palette of the failed generation; (6) the bashrc block of an earlier version is replaced; (7) `init.sh` re-sources `env.sh` at the next prompt (tested by switching `current`); (8) the session log is read in J-TW-10; (9) J-TH-11 counts only `aibox` calls. `Clean` also removes U+241F (the unit separator of the pane format), a deviation from "control characters only" that keeps a value from splitting a record.
- The V1-11 fake tmux gained `if-shell -F`, the `;` rule of `cmd_parse_from_arguments` and `#{==:}`/`#{&&:}`.

## Third-party pins

Starship 1.28.0 (`features/src/workspace/theme/pins.json`, status `verified`): both musl archives (`x86_64` and `aarch64`) of the release `v1.28.0` were downloaded on 2026-12-19 from `github.com/starship/starship/releases`; the SHA-256 of each equals the content of the `.sha256` file that the producer publishes next to the archive (`fbb1a6b1…0e04` amd64, `d29296fa…a499` arm64). The checksum comes from the same release page: there is no independent signature. The pins of `workspace/terminal` (tmux, Yazi, lnav, PowerKit and three plugins) are unchanged and remain `unverified`; they were not touched by V1-12 and need the Feature build (TW-022).

## Logbook

1. Moved the readers of `terminal-workspace` and `operator-interface` to v3; status-format golden; tmux `-u`.
2. Background work of a Claude pane (TW-300, TW-301); `@aibox_role` (TW-051); terminal signals (TW-283).
3. Theme core with goldens (catalog, selection, emphasis, contrast, renderers, chooser, liveness, overrides).
4. Theme part in the generation (palette include, reset, chooser key), theme and preview parts in `aibox refresh`, feature version 1.1.0, `YAZI_CONFIG_HOME`.
5. `aibox-theme`.
6. Feature `workspace/theme` with the verified Starship pin; example; documentation and its generators; gate script.

7. Integration round 1 (commit b6fbbdc2, image `localhost/aibox-docs-build:v112` id cbca10035916, gates run with `--pid=host --cgroups=enabled`, no Starship variable): `scripts/verify-v1-12.sh` exit 0 (48 of 48 journeys: J-TH-01..23 and J-TW-01..23, 27..29, journeys in parallel, 900 s limit each); `scripts/verify-v1-11.sh` exit 0 (26 of 26, at terminal-workspace@v3 and operator-interface@v3); `scripts/verify-v1-09.sh` exit 0 (operator-interface@v3). Harness unit tests: v1-11 47 OK, v1-12 34 OK, v1-09 186 with 1 failure (`test_j07_fails_cleanly_without_the_inputs`, also on the baseline) when run as uid 65534. Triage: `reviews/v112-int1-triage.md`. The gate image carries the pinned Starship at `/opt/aibox/pinned/starship` (Containerfile; `scripts/check-starship-pin.py` compares it with `pins.json`).

8. Integration round 2 (image `localhost/aibox-docs-build:v112`, `--pid=host --cgroups=enabled`, `ACCEPTANCE_JOBS=3`). Candidate d4e44fde: the first `scripts/verify-v1-12.sh` run (at faf30fcf) failed on the harness unit test `test_no_harness_exception` (J-TH-23 raised `UnboundLocalError` in the cleanup of the new themed-pane cases when the setup failed; fixed in d4e44fde); the plain rerun at d4e44fde exit 0, then `verify-v1-11.sh` exit 0, `verify-v1-09.sh` exit 0, `verify-v1-06.sh` exit 0. `go vet ./...`, `go test ./...` and `go test -race` on the changed packages pass; `gofmt -l` is empty. V1-06 harness unit tests: 46 OK after 6cd02ad4 (the table has 42 journeys); the V1-06 acceptance run itself needs rootless podman and a debian image (not available here); J-CFG-25 and J-CFG-14 were run against the built binary only. The V1-06 gate was not rerun after 6cd02ad4 (a unit-test count only).

## Open work

- Round 2 changed `scripts/verify-v1-12-host.py` without a run on a host: the first run on a disposable host may show defects of the script itself (the self-test checks it against a stand-in only).
- The host journeys J-TH-30 to J-TH-36, J-TW-24 to J-TW-26 and the premises U1 to U6 and P1 need a disposable host (human phase). Premise U5 (PowerKit reads the custom theme at its first start) needs `--powerkit`; the pinned PowerKit is not in the gate image.
- `aibox-theme status` omits `openTools` (optional member of the schema; decision of the integration owner: omission is allowed).
- J-TH-17: the v0 site build comparison stays with the V1-02 suite (a note is recorded).
- J-TH-08 uses the pinned Starship of the gate image (`/opt/aibox/pinned/starship`, image `aibox-docs-build:v112` or later); `AIBOX_ACCEPTANCE_STARSHIP` overrides it. Without either it fails with `missing input: starship`.
- J-TH-23 reads `/proc/<pane pid>/comm` as TH-092 requires; a sandbox whose `/proc` does not show the pids tmux reports (a nested rootless container) fails the three restart-tools cases with `missing input: a /proc that shows the pids tmux reports`. Run the gate with a container that has its own `/proc` (`--pid=host --cgroups=enabled` where rootless podman needs them).
- The third-party pins of `workspace/terminal` stay unverified (see above).
- V1-11 workarounds that the v3 fixtures still need (checked against `fixtures/results`): R-NOSERVER (only `refresh-succeeded` and `refresh-managed-integration-inactive` list `reload_skipped_no_server`), R-EFFECTS (`refresh-partial` lists two of the effects) and R-DETACH (SD-12). The workarounds for SD-03, SD-04, SD-05 and SD-06 are closed in v3 and were removed or are no-ops.
