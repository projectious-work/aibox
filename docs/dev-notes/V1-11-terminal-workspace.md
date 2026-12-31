# V1-11 restore the terminal workspace

V1-11 implements the frozen specifications `terminal-workspace@v1` and
`operator-interface@v2` (`spec/terminal-workspace/v1/`, `spec/operator-interface/v2/`).
Implementation commits never change `spec/`. Status: merged on `feat/v1-11-terminal-workspace` (implementation, acceptance tests
`tests/acceptance/v1-11`, the migration of `tests/acceptance/v1-09` to operator-interface@v2);
verification round 1 fixed (B-1..B-3, W-1..W-6, H-1..H-7). The host run (J-TW-24 to J-TW-26)
is a human phase; the pins it waited for are verified (H-8, "Verified pins").

## 2026-12-15 Plan

| Step | Delivery | Where |
|---|---|---|
| 1 | Port of the refresh use case for the adapters | `internal/terminal/refresh/api.go` |
| 2 | Session plans and the renderer (tmux.conf, keymap, status layout, titles, manifest, reload steps) | `internal/terminal/plan`, `internal/terminal/render` |
| 3 | Local record store, retention, tombstones; refresh, reconciliation, local `inspect_operation` | `internal/terminal/localstore`, `internal/terminal/refresh` |
| 4 | Attention model, status collectors, session library, session log | `internal/terminal/{attention,status,session,sessionlog}` |
| 5 | `aibox-tmux`, `aibox-agent-signal`, `aibox-status` and the `twtest` seams | `cmd/aibox-*` |
| 6 | operator-interface@v2: registry, grammar, CLI `refresh`, `operation status --context local`, `inspect --request-id`, source `session`, storegen output, tests moved to v2 | `cmd/aibox`, `internal/mcpserver`, `internal/logread`, `internal/usecase`, `internal/knowledge` |
| 7 | Feature `workspace/terminal`, `pins.json`, `profile.d`, publish wiring | `features/src/workspace/terminal`, `scripts/v1-05-features.*` |
| 8 | Documentation pages, docs check, v0-change notes, `examples/customized` | `docs-site/content/docs/workspace`, `scripts/spec/check-terminal-docs.py`, `examples` |
| 9 | Offline gate | `scripts/verify-v1-11.sh`, `scripts/spec/check-terminal-feature.py` |

## 2026-12-15 Trace

### operator-interface@v2 adapters

| Requirement | Code | Test |
|---|---|---|
| OI-006, OI-211, OI-303, OI-345 | cmd/aibox/cmdline.go, refreshcmd.go, help.go, main.go usage; docs-site interfaces and guides pages; docs/adr/0005 | cmd/aibox TestCLIGrammarGoldens (g03, g27, g31, g33, g34), TestContextMustBelongToTheCommand, internal/knowledge TestInterfacePagesFollowTheContract |
| OI-330 (refresh) | cmd/aibox/refreshcmd.go; internal/mcpserver/tools.go refreshWorkspace; internal/terminal/refresh Port | cmd/aibox TestRefreshMapsTheFlagsToTheRequest, TestRefreshRefusesBadFlagsBeforeAnyCall; mcpserver TestRefreshWorkspace* |
| OI-331, OI-036 (local inspect_operation) | refreshcmd.go runLocalOperationStatus; mcpserver inspectOperationLocal | TestOperationStatusLocalUsesThePortAndTakesNoPolicy; mcpserver TestLocalInspectOperationCallsThePort |
| OI-332, OI-101, OI-103, OI-104 (session source) | internal/logread ReadSession; internal/usecase readSession; logscmd.go checkLogs; mcpserver logProps | cmd/aibox TestLogsSessionLocalMatchesR17, TestLogsSessionOperatorMatchesR16, TestLogsRuntimeInLocalMatchesR10, TestLogsSessionAbsentIsSourceUnavailable; mcpserver TestReadLogsSessionMatchesR17, TestReadLogsLocalOffersSessionAndNotRuntime |
| OI-333 (registry) | mcpserver/tools.go, descriptions.go | TestRegistryMatchesTheGoldens (local six tools), TestRefreshWorkspaceIsRegisteredInTheLocalContextOnly |
| OI-334 (schema resource), OI-056 (store golden) | internal/knowledge/store.source.json (v2 sources), generated/ regenerated | knowledge TestEmbeddedStoreIsCurrent, generate_test golden (nine files) |
| mcp output schema | mcpserver/outputschemas/terminal-workspace-v1.local-operation-result.schema.json | TestOutputSchemasAreTheFrozenContractFiles |
| OI-335 | lifecycle/policy.go (existing) | lifecycle TestPolicyRejectedReasonsAreTheSpecifiedSet |
| OI-336 | existing (--request-id on inspect) | TestInspectAcceptsRequestID |
| OI-107/338, OI-113, OI-141, OI-176, OI-250, OI-253/340, OI-280, OI-337/339, OI-341, OI-342, OI-343 | already implemented by V1-09 (readings R-OI-*) | existing tests, now on the v2 paths |
| OI-342 | architecture_test.go (A2, A3, A4 table with RefreshWorkspace via the Port) | internal/architecture |
| OI-344 (r15 truncation) | logread.Process | lifecycle TestReadLogsRuntimeGoldens r15; logread cut test |

### refresh and local store

| Requirement | Code | Test |
|---|---|---|
| TW-006 | refresh/execute.go (probe, reload_skipped_no_server), tmuxops.go | refresh_test TestFirstRefreshWithoutServerThenNoChange |
| TW-010, TW-013 | refresh/fs.go (stage, promote, selectGeneration, cleanLeftovers) | TestLeftoversAreRemovedAndNeverSelected, TestRunningServerReload... |
| TW-014 | refresh/fs.go preflight/checkDir/currentID/verifyGeneration | TestTargetNotOwned, TestSymlinkedConfigHomeIsAcceptedWithWarning |
| TW-015, TW-016 | fs.go ensureStarter (link(2), never replace) | TestExistingStarterIsNeverTouched |
| TW-017 | fs.go pruneGenerations/deleteListed | TestRunningServerReload... (third refresh) |
| TW-019, TW-020 | refresh/marker.go | TestRefusalsLeaveNoRecordAndNoFile, TestPinConflictRefusesBeforeAnyChange |
| TW-190, TW-199 | refresh/refresh.go, service.go (Port) | TestResultsHaveTheShapeOfTheFixtures, TestScopeAllAddsThemeDeferred |
| TW-191 | refresh.go (digest compare, again after the lock) | TestRefusalsLeaveNoRecordAndNoFile |
| TW-192 | refresh.go lock order; localstore/lock.go | TestBusyWhenAnotherRefreshHoldsTheLock, localstore TestLocks... |
| TW-193 | execute.go (no_change) | TestFirstRefreshWithoutServerThenNoChange |
| TW-194 | tmuxops.go sessionRestartRequired | TestRunningServerReload..., TestSessionNeedsNoRestartForLiveSettings |
| TW-195 | tmuxops.go validateCandidate | TestInvalidCandidateFailsWithoutChange, TestRealTmuxReloadKeepsPanes |
| TW-196 | execute.go rollback | TestFailedReloadRestores..., TestFailedRestoreIsPartial, TestFailedReloadWhereNoPrevious... |
| TW-197 | refresh/reconcile.go | TestReconcileMapsEachStateAndNeverResumes |
| TW-198, TW-229 | refresh.go replay | TestReplayAndReuse, TestTombstoneOnlyIDIsReused |
| TW-201 | execute.go + render.ReloadSteps | TestRealTmuxReloadKeepsPanes |
| TW-220..TW-222 | localstore/store.go | store_test TestOpenCreatesPrivateStore..., TestOpenRefusesOpenModeAndSymlink |
| TW-221 | localstore/journal.go on operation.OperationRecordStore | TestFixtureRecordsAreReadableByThePrimitive, TestInvalidFixturesAreRefused |
| TW-223, TW-225 | refresh/inspect.go (own store only) | TestInspectOperation, TestInspectOperationStoreStates |
| TW-224, TW-226, TW-227, TW-230 | refresh/inspect.go | same |
| TW-228, TW-233 | localstore/retention.go | TestRetentionEqualsTheGolden, TestTombstoneKeepsTheFingerprint... |
| TW-232 | localstore/journal.go Finish | TestJournalSuccessPath, refresh tests record assertions |
| TW-230 | refresh.go (operation_record_unavailable) | TestUnusableStoreRefusesBeforeAnyChange |
| TW-270/271 | refresh/runner.go (argv only, 5 s, 64 KiB output) | via fake runner |

### plan and render

| Requirement | Code | Test |
|---|---|---|
| TW-030, TW-031, TW-033..TW-037 (plans, golden) | internal/terminal/plan/plan.go (Build, BuildAll, Layout, SessionName, HarnessPanes via harnessstate.Project) | plan/plan_test.go TestPlansEqualTheGolden (all cases of fixtures/plan/cases.json), TestUnknownLayoutIsRefused, TestSessionNameSanitizing |
| TW-032 (project layer: tmux.layout before layout; invocation override) | plan.SettingsLayout, render.NewIntent IntentOptions.Layout, Config.Layout | render TestLayoutSettingPrecedence |
| TW-002, TW-092, TW-111, TW-162 (validation, refusal with path) | render/config.go (closed schema tree), title.go | TestInvalidTitleFormatsAndValuesAreRefused, TestOtherRefusals |
| TW-010..TW-012 (file set, manifest, generationId, determinism) | render/generate.go | TestGenerationIsDeterministicAndVerifies, TestManifestInvalidFixturesAreRefused |
| TW-018 (no colour literal, no palette.conf) | render/conf.go | TestConfHasNoColourLiteral |
| TW-070, TW-073, TW-074 (keymap, chooser) | render/keymap.go, conf.go | TestKeymapEqualsTheGolden, TestConfBindingsEqualTheKeymap |
| TW-071 (plugins before aibox bindings, C-Down, no C-j) | render/conf.go (@vim_navigator_mapping_down, plugin run-shell before options and bindings) | TestConfBindingsEqualTheKeymap; plugin-owned bindings are runtime (host/offline-tmux journeys) |
| TW-072 (keys text) | render/keymap.go KeysText | none beyond compile (F4 prints it) |
| TW-090, TW-091, TW-095, TW-096 (options, header rows) | render/options.go | TestOptionsEqualTheGolden (14 cases, sequential evaluation), TestRealTmuxAcceptsTheCandidate |
| TW-110 (segment lists) | render/status.go | TestStatusLayoutEqualsTheGolden |
| TW-116 (provider default URLs) | render/status.go DefaultStatusURL | TestProviderURLs |
| TW-161, TW-164, TW-166 (title expression, preview, off) | render/title.go, options.go | TestTitleEqualsTheGolden, TestRealTmuxKeepsHostileValuesLiteral |
| TW-168 (pane-died[90]) | options.go | option goldens |
| TW-195 (guard of plugin run-shell by @aibox_validating) | render/conf.go | TestRealTmuxAcceptsTheCandidate (tmux 3.5a, skipped if tmux absent) |
| TW-201 (reset commands) | render/reload.go ResetCommands, ReloadSteps, ReloadStepTolerates | TestReloadStepsEqualTheGolden, TestReloadStepsFromAGeneration, TestRealTmuxReloadResetsTheState |
| TW-270 (no injection in the conf) | render/conf.go quote | TestRealTmuxKeepsHostileValuesLiteral |

### helpers

| Req | Code | Test |
|---|---|---|
| TW-003, TW-004 | cmd/aibox-*/main.go (env inputs HOME, XDG_*, TMUX, TMUX_PANE only), internal/terminal/seam | cmd/*/main_test.go |
| TW-007 | aibox-tmux is never called by attach (no code in lifecycle) | - |
| TW-009 | session.FirstRender, Env.Start | TestStartWithoutGenerationUsesTmuxDefaults (failure path) |
| TW-023 | Builder.command (plain shell + notice), Env.Start | TestStartCreatesThenResumes |
| TW-030 | cmd/aibox-tmux cmdPlan (generation file or --project via plan.Build) | TestPlanReadsTheGenerationAndEqualsTheProjectPlan |
| TW-036, TW-050, TW-051, TW-052 | session/build.go, session/start.go | TestPlansBuildAsTheGolden (all 26 fixture plans in real tmux), TestStartCreatesThenResumes |
| TW-053 | Env.Start (-f when include line absent; base-index, pane-base-index, renumber-windows set) | TestStartCreatesThenResumes, TestIntegrationActiveNeedsTheExactIncludeLine |
| TW-054 | session.TitleStack, RestoreTitleOnly, Env.attach (signal forwarding) | TestTitleStackWritesOnce, TestRestoreTitleIgnoresNonDeviceTargets |
| TW-055 | Env.SwitchLayout, Env.apps | TestSwitchLayoutReplacesAllWindows, TestAppsListIsSortedAndFiltered |
| TW-056 | session.PaneRun, cmdPane | TestPaneLifecycle |
| TW-072, TW-075 (logs) | cmdKeys, cmdLogs | (keys depends on render.KeysText of F3) |
| TW-112..TW-114, TW-118 | internal/terminal/status/collect.go, list.go | status_test.go |
| TW-116, TW-117 (partly), TW-119 | status/provider.go | TestProviderPollsOncePerTTLAndFailureIsUnknown, TestDefaultsEqualTheFixtureURLs |
| TW-130 | cmd/aibox-agent-signal parse | TestUsageErrors, TestNoTmuxIsSilentSuccess, TestParseAcceptsSynopsis |
| TW-131..TW-135, TW-163, TW-167 | internal/terminal/attention/model.go, driver.go | TestGoldenCasesThroughTheDriver (13 fixture cases), TestSignalRoundTripThroughRealTmux |
| TW-133 | Expire, HandleRefresh, Backend.ScheduleRefresh (tmux run-shell -d) | golden cases done-ttl, TestGolden... |
| TW-136 | session.Git, RepositoryName | TestSignalRoundTripThroughRealTmux (project fallback) |
| TW-140 | attention.WatchCodexQuestion | none (no spec fixture; see Defects D6) |
| TW-141 | hookInput, infer-question in cmd/aibox-agent-signal | TestHookInputIsBoundedAndTolerant |
| TW-161 | cmdTitle (#{E:set-titles-string}) | none yet (needs the generated conf of F3) |
| TW-250 | internal/terminal/sessionlog | sessionlog_test.go |
| TW-270, TW-271 | argument vectors everywhere, 5 s child bound (Tmux.Run, Git), 64 KiB args, 1 MiB hook input | tests above |
| TW-020 (executables --version) | internal/terminal/featureversion | TestVersionIsTheFeatureVersion |

### Feature, docs, gate

| Requirement | File | Check |
|---|---|---|
| TW-008 (Feature, tmux by apt, archives, executables, SHA256SUMS, no TPM) | features/src/workspace/terminal/{install.sh,devcontainer-feature.json}; scripts/v1-05-features.{mjs,sh} | features/test/terminal.test.mjs; scripts/spec/check-terminal-feature.py |
| TW-019/TW-020 marker | install.sh writes /usr/local/share/aibox/terminal/feature.json | terminal.test.mjs (marker members) |
| TW-021 profile.d | features/src/workspace/terminal/profile.d/aibox-tmux.sh | terminal.test.mjs (negative cases), check-terminal-feature.py |
| TW-022 pins | features/src/workspace/terminal/pins.json (draft + repo sources) | check-terminal-feature.py (schema, canonical form, --require-verified); terminal.test.mjs (unverified/null/mismatch refused) |
| TW-023 installsAfter, no require | devcontainer-feature.json via catalog row optionalAfter | metadata.test.mjs, check-terminal-feature.py |
| TW-112 powerkit plugin files | features/src/workspace/terminal/tmux/powerkit-plugins/aibox_*.sh | install test (files present) |
| TW-138 entries document | features/src/workspace/terminal/harness/aibox-attention.entries.json | byte-equal to fixture (check + test) |
| TW-274 docs | docs-site/content/docs/workspace/*.md | scripts/spec/check-terminal-docs.py (+ built site) |
| TW-005 v0 notes (F18-e etc.) | workspace/_index.md "Changed from v0" | check-terminal-docs.py |
| roadmap demo | examples/customized (render script + validator) | validate-examples.mjs, render --check |
| gate | scripts/verify-v1-11.sh | n/a |

## 2026-12-15 Implementation readings

### operator-interface@v2 adapters

- R-F1-1 (OI-344, r15): the greedy secret shape `gh[pousr]_[A-Za-z0-9]{36,}` consumes the tail of the line in step 3, so after redaction the text is exactly 4096 characters and no step-4 cut happens; the v2 fixture r15 and the cut-boundary fixture still require truncated true and truncatedBy line_length. Implemented: an entry is cut (truncatedBy line_length) when the control-stripped text exceeds 4096 characters before the second redaction, or the redacted text does.
- R-F1-2: the Port methods Refresh and InspectOperation are the use-case entry points RefreshWorkspace and InspectOperation of the local context; the architecture A4 table test accepts the Port method Refresh for the use case name RefreshWorkspace.
- R-F1-3: `refresh` accepts no `--context` flag (cli.commands refresh lists none); `operation status` accepts --context local|operator, default operator; --policy with local is usage_error.
- R-F1-4: the MCP outputSchema of refresh_workspace and of the local inspect_operation is a byte copy of terminal-workspace@v1 schemas/local-operation-result.schema.json (it holds two $ref to external $id values, as the SDK accepts).
- R-F1-5: message texts of source_unavailable for the source session are mine (no fixture): session log absent, outside the directory, symlink.

### refresh and local store

- Record route to success is executing -> inspected -> succeeded (operation-core transitions; TW-232 lists executing -> succeeded). The local journal passes through `inspected` (Finish) like environment-lifecycle does.
- changedFiles are relative to $XDG_CONFIG_HOME without the `file:` prefix and list every file of the generation, its manifest, `aibox/generated/current` and the starter `tmux/tmux.conf` where created (fixtures show `aibox/generated/...`); effect resources are `file:generated/<id>` / `file:generated/current` / `tmux:reset` / `tmux:reload` exactly as fixtures/store.
- Request fingerprint = sha256 of canonical JSON of {operation, scope, layout (invocation), projectRoot, configPath}; requestId and expectedInputDigest are not in it, so CLI and MCP (which gives the digest explicitly) have equal records (TW-200). Replay also needs an equal record inputDigest; otherwise request_id_reused.
- A request ID found in a tombstone is always request_id_reused, even with an equal fingerprint (the saved result is gone).
- A non-terminal record found under the same request ID is first reconciled (lock held) and then answered as a replay.
- Order: marker, inspect+digest, definition, pins, render (validation), preflight TW-014 -> all before the lock leave no record; after the lock: retention, reconcile, replay re-check, digest re-check, record `validated`.
- The existing-generation verification (TW-013 target_not_owned) runs before the lock and again before `executing`, so refused stays reachable only from validated/authorized.
- Validation of the candidate runs on the staged directory before it is renamed into place; a rejected candidate removes the staging and ends `failed`/invalid_input with the first line of tmux output.
- tmux reports source-file errors on stdout with exit 1; a failure is exit != 0 or any stderr. The reset tolerates exactly "table aibox_layouts doesn't exist".
- The running session's layout is read from the session option `@aibox_session_layout` (F4 must set it), else the previous generation's `@aibox_layout`.
- Native starter is written with absolute paths for both source-file lines (the spec text shows `$XDG_CONFIG_HOME` for the user.conf line; tmux would not expand it where the variable is unset).
- Reconciled records carry error code `operation_interrupted` (category interrupted, nextAction inspect_operation; partial: partial_failure/manual_recovery) because the spec fixes no code.
- Lock file is `.refresh-<sha256(root NUL config NUL local)>.lock` (TW-226) although interfaces.json record.tombstone.locks says `.refresh.lock (per project)`.
- The reload failure result carries evidence `operation-record:<id>` (fixture refresh-reload-failed shows `[]` although a record exists).
- A `reload` that fails after the pointer moved with no previous generation removes `current` (restore = no pointer) and unsets the options of the new generation.
- Leftover generation entries that retention does not delete (TW-017 "report in the human output") are not surfaced: Data is closed and the Port returns a Result only.
- Marker items: only items listed in the marker are compared (aibox executables only if the marker lists them); version tokens compare as whole words (`v` prefix tolerated).

### plan and render

- Process selection (TW-115): the definition selects processkit when it has the Feature key `process/processkit`.
- Default layout is stored in tmux.conf as `@aibox_layout` (extra option, outside the golden) and in Generation.Layout; the four plans are always all rendered. Also `@aibox_status_hide_right_below` 100 and `@aibox_status_single_row_below` 60 are extra options (TW-093).
- `disabled` mode: "no plugin" is read as no PowerKit; the navigation plugins vim-tmux-navigator, tmux-sensible, tmux-yank are loaded in every mode; PowerKit only in `extended`.
- Plugin load order: @powerkit_* and @vim_navigator_* options, then guarded plugin run-shell, then all other aibox options (so tmux-sensible/PowerKit cannot override them), then `unbind-key C-b` and the keymap.
- Duplicate segment names are refused per list (config) and across the four resolved lines (NewIntent), because the union is @powerkit_plugins.
- The `q` binding text names the plan session (fixtures use `aibox`).
- Real tmux: update-environment is an array option, tmux shows one entry per line; the golden is the space join. The validating candidate is guarded with `if-shell -F '#{@aibox_validating}' '' 'run-shell ...'`.
- `unbind-key -a -T aibox_layouts` fails with "table aibox_layouts doesn't exist" on tmux 3.5a where the previous generation had no chooser table; the executor must tolerate it: render.ReloadStepTolerates(step, stderr).
- Plugin entry points (tmux-powerkit.tmux, vim-tmux-navigator.tmux, sensible.tmux, yank.tmux) and the option `@vim_navigator_mapping_down` follow the upstream names but are unverified against the pins (pins are unverified offline).
- generationId digest: SHA-256 of canonical JSON of the normalized derived model (conf hash, keymap, plans, feature version, layout), so explicit defaults give the same ID; per-file sourceSha256 = SHA-256 of {file, intentDigest}.
- Feature version must be non-empty (manifest distributionVersion).

### helpers

- R1 Seams (twtest tag): env vars AIBOX_TEST_TMUX, _PROC_ROOT, _CGROUP_ROOT, _MARKER_ROOT, _NOW in internal/terminal/seam; release build reads none (journeys.md line 9 lists the seams but names no variables).
- R2 Helpers read their configuration from tmux server options that the generated tmux.conf sets (option-cases.json names); the default layout is read from `@aibox_layout` in tmux.conf.
- R3 `aibox-tmux title` and `title --preview` print `#{E:set-titles-string}` for the window; the spec gives no way to pass the case values to --preview, so the fixture previews are tested by render.TitlePreview (F3), not through the binary.
- R4 `aibox-status list` renders the aibox_* collectors, modelstatus_* and the segments that procfs/statfs/clock give without an external program (datetime, uptime, loadavg, memory, swap, hostname, disk); PowerKit-only segments (git, forge, kubernetes, terraform, cloud, netspeed, ssh, cpu, gpu and the network segments weather, externalip, ping, github, cloudstatus) are omitted, because TW-114 forbids external programs and PowerKit's own plugin contract is unverified. Separators: edge glyph + U+2502 joiners; no colour (TW-018).
- R5 TW-114 "no external program" is read as applying to the collectors and `--plugin-json` of aibox_*; `list` and provider segments call tmux to read options and to keep the provider cache (server option @aibox_status_cache_<p>).
- R6 Collector values: aibox_log = error+warn count (health error/warning/ok); aibox_oom = oom_kill (error where >0); aibox_proc = "<procs>p/<threads>t", degraded where the 4096-entry bound cut the scan; aibox_ai = count of agent process families (comm in AgentBinaries, a child of the same binary does not count); aibox_mcp = processes whose cmdline names processkit and mcp; aibox_mig = files in ./context/migrations/pending of the status job's cwd; unreadable = "unavailable" with health info.
- R7 Done-TTL timer: `tmux run-shell -b -d <ttl+1> 'aibox-agent-signal refresh --window "@N"'`.
- R8 elapsed window option is the age of the newest pane signal ("5s", "3m", "2h").
- R9 `aibox-tmux session` runs `aibox refresh --scope tmux --config-path P --project CWD` with cwd = process cwd; the definition is the marker configPath, else ./.devcontainer/devcontainer.json or ./.devcontainer.json.
- R10 AIBOX_LAYOUT_MODE is `session` (create) or `switch`; a drop-in runs in a detached session that already has one shell window.
- R11 tmux is always run as `tmux -u -S <socket>` (-u: tmux replaces non-ASCII by `_` in C locales and escapes control characters in display-message output, so a printable separator U+241F is used).
- R12 Signals from outside the aibox socket (TMUX names another socket) are ignored with exit 0.

### Feature, docs, gate

- R1 pins test seam: the spec names no seam for pins; install.sh reads AIBOX_TERMINAL_PINS_FILE only when AIBOX_FEATURE_ROOT (AF_ROOT) is set, i.e. never in a real build.
- R2 the offline gate cannot verify third-party pins; it builds with a test pins file (component tests) and lists unverified entries in the evidence; --require-verified-pins is the release gate (TW-022 "acceptance gate refuses").
- R3 pins.json must be canonical two-space JSON because install.sh reads it with awk (no jq/python in the image); the check enforces it.
- R4 the catalog row for workspace/terminal is built from terminal-workspace@v1 delivery.feature (owned Feature extension, as harness-state@v2 rows); installsAfter (not requires) is carried as row member optionalAfter.
- R5 marker items: the seven pins (name, kind, value=version or commit, sha256 per arch/any, "" for tmux) plus the four executables (kind executable, value featureVersion, sha256 from SHA256SUMS) and the attention document (kind data). Empty sha256 is "" not null.
- R6 third-party URL templates (GitHub release/archive of sxyazi/yazi, tstack/lnav, fabioluciano/tmux-powerkit, christoomey/vim-tmux-navigator, tmux-plugins/*) are in install.sh and named in pins source fields; unverifiable offline, repository and asset names to be confirmed at the pin check.
- R7 the failure fallback of TW-021 ("run the user's shell with AIBOX_TMUX_AUTOSTART=0") cannot be done by the snippet (it execs); it is the job of aibox-tmux session (F4).
- R8 customized example selects workspace/runtime and workspace/terminal and sets tmux.session_name, status.mode, title.max-length; its native Feature check now compares the selection minus those two.
- R9 gate exits 3 with "BLOCKED: tmux 3.5a missing in gate image" after all other checks (TW-202); the gate image now has tmux 3.5a (Containerfile), so the block no longer applies.
- R10 the demo in the gate runs `aibox refresh` outside a container and expects exit 4 refused unsupported_definition (OI v2 g27 / TW-019); the running-workspace demo is the host journey.
- R11 the gate's acceptance call convention is `run.sh --aibox PATH --evidence DIR`, a guess; the integration owner adjusts when tests/acceptance/v1-11 exists.

## 2026-12-15 Spec defects (reconciled)

Two lists were kept, one per track: the implementation track's (`D-`, `TW-`, `D1..D9` entries of the earlier sections of this note) and the tests track's (`SD-1` to `SD-21` of `tests/acceptance/v1-11/READINGS.md`, `R-V2-*` of `tests/acceptance/v1-09/READINGS.md`). They are merged here: one entry per defect, with the reading both tracks follow. The frozen order of precedence (`requirements.md:7`) decides each conflict: schemas, then `interfaces.json`, then requirements, journeys and fixtures. The reading of every entry names the source that ranks higher; where two requirements conflict and no schema or `interfaces.json` entry decides, the reading is stated as a reading and the owner's decision is named. The sources are named as `impl` and `tests`. Entries marked **v2** are listed again under "For terminal-workspace@v2 and operator-interface@v3".

### Requirement text against fixture

- **SD-01 refresh-theme-scope-refused.json against TW-199** (tests TS-3). The fixture is a refusal result; TW-199 makes `--scope theme` a usage error (CLI exit 2, MCP -32602). Reading: the requirement.
- **SD-02 refresh-outside-container.json names another marker** (tests TS-4, V1-09 R-V2-TW5; impl). The fixture says `/usr/local/share/aibox/workspace-runtime.json`; TW-019 says `/usr/local/share/aibox/terminal/feature.json`. Reading: TW-019; the checks look at code, exit and envelope, and the message names `feature.json`. **v2** (fix the fixture).
- **SD-03 inspect-operation-succeeded.json** (tests TS-5, V1-09 R-V2-TW2; impl). It shows `lastConfirmedStep` `inspected`, which the record schema enum excludes, and a tmux effect that a refresh without a server cannot have; it is the answer to an MCP call. Reading: the inspection reports the stored value verbatim (TW-226); the suites compare the fixture except the step, the effects, `operationId` and `actors.initiator`. **v2**.
- **SD-04 refresh-succeeded.json** (tests TS-6, V1-09 R-V2-TW2 and R-V2-TW3; impl). It shows `sessionRestartRequired` true although TW-194 and TW-006 make it false without a running server, lists two `changedFiles`, and shows no warning where TW-006 requires `reload_skipped_no_server`. Reading: the requirement; `changedFiles` is compared as a sorted list of relative paths that holds the fixture paths (further generation files are allowed).
- **SD-05 changedFiles and effect resources** (impl). TW-190 says relative to `$XDG_CONFIG_HOME` with the prefix `file:`; the fixtures show `aibox/generated/...` for `changedFiles` and `file:generated/<id>` for effects. Reading: `interfaces.json` `files.base` ranks above the fixtures, so `changedFiles` and the effect resources are relative to `$XDG_CONFIG_HOME` with the prefix `file:` (`file:aibox/generated/<id>/...`, `file:tmux/tmux.conf`, effect `file:aibox/generated/current`). The product emits that form (verification round 1, B-3, under the coordinator's delegated approval); the tests read the fixtures in that form (`tw11/core.py` `rebase_paths`, V1-09 R-V2-FILESBASE). **v2** (terminal-workspace@v2 corrects the fixtures).
- **SD-06 refresh-reload-failed.json carries `evidence: []`** (found at integration). The same journey requires the failed record of TW-232, and `refresh-partial.json` names its record. Reading: a result names the record it saved; the suite reads the fixture without the evidence entry. **v2**.
- **SD-07 refresh-partial.json lists three effects** (found at integration), the record of TW-232 holds every step (render, select, reset, restore; unknown reload and restore). Reading: the fixture is a subsequence of what the record holds. **v2**.
- **SD-08 The result fixtures omit `reload_skipped_no_server`** (found at integration) although TW-006 requires it where no tmux server runs. Reading: TW-006; the suite sets the warning aside for fixtures that do not list it. **v2**.
- **SD-09 The registry golden orders `required` and `optional`** (found at integration). The golden lists `required` and `optional` of a tool input in a different order from the schema serialization. Reading: they are sets; compared sorted. **v2**.
- **SD-10 reload-cases.json resets `pane-died[90]` twice** (impl): once as option, once as hook. Reading: reproduced, harmless.
- **SD-11 fixtures/keymap `q` has session `aibox`, the option cases use `demo`** (impl). Reading: the keymap takes the session name of the plan.
- **SD-12 The keymap binds prefix `d` to `split-window -v`** and has no detach binding (found at integration, TW-070 golden). A key sequence cannot detach; the journeys detach with `tmux detach-client`. **v2** (decide whether `d` should detach; v0 detaches).

### Records, locks and results

- **SD-13 `succeeded` is `validated, authorized, executing, succeeded` in `record.outcomes`, but the transitions of operation-core forbid executing to succeeded** (impl, TW-232). Reading: the record goes through `inspected`; `lastConfirmedStep` reports the record value.
- **SD-14 Reconciliation of a record in `authorized`** (tests TS-15): J-TW-17 says it becomes `inspected` then `failed`; that path is legal in operation-core, TW-197 requires it and the product does it. Only `record.outcomes.reconciled` lacks the `authorized` row. Reading: the end state `failed` (R-RECON). Editorial **v2** item (add the row).
- **SD-15 The refresh lock** (tests TS-7; impl): interfaces.json says `.refresh.lock`, TW-226 says `.refresh-<sha>.lock`; the key canonical form and the lock kind are not stated. Reading: `.refresh-<sha256(root NUL config NUL local)>.lock`, held as flock; the suite holds both kinds.
- **SD-16 J-TW-17 refers to `record.sequence`** (impl), which does not exist (`record.steps`, `record.outcomes`). Reading: those two.
- **SD-17 J-TW-22 expects a symlink at generated/current pointing outside to be refused, TW-014 allows `current` as aibox's own link** (impl). Reading: refused unless it points to a `<12 hex>` entry of `generated/`.
- **SD-18 TW-195 takes errors "from exit status and standard error"** (impl); tmux 3.5a prints `source-file` errors to standard output. Reading: both streams are read.
- **SD-19 TW-201: `unbind-key -a -T aibox_layouts` errors where the table does not exist** (impl, twice in the lists). Reading: tolerated by the reload (`reloadStepTolerates`).
- **SD-20 TW-195 loads the candidate with `source-file` into the running server, and its `run-shell` lines run the plugin scripts below `/usr/local/share/aibox/<featureVersion>/terminal/tmux/plugins`** (found at integration). A server on a host without the Feature (the offline gate) rejects the file. Reading: the live-reload journeys put no-op scripts there and remove them. The validation server is guarded by `@aibox_validating` and runs no plugin.
- **SD-21 An empty `--layout ''`** (found at integration). The request schema enumerates `ai`, `dev`, `focus`, `cowork`; the CLI treated an empty value as not given. Reading: a present empty value is a usage error (exit 2); the product is fixed.

### Seams, marker and delivery

- **SD-22 The test seams of the build tag `twtest` are named but not defined** (tests TS-1, V1-09 R-V2-TW1; impl D9 helpers). Reading, as built: environment variables `AIBOX_TEST_TW_MARKER_ROOT` (a root that holds `terminal/feature.json`, the assets below `<root>/<featureVersion>/terminal/`), `_PROC_ROOT` (one root with `proc/` and `sys/fs/cgroup/`), `_NOW`, `_TMUX` (with a PATH fallback), `_FAIL_RELOAD`, `_FAIL_RESTORE`, `_KILL_AFTER` and `_TRACE`; the executable lookup (`seam.Executable`) and the asset path (`seam.AssetPath`) are the functions that apply them. They are read only in a `twtest` build; the settings layer of the release binary refuses every unknown `AIBOX_TEST_` name. **v2** (name them in interfaces.json).
- **SD-23 TW-004 forbids environment overrides while the seams are environment variables** (tests TS-11). Reading: the build tag decides; the release binary refuses the name (`unknown_environment_name`), which is stronger than ignoring it, and the suite accepts either.
- **SD-24 No seam for a crash between the temporary write and the rename of the starter** (tests TS-9). Reading: TW-016 atomicity checked by file state only. **v2**.
- **SD-25 The marker has no schema, and `items` content is not stated** (tests TS-8; impl D3 and D2 of Feature). Reading: the members are stated in `interfaces.json` (`featureVersion`, `configPath`, `assetRoot`, `items[]` with `name`, `kind`, `value`, `sha256`); the gap is the missing schema file; `aibox-attention.entries.json` is a built item that `pins.schema.json` has no place for, so the marker holds it. **v2**.
- **SD-26 TW-009 names `aibox refresh --config-path`; operator-interface@v2 has `--config`** (impl D1 of Feature, integration). Reading: `--config`.
- **SD-27 `pins.draft.json` source fields say "confirm the repository"; every pin is unverifiable offline** (impl D4 and D5 of Feature). Reading (owner): the offline gate builds with the test pins file and asserts that the release build refuses the real `pins.json` while an entry is unverified (TW-022). **v2** (verified pins).
- **SD-28 TW-021 names `/etc/profile.d/aibox-tmux.sh` but not the source file** (tests TS-14). Reading: `features/src/workspace/terminal/profile.d/aibox-tmux.sh`, acting in an interactive shell (`$-` has `i`).
- **SD-29 The docs examples run as written** (found at integration): the Hugo site needs Go modules and the Tailwind CLI, and `aibox-harness merge` without `--project` failed because the default `.` was not made absolute. Reading: the documented build is `scripts/build-docs.sh`; the product defect (relative root) is fixed in `internal/harnessstate`.

### Status, helpers and attention

- **SD-30 Third-party Features in the contract** (impl TW-110, TW-112, TW-115, TW-141; tests TS-2). The contract names `aibox_mcp` and `aibox_mig` and the processkit Feature, but gives no way to select it. Reading (owner, PK-150 prevails): the product has no processkit-specific segment or code; the metrics are `aibox_log`, `aibox_oom`, `aibox_proc`, `aibox_ai`; the settings `aibox-metrics.mcp` and `.mig` are accepted and render nothing. Unmet and waived: the MUSTs of TW-110 (layout cases `defaults-processkit`, `one-metric-off`) and TW-112 (`aibox_mcp`, `aibox_mig`) are not met; they are waived by the owner's delegated decision of V1-15 (`dev-notes/V1-15-content-features.md`, PK-150), and the evidence of V1-11 lists them as unmet, not as a reading. The status segments and collectors are those of `interfaces.json` `status.segments` and `status.collectors`. **v2** (a generic content-Feature segment).
- **SD-31 TW-093 against the golden status formats** (impl). `status-format[0]/[1]` of option-cases.json are unconditional, so the narrow-client thresholds cannot be applied by tmux; they exist as the options `@aibox_status_hide_right_below` and `@aibox_status_single_row_below`. Reading (verification round 1, B-2, delegated approval): TW-093 is implemented as tmux format conditionals on `#{client_width}` that read the two options, `#{?#{e|<:#{client_width},#{@aibox_status_hide_right_below}},,RIGHT}` for the right sections of both rows and the same on `@aibox_status_single_row_below` for the whole second row; a comma inside a branch is written `#,`. `aibox-status list` needs no width. The frozen goldens of `status-format[0]/[1]` show the text without the conditionals; the suites and the Go golden test compare them as the form for a wide client (`wide_form`), and J-TW-05 expands the conditionals in a real tmux at 120, 80 and 50 columns. **v2** (the goldens show the conditionals).
- **SD-32 PowerKit segments are not contract-specified** (impl D1). `aibox-status list` may run no external program, so it cannot render PowerKit-only segments. Reading: listed in the help text of the segments only. **v2**.
- **SD-33 TW-112 names a health table that does not exist** (impl D2). Reading: thresholds chosen and documented.
- **SD-34 Quota and admin options are "read by aibox-status, no tmux option"** (impl D3), but the helpers read no settings. Reading: not implemented; credentials are never read. **v2**.
- **SD-35 TW-114 "writes nothing" against the cache of TW-116** (tests TS-10; impl D4). Reading: the provider cache is a tmux server option; files below the cache directory only. **v2**.
- **SD-36 The targets of weather, externalip, ping, github and cloudstatus are not specified** (impl D5). They run inside PowerKit plugins, not `aibox-status`; not testable there. **v2**.
- **SD-37 Codex question watch** (tests TS-12; impl D6): no signal option carries a transcript path and the "response record" has no format. Reading: any complete line appended after the start; nothing starts `watch-codex-question`, the subcommand exists. **v2**.
- **SD-38 "families" against processes in `aibox_ai`** (tests TS-13). Reading: one entry per distinct harness.
- **SD-39 `title --preview` cannot be given placeholder values** (impl D7). Reading: sample values. **v2**.
- **SD-40 `AIBOX_LAYOUT_MODE` values and the drop-in calling convention are unspecified** (impl D8, R10). Reading: the server is started with the generation, the script creates the session on `AIBOX_TMUX_SOCKET` (`tmux -S "$AIBOX_TMUX_SOCKET" new-session ...`) and the product keeps `exit-empty` off until the script returns; a script that makes no session leaves none. **v2**.
- **SD-41 (withdrawn; not a defect)**: the golden status-left matches TW-094 (verification round 1).
- **SD-42 Real tmux wording**: with a UTF-8 locale tmux replaces non-ASCII characters by `_` unless the client is started with `-u`; the golden strings contain such characters. Reading: the helpers and the journeys start tmux with `-u`.

### operator-interface@v2 adapters and V1-09

- **SD-43 r15 / cut-boundary of the log fixtures** (impl D-F1-1): the stated order (redact, strip, redact, cut) never cuts with the frozen secret shape. Reading: a length test before redaction (R-F1-1).
- **SD-44 cli.commands lists no `--config` for operation status** (impl D-F1-2) although the flags allow it. Reading: accepted.
- **SD-45 (withdrawn; not a defect)**: `parity.record` lists members that may differ and an absent member equals an absent member; no `grantId` is required for local records (V1-09 R-V2-GRANT).
- **SD-46 The refusal of an unknown environment name ends with the closest known name** (found at integration, V1-09 R-V2-SEAMHINT), so two refusals differ in their hint. Reading: the probe compares without the hint.
- **SD-47 (a product defect, not a spec defect)**: `1.0.0-dev` in the committed knowledge store was wrong; `aibox --version` equals the Feature version (TW-020) and the store carries `1.0.0`. Note for release engineering: V1-09 evidence carries `1.0.0-dev`; dev builds now report `1.0.0`.
- **SD-48 `schema-list.json` and the fixture store version checks** (tests TS-16, V1-09 migration): see `tests/acceptance/v1-09/READINGS.md`.

### Host journeys

- **SD-49** (tests TS-17, HD-1) No way is named to pass the `twtest` seams on a host; the host-evidence schema has no field for a skipped or needs-human check. Reading: such a check is a failed result. **v2**.
- **SD-50** (tests TS-18, HD-2) J-TW-25 (e) names "narrow" and "low-colour" without values. Reading: 50 columns and `TERM=xterm`.
- **SD-51** (tests TS-19, HD-3) "a listing of every file the Feature added" has no baseline. Reading: the image of case (c) without the Feature.
- **SD-52** (tests TS-20, HD-4) J-TW-26 does not say where each harness's hook files land. Reading: `.claude/settings.json`, `.codex/hooks.json`, `.gemini/settings.json`, the targets that harness-state@v2 defines (`spec/harness-state/v2/interfaces.json:60,85,110`).
- **SD-53** (tests TS-21, HD-5) The host-evidence schema has one `host.tmuxVersion` per document, but J-TW-24 also runs outside the container. Reading: the container's value. **v2**.

- **SD-54 J-TW-25 (c) "none of the files" conflicts with the customized example's own tmux** (H-4, verification round 1). `examples/customized/.devcontainer/Dockerfile` installs `tmux=3.5a-3` and `/etc/tmux.conf` itself, so the image without the Feature holds `/usr/bin/tmux`. Reading: the check lists only the paths that the Feature alone owns (the four executables, yazi, lnav, `/etc/profile.d/aibox-tmux.sh`, the marker and the asset root); `tmuxFromApt` also requires that dpkg owns `/usr/bin/tmux`. **v2** (the journey names the paths).
- **SD-55 operator-interface v2 journey steps C-2..C-8 and C-11 have seams that are named but not defined** (V1-09 R-V2-NOT, `tests/acceptance/v1-09/READINGS.md`). Reading: the steps are not run as journeys; the cases that the suite can observe are. **v3** (define the seams).

### For terminal-workspace@v2 and operator-interface@v3

terminal-workspace@v2: SD-02 (fixture marker name), SD-03, SD-04 and SD-06 to SD-09 (result fixtures: step, effects, evidence, warning, sets), SD-12 (the `d` binding), SD-05 (fixtures read per `files.base`), SD-14 (editorial), SD-22 (name the seams), SD-24, SD-25 (marker schema), SD-27 (verified pins), SD-30 (a generic content-Feature segment instead of `aibox_mcp` and `aibox_mig`), SD-31 (goldens show the width conditionals), SD-54 (J-TW-25 (c) paths), SD-32, SD-34, SD-35, SD-36, SD-37, SD-39, SD-40 (layout drop-in convention), SD-49 and SD-53 (host evidence).

operator-interface@v3: SD-55 (define the seams of steps C-2..C-8 and C-11).

## 2026-12-15 Not done and unverified pins

### operator-interface@v2 adapters

- tests/acceptance/v1-09 migration: done (J-OI-37 compares the fixtures per `files.base`, R-V2-FILESBASE).
- scripts/spec/*.py and scripts/verify-v1-09.sh still name spec/operator-interface/v1 (not in my scope).
- Whole-repo go test not run by me (other forks' packages).

### refresh and local store

- Nothing of the refresh/store scope is open. Not covered by tests: ownership by another user (needs root), local file system check of TW-220, the twtest SIGKILL seam end to end (compiles, vet clean).
- The `refresh.started`/`refresh.completed` events are written by `aibox-tmux session` around the first render it runs (TW-250, round 2 F-2); `aibox-tmux reload` runs no refresh and writes none. `status.collector_failed` has no writer in TW-250 (see "Deviations and open items").
- Reporting of left-over generation entries in the human output (see readings).

### plan and render

- Runtime behaviour of the plugin bindings (plugin-owned.json) needs the installed plugins (offline-tmux/host journeys).
- palette.conf (V1-12) is not generated.
- tmux-specific keys text test for `aibox-tmux keys` belongs to F4.

### helpers

- Unit test for `aibox-tmux keys`/`title` through the binary (needs F3's render.KeysText and a generated tmux.conf).
- Quota / admin usage (D3); PowerKit-only segments in `list` (D1); watch-codex-question test.
- The J-TW-13..15 pty journeys (tests track) were not run; session/attach was exercised with the Attach seam only (no real client).

### Feature, docs, gate

- The full verify-v1-11.sh runs in the gate image (see the logbook).
- No real download of third-party archives, no pin verification.
- host journey script scripts/verify-v1-11-host.py: written, selftested against a fake engine (H-1..H-7 fixed in round 1); not yet run on a host.

### Unverified pins

**Closed on 2026-12-31, see "Verified pins" at the end.** H-8 (was open, a prerequisite of the host session): every item of `features/src/workspace/terminal/pins.json` is `unverified` with null values, so every image build with the Feature fails (TW-022, correctly) and J-TW-24 and J-TW-25 cannot run; `corrupt_pins("checksum")` finds nothing to corrupt. A named owner verifies the seven pins (SD-27) and commits them before the host session.

tmux (3.5a-3, apt-cache policy), yazi, lnav, powerkit, vim-tmux-navigator, tmux-sensible, tmux-yank: status unverified, version/commit/sha256 null, check steps as in the draft.

## 2026-12-15 Logbook

- 2026-12-12 five parallel tracks (OI v2 adapters, refresh and store, render, helpers, delivery) on `feat/v1-11-impl`; integration fixes: refresh called with `--config`, `@aibox_session_layout` set by `aibox-tmux session`, `os/user` removed from the refresh service (CFG-024).
- The gate image has no tmux: the tmux tests skip there and the gate prints `BLOCKED: tmux 3.5a missing in gate image` (TW-202). They were run against tmux 3.5a in a throwaway container.
- 2026-12-12 integration (helper of the integration owner, branch `feat/v1-11-terminal-workspace`): merged `feat/v1-11-impl` (0abfb171) and `test/v1-11-terminal-workspace` (3c7d4c87); the gate image now carries tmux 3.5a (`tools/docs-build/Containerfile`, asserted with `tmux -V`), so TW-202 no longer blocks and J-TW-13 to J-TW-15 run on a real tmux.
- Seams aligned: `AIBOX_TEST_TW_MARKER_ROOT`, `_PROC_ROOT`, `_NOW`, `_TMUX`, `_FAIL_RELOAD`, `_FAIL_RESTORE`, `_KILL_AFTER`, `_TRACE` (see SD-22); `aibox --version` prints the Feature version; the V1-09 seam binary is built with `aibox_testseams,twtest`.
- Failures of the first full run and their class (P product, T test contradicts the text, S spec, I integration): processkit segments in the product (S, SD-30, removed); socket directory missing at the first render (P); tmux `-u` and `;` sequences and `#{E:}` in the fakes (T); detach by key (T, SD-12); `pane_current_path` without a pid namespace (I, `pane_start_path`); plugin scripts missing for the live reload (I, SD-20); pane options read through window inheritance (P, `show-options -p`); a layout drop-in that pre-created a window (P, SD-40); empty `--layout` (P, SD-21); default project root `.` (P, SD-29); fake tmux server shared with the validation server (T); the V1-09 seam binary without `twtest` (I); the committed knowledge store at product version `1.0.0-dev` (P, SD-47); local records and `grantId` (T, SD-45); the closest-name hint of the seam probe (T, SD-46).
- Gate V1-11 offline: 23 of 23 journeys (20 offline, 3 offline-tmux); V1-09 suite as uid 65534: 28 of 28 (J-OI-37 included).
- 2026-12-13 verification round 1 (`v111-verify-r1.md`): B-1 `aibox-tmux session` falls back to the user's shell with `AIBOX_TMUX_AUTOSTART=0` and one notice (J-TW-13 runs it against a tmux that cannot start); B-2 TW-093 as `#{client_width}` conditionals (SD-31); B-3 `file:` paths per `files.base` (SD-05); H-1..H-7 in the host harness with planted regressions in `--selftest` (H-6 computes leftovers as after minus before, removes by every tag; a leftover fails the run); W-1..W-6 and all 12 `or True` checks made real or deleted with a READINGS entry (R-QUOTA-PLUGIN); SD list corrected (SD-41, SD-45 withdrawn, SD-47 a product defect; SD-54, SD-55 added).

## 2026-12-15 Deviations and open items (verification round 2)

- F-1 fixed: `aibox-tmux session` with an unknown layout, an unsafe drop-in or an invalid session name exits 2 (`session.LayoutError`), lists the four layouts and starts no shell; only a failure to start tmux falls back to the shell (TW-021).
- F-2 fixed: `session.killed` carries `session`; `refresh.started {scope}` and `refresh.completed {outcome, changed}` are logged around the refresh that the helper runs itself.
- Deviation for the spec owner (terminal-workspace v3 or the V1-12 notes): `status.collector_failed` is in `logs.sessionEvents`, but TW-250 names only `aibox-tmux` and `aibox-agent-signal` as writers, and the collectors run in `aibox-status`. No writer exists; the product emits none.
- Open, before the host session: W-9 (human evidence not tied to the run, no pause, terminals not validated), W-10 (checks asserted, not observed: `refreshDoesNotMerge`, `codexStaysWorkingWithoutStop`, the `titleFollowsState` tautology, `recorderNoForcingCall`), W-11 (`pkill -f`, the `res["data"]` TypeError, the a/c image comparison, `volume rm` against harness-state@v2 `hostIsolation`). Owner: tests.
- Open, before the host session and before any release: H-8 (the seven pins are unverified; `verify-v1-11.sh --require-verified-pins`).
- N-7: `status-format[0]` has a different shape from the v2 golden (the right block is one conditional); V1-12 reshapes it to the v2 golden.

<<<<<<< HEAD
## 2026-12-31 Verified pins (H-8 closed)

All seven entries of `features/src/workspace/terminal/pins.json` are `verified`; `check-terminal-feature.py --require-verified` passes.

| Item | Pin | Evidence |
|---|---|---|
| tmux | 3.5a-3 | candidate of `apt-cache policy` for amd64 and arm64 on the starter base with the starter snapshot 20261230T000000Z (and the earlier 20261028T000000Z) |
| yazi | 26.9.1 (equals `yaziPin` of `workspace/preview`; a component test compares them) | both archives hashed, equal to the digest GitHub lists for the release asset |
| lnav | 0.14.1 | as Yazi |
| powerkit | v7.7.3, `87446e4b` | v7.8.0 and v7.9.0 were less than 14 days old |
| vim-tmux-navigator | `fb217852` (branch head) | the only tag is v1.0 of 2015, before `@vim_navigator_mapping_down` |
| tmux-sensible, tmux-yank | `25cb91f4`, `acfd36e4` (branch heads) | the commits of the v0 image; the tags are of 2015 and 2018 |

- The producers of Yazi and lnav publish no checksum file; the second source is the asset digest that GitHub computes. The two digests were read from the public release pages, the archives were downloaded separately.
- Each commit archive was fetched twice with equal SHA-256 and equals the tree of a git clone.
- `workspace/terminal` with the packaged pins installs on linux/amd64 (Docker, starter base and snapshot). tmux 3.5a, Yazi and lnav start, and the four plugin entry points exit 0. The bindings of vim-tmux-navigator and tmux-sensible (`C-p`, `C-n`, and `R` and the prefix letter where unbound) equal `plugin-owned.json`. tmux-yank bound only its error message for `y`, `Y` and `M-y`, because the bare image has no clipboard command; its normal bindings were not observed.
- Not run: the arm64 binaries, the host journeys J-TW-24 to J-TW-26.
- The build container took the snapshot over HTTPS with the CA of the build machine, because its network allows no plain HTTP; the starters use HTTP.
=======
## 2026-12-31 Known limitation: start of the tmux workspace near the 5 second limit (V1-22 host runs)

- Measured on linux/amd64 (cloud VM, 4 CPUs, Docker 29.10.2) with the generated `tmux.conf` of `examples/customized`, `start-server` to `new-session`: 3.6, 3.6 and 3.7 s at a load of 1.6; 3.4, 3.6 and 5.0 s at a load of 3.4 to 5. The time goes to the four plugins, which run while tmux loads the configuration.
- `aibox-tmux` stops every tmux call after 5 s (`ChildLimit` in `internal/terminal/session/tmux.go`, TW-271). Seen once in about ten starts under load: `tmux start-server: timed out`, the documented fallback to the shell (TW-021), and a tmux server without a session that still hung 24 s later. No data is lost; the next start may find the hanging server.
- A server that is killed while its plugins still load needs about 3 s to end. A start in that time fails with `server exited unexpectedly` and falls back to the shell.
- Proposed for stable, a change of TW-271 first: a longer limit for the first start only, removal of a server that `aibox-tmux` started and that has no session after a timeout, and one retry after `server exited unexpectedly`.
>>>>>>> origin/claude/project-thread-xd4wte
