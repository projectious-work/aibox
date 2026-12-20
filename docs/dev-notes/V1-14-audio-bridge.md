# V1-14 restore optional audio

V1-14 implements the frozen specification `audio-bridge@v1`
([`spec/audio-bridge/v1/`](../specs/audio-bridge/v1/), tag `spec/audio-bridge/v1`, frozen by #551).
Implementation commits carry `Spec: audio-bridge@v1` and never change `spec/`. Wire constants
(`aibox.audio-diagnostics/v1`, `aibox.audio-host-plan/v1`) are those of the schemas.

Status: integrated on `feat/v1-14-audio-bridge` (the implementation, the acceptance tests of
`tests/acceptance/v1-14` and `scripts/verify-v1-14-host.py`, merged, with the offline gate green and
verification round 1 applied). The host run (J-AU-30 to J-AU-35 and J-AU-37) is still to do, on a disposable
linux/amd64 machine. The roadmap status of V1-14 is not changed by this note.

## 2026-12-12 Plan

| Step | Delivery | Where |
|---|---|---|
| 1 | Declaration reading: `devcontainer.audio` rules, server forms, findings, goldens d01 to d14 | `internal/audiobridge`, `internal/inspection/workspace.go` |
| 2 | Container and host checks, verdict, causes, the child runner with the private `HOME` | `internal/audiodiag/{container,host,document,system,real}.go` |
| 3 | Host plans: embedded fixture copies, selection, port rule, human form | `internal/audiodiag/plan.go`, `internal/audiodiag/plans/` |
| 4 | `aibox-audio` and `aibox-audio-test` (build tag `audiotest`) | `cmd/aibox-audio` |
| 5 | Feature `audio/diagnostics`, generator and publish wiring, Feature tests | `features/src/audio/diagnostics`, `scripts/v1-05-features.{sh,mjs}`, `features/test/audio.test.mjs` |
| 6 | Example `examples/audio`, the six documentation pages | `examples/audio`, `docs-site/content/docs/audio`, `docs-site/content/docs/_index.md` |
| 7 | Offline gate, recipe/example and documentation checks | `scripts/verify-v1-14.sh`, `scripts/spec/check-audio-example.py`, `scripts/spec/check-audio-docs.py` |

Not delivered by this track, by design: the host copy as a release asset (V1-23, Q14), `tests/acceptance/v1-14`,
`scripts/verify-v1-14-host.py`, the host run, cross-platform qualification (V1-22), the migration that reads
`converter` (V1-20), the guide topic and `doctor` check (V1-16). The roadmap demo path was already changed
to `examples/audio` by the freeze.

## 2026-12-12 Trace

| Requirement | Code | Test |
|---|---|---|
| AU-001 (off by default) | `audiobridge.Inspect` returns nil without a signal | `TestAbsentWithoutSignals`, `check-audio-example.py` (no signal outside `examples/audio`) |
| AU-002 (native only) | no settings key, flag or tool added; `internal/audiobridge` only reads the definition | `TestNoAudioCommand`, `TestPackageStartsNothing` |
| AU-003 (clean disable) | no Feature, hook or package outside the two Features | `audio.test.mjs` (voice installs only its packages, diagnostics only the binary), host journey J-AU-37 |
| AU-004, AU-005, AU-006 (`audio/voice`) | unchanged `features/src/audio/voice` | `audio.test.mjs` `audio/voice` (options, `mustNotDeclare`, one install call, all or none) |
| AU-010 to AU-016 (recipes) | fixtures are the publication; docs snippets and example are derived | `check-audio-example.py` (members, forbidden list), `check-audio-fixtures.py` (spec) |
| AU-017 (example) | `examples/audio` | `check-audio-example.py`, gate demo |
| AU-018 (snippets) | `docs-site/content/docs/audio/{enable-audio,host-prerequisites}.md` | `check-audio-docs.py` |
| AU-030 to AU-034 (entry, schema, route, findings) | `internal/audiobridge/inspect.go`, `internal/inspection/workspace.go` | `TestDeclarationGoldens` (d01 to d14), `TestParseServerForms`, `TestEntryHoldsNoSecretsOrMountSources`, `TestWorkspaceReportsAudioEntryAfterFeatures`, `TestWorkspaceOmitsAudioEntryWithoutSignal` |
| AU-035 (read-only inspection) | package imports no `os`, `os/exec`, `net`, `syscall` | `TestPackageStartsNothing` |
| AU-036 (CLI equals MCP) | one use case feeds both adapters | existing parity tests of `cmd/aibox`; the entry is part of `data.configuration` |
| AU-050 (commands, `--version`) | `cmd/aibox-audio/main.go` | `TestVersionAndUsageErrors` |
| AU-051 (delivery) | Feature `audio/diagnostics`; `audio/voice` carries no binary | `audio.test.mjs`, gate `stage` check |
| AU-052 (check, schema) | `audiodiag.Container`, `Human` | `TestScenarioGoldens` c01 to c26, schema validation in `check-audio-fixtures.py` |
| AU-053 to AU-055 (client, server, sink, source, alsa) | `container.go`, `system.go` (`classifyCause`) | scenarios c03 to c10, c15 to c21, c25, c26 |
| AU-056, AU-057 (verdict, reasons) | `document.go` `finish`, `ExitCode` | `TestScenarioGoldens`, `TestExitCodes` |
| AU-058 (channels) | `main.go` writes only the document to stdout; notice to stderr | `TestCheckWithoutServerIsNotReady`, `TestScenarioGoldens` (no child output) |
| AU-059 (Feature) | `ownedFeature` read by the generator; `install.sh` verifies `SHA256SUMS` | `audio.test.mjs` `audio/diagnostics`, gate (reproducible builds, `stage`) |
| AU-060 (play) | `container.go` output-play | c11, c12, c22 |
| AU-061, AU-062 (input test) | `container.go` input-level, `real.go` `Capture` | c13, c14, c23, c24; `TestCaptureReducesToPeakAndIgnoresTrailingBytes`, `TestCaptureFailureAndHang`, `TestInputNoticeIsTheContractLine` |
| AU-063 (no listener, no shell, environment) | `real.go` `command`, `childEnv`; no `net` in the dependency list | `TestChildEnvironmentIsFixed`, `TestHostChildGetsNoPulseServerUnlessExplicit`, `TestVectorsEqualSpecification`, gate dependency check |
| AU-064 (seams only in the test build) | `seams_prod.go`, `seams_tagged.go` | `TestShippedBinaryHasNoSeams`, `TestSeamsReadTheRoot`, gate behaviour check |
| AU-070 (container refusal) | `host.go` `InContainer` branch | h02, `TestSeamsReadTheRoot`, gate |
| AU-071, AU-079 (read-only probes) | `host.go` vectors, explicit server address | `TestVectorsEqualSpecification` (forbidden verbs), scenarios h01 to h28 (`expectedCalls`) |
| AU-072 to AU-078 (host checks) | `host.go` | h01 to h28 |
| AU-080 to AU-083 (plans) | `plan.go`, embedded `plans/` | `TestPlansEqualSpecFixtures` (byte equal, 4800 golden), `TestPlanUsageErrors`, `TestPlanInvariants`, gate (binary, empty network namespace) |
| AU-084 (no audio command) | nothing added to `cmd/aibox` or `internal/mcpserver` | `TestNoAudioCommand`, frozen registry goldens |
| AU-090 to AU-092 (authority, cookie, storage) | no write path outside the private directory; no cookie handling | `TestCaptureReducesToPeakAndIgnoresTrailingBytes`, plan invariants, host journeys |
| AU-093 (privacy statements) | `docs-site/content/docs/audio/privacy.md` | `check-audio-docs.py` |
| AU-094 (degradation) | no lifecycle command in recipes or example | `check-audio-example.py` |
| AU-100 to AU-102 (documentation) | six pages | `check-audio-docs.py`, Hugo build in the gate |
| AU-110, AU-111 (v0 disposition, converter) | data only, in `interfaces.json` | `check-audio-fixtures.py` (spec) |
| AU-120 to AU-125 (host evidence and journeys) | host copy built by the host run from the commit | `scripts/verify-v1-14-host.py` (tests track) |
| AU-140 (coherence) | none | `check-audio-fixtures.py`, `check-specs` (no error under `spec/audio-bridge/`) |

## 2026-12-12 Implementation readings

1. `--test-root` is prefixed to every absolute path that is read, to the path that `~` expands to (its
   value is `HOME`), to the glob for the ALSA plugin and to the container markers. Server addresses
   passed to children (`unix:${XDG_RUNTIME_DIR}/pulse/native`) are not prefixed.
2. `aibox-audio-test` honours `AIBOX_AUDIO_TEST_ROOT` and `AIBOX_AUDIO_ROOT` (aliases of `--test-root`) and
   `AIBOX_AUDIO_TEST_PLATFORM`. `AIBOX_AUDIO_TEST_TTY` has no meaning since Q12 (no terminal gate) and is ignored
   by both builds. The shipped binary reads no `AIBOX_AUDIO_*` variable at all.
3. The raw stream of `parec` is read for at most N times 32000 bytes (16 kHz, mono, s16le). The scenarios
   append canary bytes to the samples; reading stops at the byte budget, so the canary cannot raise a peak.
   A capture that ends by our stop with no sample is a `timeout`, not a silent microphone. A capture that
   ends on its own with a non-zero exit is a failure whose cause comes from its standard error.
4. The XDG-unset skip of `server-running` applies to the socket route as well as to the TCP route on Linux,
   as the rule text says; the reference model applies it to TCP only and no golden covers the socket case.
5. A host check on macOS with the socket route runs the Linux-style socket logic; the socket cells are
   Linux only, no scenario covers it.
6. `persistence` matches the token `port=<N>` exactly, not as a substring (the reference matches a
   substring, so `port=47140` would count for 4714); every golden is the same.
7. Plans are embedded byte copies of `fixtures/host-plan` (a test keeps them equal). The port rule replaces
   the decimal `4714` in titles, argument vectors and file lines, sets `port`, and inserts the note step
   `update-definition` before the `verify` step, which is where the 4800 golden has it.
8. The Feature manifest of `audio/diagnostics` is `ownedFeature.metadata` verbatim (the generator writes the
   block instead of rendering one), including `documentationURL` as the repository-relative path of the
   block and an option without a description. The generated drift check keeps it.
9. `examples/audio` keeps no persistent-home mount, so that its `mounts` equal the recipe's exactly; it
   needs no home volume for a demonstration of inspection.
10. `check-audio-docs.py` reads a table row by its first cell: one row per class and cause, plus the three rows
    of AU-102 (first cells `` `XDG_RUNTIME_DIR` unset``, `server restarted`, `missing diagnostics helper`).
11. The gate runs `tests/acceptance/v1-14/run.sh --aibox P --aibox-audio P --aibox-audio-test P --evidence DIR`
    when that file exists and no `--acceptance-summary` is given (the option names of the suite; aligned at integration).

## 2026-12-12 Spec defects found

| ID | Defect | What this version does |
|---|---|---|
| SD-1 | `interfaces.json` `example.demo.expect` and J-AU-04 say the example (and d03) report only `bridge_exposes_input`. The rule `host_alias_needs_add_host` fires for `host.docker.internal` without `--add-host`, the d03 golden lists both findings, and AU-013 forbids `runArgs` in `tcp-host-docker`. | Follows the rule and the golden: the demo reports `bridge_exposes_input` and `host_alias_needs_add_host` (both notices, no warning). The gate asserts that. Fix in `audio-bridge@v2`. |
| SD-2 | `executable.seams` defines only `--test-root`, but the macOS scenarios (h13, h14, h24 to h27) need a darwin platform on a Linux gate. | Adds `--test-platform linux\|darwin` and `AIBOX_AUDIO_TEST_PLATFORM` to the test build only; the shipped binary has neither. |
| SD-3 | `diagnostics.host.checks.server-running` says "or the value of --server", but `executable.commands` has no `--server` for `host check`. | No such flag. |
| SD-4 | `ownedFeature.metadata.documentationURL` is a repository path, not a URL, and the metadata block has no option description while generated Feature manifests carry both. | The block is written as stated (reading 8). |
| SD-5 | `hostPlan.portRule` marks the 4800 plan `verified: true`, although the host journeys exercise only the default port. | Not a defect (verification round 1): `targets.verifiedDefinition` is keyed on cell, server and route, not on the port. The plan equals the golden. |
| SD-6 | `hostPlan.portRule` has a missing full stop ("usage error Where N differs"); `executable.parec` does not say how many bytes are read, although the scenarios append canary bytes after the samples. | Reading 3. |

Reconciled with the five SPEC DEFECT entries of `tests/acceptance/v1-14/READINGS.md` (one entry each, same reading on both
tracks): R-S2 is SD-2 (same flag `--test-platform linux|darwin`, same test-build-only rule); R-D11 is SD-3 (`host check` has no
`--server`; the suite never passes it); R-F1 is SD-8 below; R-H10 is SD-9 below; R-E1 is SD-10 below. SD-1, SD-4, SD-5 and SD-6 are
read by the implementation track and need no behaviour from the suite beyond the goldens.

| ID | Defect | Reading taken |
|---|---|---|
| SD-7 | `executable.parec` says the child is stopped after N seconds but not how a stream faster than real time is treated, while the scenarios' fake parec writes at twice real time and then canary bytes. | Only the first N seconds of samples count (N times 32000 bytes); the rest is drained unread; SIGTERM goes out after N seconds, not when the byte budget is reached. |
| SD-8 | J-AU-03 names the invalid recipes `r01` to `r07`; `fixtures/INDEX.json` lists eight (`r08-rw-socket-dir`). | All eight are rejected by the schema. |
| SD-9 | `host-evidence.schema.json` has no place for a per-journey failure reason or for cleanup counts. | The host harness writes valid evidence; labels of failed checks go to standard error. |
| SD-10 | J-AU-04, 09, 10, 11 need a recorder of file, process and network access, but the gate image has no `strace`. | Environment: `strace` added to `tools/docs-build/Containerfile`; `unshare -rn` works in the image as root. |
| SD-11 | `diagnostics.host` scenarios omit `files.xdgSocket` in h01, h04 and others, and set it `false` only in h17 and h19; the meaning of an absent key is unstated. | Absent means the socket exists on host scenarios (h01 and h04 call `pactl info`); only `false` removes it (READINGS R-X2). The reference model reads an absent key as missing on the socket route; no scenario relies on that (h16 sets `true`). |
| SD-12 | `executable.parec` says the input test runs after the default-source test passed; the `input-level` rule skips only when the default source is a `.monitor`. | A failing `get-default-source` (non-zero exit or timeout) still lets the capture run, as the rule and the reference model say. |
| SD-13 | `diagnostics.causes` names `name_not_resolved`; real libpulse likely reports an unresolvable name as "Connection refused" (the resolver text is logged at debug level only). | Owner reading: J-AU-33 step (2) accepts `name_not_resolved` or `connection_refused` when the document names the host; the observed cause goes to `host-notes.json`. The host run shows which one libpulse gives (READINGS R-X9). |
| SD-14 | The contract does not say which `default.pa` the private host-run server and the `persistence` check share. | The harness starts the server from `HOME/.config/pulse/default.pa` of the private home that `host check` uses (R-X10). |

### For v2

- SD-1: the demo and J-AU-04 d03 should list `bridge_exposes_input` and `host_alias_needs_add_host`.
- SD-2: name `--test-platform linux|darwin` (and `AIBOX_AUDIO_TEST_PLATFORM`) in `executable.seams`.
- SD-3: drop "or the value of --server" from `server-running`, or add `--server` to `host check`.
- SD-4: `ownedFeature.metadata.documentationURL` must be a URL; add option descriptions.
- SD-5 is not a defect (verified is keyed on cell, server and route); at most a v2 suggestion to say so in `portRule`.
- SD-6, SD-7: state the byte budget and the stop rule of `parec` for streams faster than real time.
- SD-8: `r01` to `r08` in J-AU-03.
- SD-9: per-journey failure reason and cleanup counts in `host-evidence.schema.json`.
- SD-11: state the default of `files.xdgSocket` in the scenario schema, and make the reference model agree on the socket route.
- SD-12: `executable.parec` says the test runs "after the default-source test passed", while the `input-level` rule skips only for a `.monitor` default source. Say what a failing `pactl get-default-source` means (the product captures anyway; the reference model agrees).
- SD-13: `diagnostics.causes` expects `name_not_resolved` for an unresolvable host name, but real libpulse may report "Connection refused". Settle the needles after the host smoke run, or resolve the name in `aibox-audio` itself only if a lookup by the helper is accepted (AU-063 forbids it now); otherwise drop the cause.
- SD-14: `hostRun` and J-AU-35 should state which `default.pa` the private server and the `persistence` check share (`HOME/.config/pulse/default.pa`), so that `ready` is reachable by construction.

## 2026-12-12 Logbook

- Go 1.27 runs only in `localhost/aibox-docs-build:go1.27.0`; `go test ./...`, `go test -tags audiotest ./cmd/aibox-audio`
  and the gate ran through `gorun.sh` and `phase-gate.sh`.
- RE2 limits a repeat count to 1000; the 4000 character bound of `unix:` paths is a length check after the match.
- The first real-child tests failed because `exec.Command` resolves the program on the PATH of the caller; the
  runner now resolves it on the PATH that the children get. `printf` of dash has no `\x`, so the capture
  fixture script uses octal escapes.
- Go compares short strings inline, so the gate checks the seams by behaviour, not by `grep` in the binary.
- Gate V1-14: green, with the V1-10 gate (V1-06, V1-07) chained; V1-09 and V1-10 spot-run at the end.
- Integration, run 1 (gate on the merged tree, strace added to the image, which was rebuilt under its tag; `unshare -rn` and
  `strace -f` work in it as root): the suite ran 15 journeys, 9 failed. Classes: I decoy variable `AIBOX_V114_DECOY` rejected by
  `aibox` as an unknown `AIBOX_*` name (fixed, J-AU-02, 04, 11 and others); T example may hold the native starter files and an
  absent `runArgs` equals the recipe's empty one (J-AU-03); P `Capture` stopped parec when the byte budget was reached after 1 s
  instead of after N seconds (J-AU-07, fixed in `internal/audiodiag/real.go`); T the rig did not create the Unix socket for host
  scenarios without `xdgSocket` (J-AU-08); T strace judged the interpreter of the fake probes (J-AU-09); T installer text check
  and docs anchors with `{#id}` and the qualified column and the target-row match (J-AU-12, 13). Entries R-X1 to R-X7 in READINGS.md.
- Integration, run 2: suite alone with the fixes: 15 of 15 journeys pass. `python3 -m unittest` on `tests/acceptance/v1-14/unit`:
  24 tests OK. `verify-v1-14-host.py --selftest`: ok.
- Integration, run 3: I the gate read `summary.json` by keys the suite does not write (`aiboxSha256`, `not_run`); it now reads
  `inputs.aibox`, `partial`, `frozenInputs` and `counts` (all 15 passed). Gate V1-14 green with the acceptance suite recorded
  (15 of 15) and the chained V1-10 gate (V1-06, V1-07). Gate V1-10 green. Gate V1-09 green with its suite as uid 65534
  (27 of 27); one earlier full run showed J-OI-20 `t32-tools-list-stateless` "no reply with id 1" once, and J-OI-20 passed alone
  and in the next full run (most likely CPU starvation while several gates ran at once; no product race found in verification round 1, and the rigs now keep the received lines and arrival times of a failed expectation). J-AU-11 in run 1 was not that flake: the suite's decoy variable `AIBOX_V114_DECOY` made `aibox mcp serve` exit 2 before `initialize` (R-X1).
- Verification round 1 (`reviews/v114-verify-r1.md`, ready after fixes), applied: B-1 `Capture` has one N plus 5 s deadline over every
  wait, SIGKILL and a closed reader at the deadline, and a zero-byte exit is `input_failed` (tests: stdout closed with SIGTERM
  ignored, a `setsid` grandchild holding the pipe, an exit without a sample). H-1, H-2, H-3, H-5, H-4 (SD-13), N-5, N-6, W-3 to W-5
  in the host harness with the selftest covering each (R-X10). W-1 and W-2: recorders of `*at` calls and `connect` (R-X8). N-1 reading
  IDs renamed R-X1 to R-X7. N-7 corrected above. N-8 received lines in the MCP checks of v1-14 and v1-09.
- 2026-12-12 Independent verification round 2 (sage) at `3e53641f`: **ready**. Re-run: V1-14 gate 15 of 15, V1-09 gate and suite 27 of 27 (uid 65534), unit tests 29 of 29, `--selftest` ok; B-1 checked with hostile `parec` fakes (bounded in every path). Open follow-ups, none blocking: R2-W1 (strace `-f` split `<unfinished ...>`/`resumed` lines are skipped by `parse_writes`/`parse_strace`; join by pid or use `-ff`), R2-N1 (`cmd.WaitDelay` unset in `internal/audiodiag/real.go` `command()`), R2-N2 (R-H7 should state that every image created during the run is treated as the run's own, valid on a disposable host); W-6 and W-7 accepted open (W-7 with SD-9 on the v2 list). Report: `reviews/v114-verify-r2.md`.
- 2026-12-12 **Owner instruction** (2026-12-12): implementation continues to V1-23, then one combined host session. The host journeys J-AU-30 to J-AU-35 and J-AU-37 are carried to that session (smoke-test J-AU-33 step 2 and J-AU-35 first); the phase merges on the offline gate and verification round 2.
- Evidence: the offline gate of `9cac3c36` (V1-14 merged as #555) passed, with the acceptance suite recorded at 15 of 15 journeys and
  the chained V1-10 gate. The committed evidence is `evidence/v1/V1-14-9cac3c36/` (`offline-evidence.json`,
  `acceptance-summary.json`, `inspect-audio.json`). The host journeys J-AU-30 to J-AU-35 and J-AU-37 are not run yet and are listed
  under `notRun` in the evidence.
