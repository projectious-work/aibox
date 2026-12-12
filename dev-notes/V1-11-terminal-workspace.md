# V1-11 restore the terminal workspace

V1-11 implements the frozen specifications `terminal-workspace@v1` and
`operator-interface@v2` (`spec/terminal-workspace/v1/`, `spec/operator-interface/v2/`).
Implementation commits never change `spec/`. Status: implementation track on
`feat/v1-11-impl`. The acceptance tests (`tests/acceptance/v1-11`), the migration of
`tests/acceptance/v1-09` to operator-interface@v2, the host run and the roadmap status are
separate tracks.

## Plan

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

## Trace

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

## Implementation readings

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
- R9 gate exits 3 with "BLOCKED: tmux 3.5a missing in gate image" after all other checks (TW-202); the image has no tmux at all today.
- R10 the demo in the gate runs `aibox refresh` outside a container and expects exit 4 refused unsupported_definition (OI v2 g27 / TW-019); the running-workspace demo is the host journey.
- R11 the gate's acceptance call convention is `run.sh --aibox PATH --evidence DIR`, a guess; the integration owner adjusts when tests/acceptance/v1-11 exists.

## Spec defects found

None was worked around silently; each is a candidate for terminal-workspace@v2 or operator-interface@v3.

### operator-interface@v2 adapters

- D-F1-1: fixture r15 / cut-boundary require truncated true line_length, but with the frozen greedy secret shape the redacted text is exactly 4096 characters, so the stated order (redact, strip, redact, cut) never cuts; see R-F1-1 (implemented as pre-redaction length test).
- D-F1-2: cli.commands lists no --config for operation status but lifeAll flags already allow it; unchanged (not rejected).

### refresh and local store

- TW-232 / record.outcomes: `succeeded` is `validated, authorized, executing, succeeded` but the operation-core transitions forbid executing -> succeeded (executing -> inspected only); implemented through inspected.
- inspect-operation-succeeded.json shows lastConfirmedStep `inspected` for state succeeded, but the record schema enum for lastConfirmedStep excludes `inspected` and record-refresh-succeeded.json says `reloaded`; the inspection reports the record's value verbatim (TW-226).
- changedFiles/effect resource base: TW-190 and files.base say relative to $XDG_CONFIG_HOME with prefix `file:`; fixtures show unprefixed changedFiles (`aibox/generated/...`) and effects `file:generated/<id>` without `aibox/`. Fixtures followed.
- refresh-succeeded.json lists only tmux.conf and current although TW-193 says every created file.
- refresh-outside-container.json names the marker `/usr/local/share/aibox/workspace-runtime.json`; TW-019 names `/usr/local/share/aibox/terminal/feature.json`.
- J-TW-17 refers to `record.sequence` which does not exist (`record.steps`, `record.outcomes`).
- interfaces.json record.tombstone.locks `.refresh.lock` vs TW-226 `.refresh-<sha>.lock`.
- J-TW-22 expects a symlink at generated/current pointing outside to be refused, TW-014 allows `current` as aibox's own link: implemented as refusal unless it points to a `<12 hex>` entry of generated/.
- TW-195 says errors come from "exit status and standard error"; real tmux 3.5a prints source-file errors to standard output.
- TW-201: the reset `unbind-key -a -T aibox_layouts` errors when the table does not exist (first generation or one without layout chooser).

### plan and render

- TW-093 vs golden: `status-format[0]/[1]` of option-cases.json are unconditional (`#(aibox-status list right ...)`), so the narrow-client thresholds cannot be applied by tmux formats; the thresholds exist only as the options `@aibox_status_hide_right_below/@aibox_status_single_row_below`, and a narrow client can only be honoured if `aibox-status list` reads `#{client_width}`-like input, which its synopsis (`list left|right SEGMENTS`) does not carry and TW-114 forbids it to run external programs. Not worked around in the golden; F4/J-TW-05 must decide how the width reaches `aibox-status`.
- TW-201 command list: `unbind-key -a -T aibox_layouts` is an error on a server without that table (see Readings); the spec lists it unconditionally.
- fixtures/render/reload-cases.json resets `pane-died[90]` twice (`set-option -gu pane-died[90]` from the option list and `set-hook -gu pane-died[90]`); harmless, reproduced as the golden has it.
- fixtures/keymap: the `q` binding fixture has session `aibox` while the option cases use session `demo`; the keymap is therefore parameterized by the plan session name.

### helpers

- D1 TW-095/TW-114: `aibox-status list` must print PowerKit segments with PowerKit styles but may execute no external program; PowerKit's segment contract is unspecified/unverified, so list cannot render PowerKit-only segments (R4).
- D2 TW-112: "with the health that the table gives": no health table exists in interfaces.json (status.healths lists names only); thresholds were chosen (R6).
- D3 TW-117 / fields.map: show-quota, quota-api-key-env, admin options are "read by aibox-status, no tmux option", but the helpers read no settings and no other channel exists; quota and admin usage are therefore not implemented (a quota endpoint is also unspecified). Credentials are never read.
- D4 TW-116 vs TW-114: the provider cache needs a store but aibox-status may "write nothing but its output"; the tmux server option is used (the server state is in files.writes).
- D5 TW-119/J-TW-09: "with each switched on exactly its documented connection": the targets of weather, externalip, ping, github, cloudstatus are not specified and they run inside PowerKit plugins, not aibox-status; not testable by aibox-status.
- D6 TW-140: no signal option carries a transcript path (the synopsis has none; hook input may use only model/effort/prompt_response), so nothing starts watch-codex-question; the subcommand exists and is callable. "response record appended" is read as any complete line appended after the start.
- D7 TW-161 `title --preview`: no way to supply the placeholder values (R3).
- D8 AIBOX_LAYOUT_MODE values and the drop-in calling convention (R10) are unspecified.
- D9 Seam names are unspecified (R1).

### Feature, docs, gate

- D1 TW-009 says `aibox refresh --scope tmux --config-path <path>`, but operator-interface@v2 cli.commands refresh has the selector `--config` (flagTable --config -> configPath) and no `--config-path`. Docs use `--config`; aibox-tmux session (F4) must call `--config`.
- D2 delivery.items lists `aibox-attention.entries.json` as an item "built", with observe "sha256 equals fixtures/managed/..." but pins.schema.json has no entry for built items; the marker holds them (R5), pins.json does not.
- D3 the spec gives no marker schema; item value/sha256 types are unspecified (R5).
- D4 fixtures/delivery/pins.draft.json source fields say "confirm the repository": install.sh needs concrete URLs, so the repo choice is an unverified reading (R6).
- D5 TW-022 requires "the acceptance gate refuses a pins file with an unverified entry" but also every pin is unverifiable offline; the offline gate cannot both pass and refuse (R2).

### Integration

- TW-009 names `aibox refresh --config-path`, but operator-interface@v2 has `--config`; `aibox-tmux session` calls `--config` (F5 D1).

## Not done and unverified pins

### operator-interface@v2 adapters

- tests/acceptance/v1-09 migration (tests track).
- scripts/spec/*.py and scripts/verify-v1-09.sh still name spec/operator-interface/v1 (not in my scope).
- Whole-repo go test not run by me (other forks' packages).

### refresh and local store

- Nothing of the refresh/store scope is open. Not covered by tests: ownership by another user (needs root), local file system check of TW-220, the twtest SIGKILL seam end to end (compiles, vet clean).
- The `refresh.started`/`refresh.completed` session-log events (TW-250) are not emitted by this package (component aibox-tmux, F4).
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

- Not run: the full verify-v1-11.sh (worktree not clean, others in flight); only its parts (features tests, docs build + check, render/validate examples, feature static check) were run.
- No real download of third-party archives, no pin verification.
- host journey script scripts/verify-v1-11-host.py belongs to the tests track.

### Unverified pins

tmux (3.5a-3, apt-cache policy), yazi, lnav, powerkit, vim-tmux-navigator, tmux-sensible, tmux-yank: status unverified, version/commit/sha256 null, check steps as in the draft.

## Logbook

- 2026-12-12 five parallel tracks (OI v2 adapters, refresh and store, render, helpers, delivery) on `feat/v1-11-impl`; integration fixes: refresh called with `--config`, `@aibox_session_layout` set by `aibox-tmux session`, `os/user` removed from the refresh service (CFG-024).
- The gate image has no tmux: the tmux tests skip there and the gate prints `BLOCKED: tmux 3.5a missing in gate image` (TW-202). They were run against tmux 3.5a in a throwaway container.
