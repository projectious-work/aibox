# Doctor: overview (version 3)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is **frozen** (2026-12-20); it supersedes `doctor@v2` in full and is a complete copy (`CHANGES.md` lists the differences) for roadmap phase V1-16, "Deliver doctor and task-sized guidance". Its companion is `guidance@v2`, which owns the how-to guides, the templates and the Adapt a Feature recipe.

## Goal

Give a user, a project agent and an operator one read-only way to ask "what is wrong here, which layer set that value, and what is the one next step". The answer is a list of findings with a closed code, a severity, a status, the layer or probe that the fact came from and a remediation that names a guide the same binary serves as an MCP resource.

Four facts shape the design.

1. **The payload already exists.** `operation-core@v1` freezes `check_workspace` and `check_environment` with a closed finding (`code`, `severity`, `status`, `message`, `source`, `path`, `observedAt`, `remediation`). This version adds no member. It closes the *content* of those members: a registry of 45 codes, a message grammar that carries the reason, a source grammar that carries the layer, a path grammar that carries the key and a remediation grammar that carries the guide.
2. **Provenance is the layer of the key.** `settings-and-logging@v1` already tells which layer set each effective value. Doctor does not recompute it. A finding about a key repeats the layer of the entry that `inspect_workspace` gives for the same key, and a case proves that the two agree.
3. **Findings are data; exit codes are a projection.** A doctor that found problems still did its job. The envelope says `succeeded`, MCP says `isError` false, and the CLI derives the exit class that chapter 18 prescribes (0, 2, 3, 4, 6). Owner question Q1 records the alternative.
4. **Read-only is provable.** The set of files and child processes a run may touch is a closed table; a hash of the project, home and state before and after is the proof. v0's doctor wrote migration files while diagnosing and always exited 0; neither survives.

## What is built on

`operation-core@v1`, `operator-interface@v4` (frozen; v3 is its frozen base), `environment-lifecycle@v2` (read-only probes and policy), `settings-and-logging@v1` (layers and rejection reasons), `workspace-customization@v1` (the `diagnostics` section), `harness-state@v2` (its findings are mirrored, not recomputed), `terminal-workspace@v2` (markers), `credential-transfer@v2` (doctor never reads a secret), `tool-catalog@v1`, `docs-matrix@v1` and `processkit-integration@v1` (no finding about a third-party product).

## Gaps against frozen specifications

`interfaces.json` `baseline.gaps` lists them. The one that blocks implementation is G1: `operator-interface@v3` forbids registering `check_workspace`, `check_environment` and the command `doctor` (OI-006, OI-003, OI-333, `registry.absent`, `notIncluded`) and fixes the guide and template set. A minimal `operator-interface@v4` is drafted on this branch (`docs/specs/operator-interface/v4`, `CHANGES.md`) and co-frozen with this version and `guidance@v2`; G8 and G9 record the two supersessions it states for doctor only.

## v0 inventory and disposition

`interfaces.json` `v0Inventory` quotes every v0 doctor message by file and line (`cli/src/doctor.rs`, `audit.rs`, `integrity.rs`, `audio.rs`, `cli.rs`) and `v0Disposition` gives each check one of preserved, changed, dropped or added with a reason. Most v0 checks concerned a third-party content product, a vendor harness shim or files that v1 never creates; they are dropped. The ones that survive are the native definition and its inputs, mount sources, the engine, the image-versus-configuration comparison and the resource thresholds.

## Offline and host verification

Offline journeys (J-DR-01 to J-DR-17) use fixture projects (`fixtures/projects`), injected facts and fakes. Host journeys (J-DR-30 to J-DR-33) run on a disposable linux/amd64 Docker host and record booleans, counts and digests only.

## Trade-offs worth knowing

- **One finding per failing subject.** A project with many failing mounts returns many findings, bounded at 4096. The alternative, one finding with a list, would need a member that the closed payload does not have.
- **Reason in the message.** The closed finding has no reason member, so the reason is the bracketed prefix of `message`. It is as testable as a member and costs no schema change.
- **Container facts are `unavailable` on a host shell.** The local context is meant to run inside the workspace. Run elsewhere, it says what it cannot see instead of reporting health.
- **The online check is narrow.** Only the lock comparison reads a registry, only in the operator context and only on request.

## Owner questions

All questions were answered A by the owner on 2026-12-15; the contract is written on that option. The text below records the questions and options.

### Q1. When doctor finds a problem, is the tool call an error?

Doctor always finishes its diagnosis. Two frozen rules disagree about what to report when a finding fails:

- `operation-core@v1` says that a finished operation has the outcome `succeeded` and exits 0.
- Chapter 18 says that doctor exits 2, 3, 4 or 6 by the worst failed finding, and that MCP marks domain failures with `isError` true.

Options:

- **A (recommended).** The run is `succeeded`. The findings are data, so MCP `isError` is false. The command-line exit code is derived from the findings by the rule of chapter 18. `operator-interface@v4` records that this replaces the first exit rule of `operation-core@v1` for the two doctor tools only (`doctor@v3` gap G8). Reason: an agent does not treat a correct diagnosis of a broken project as a broken tool, and scripts still get the exit code.
- B. As A, but MCP sets `isError` true whenever the exit code is not 0, so MCP and command line signal alike. Cost: the outcome `succeeded` and `isError` true together; the frozen rule that `isError` follows the outcome is broken for one tool and a client cannot tell a broken tool from a broken project.
- C. The outcome is `failed` with a new error code `findings_failed`. Cost: a new error code, a change to a frozen schema, and a failed outcome that still carries complete data.

Owner answer 2026-12-15: A (accepted as recommended). Marker `(Q1)` in DR-041.

### Q2. Which example shows the demo fault?

The roadmap demo runs doctor on `examples/minimal`, which is healthy, so it cannot show "a reproducible fault and a bounded recovery action".

- **A (recommended).** Add a new example `examples/doctor-fault`: a project that selects one catalog Feature (zig) with an option value outside its list. The demo run changes to this example in the freeze commit, as V1-13 did for its demo. The fix is one edit that the guide `tools` describes, and the MCP half of the demo calls `check_workspace` on the same example. Reason: the demo then proves a fault, one edit and a clean run, with no Feature copy in `examples/`.
- B. Keep `examples/minimal` and create the fault with a flag. Cost: a test-only flag in a product command.
- C. Keep the demo as written and show the fault only in the fixtures. Cost: the demo proves nothing.

Owner answer 2026-12-15: A (accepted as recommended). Marker `(Q2)` in DR-090.

### Q6. May doctor read a registry?

Doctor is offline by default. One check could compare the lock file with the registry to find a stale lock.

- **A (recommended).** Only the check `feature.lock-current`, only in the operator context, only with `--online`. It sends anonymous HTTPS requests to the registry host of each Feature reference: no credential is ever opened or sent, no redirect to another host, at most 5 seconds and 64 KiB per reference, proxy variables honoured. A private registry answers "needs authentication" and is reported as not examined. In the local context the check says "not authorized". Reason: it finds a stale lock without opening a credential, and the local context never opens a network connection.
- B. No online check in V1. Cost: a stale lock is found only at build time. The online code and its tests are dropped from this phase.
- C. Online by default. Cost: breaks the offline rule of chapter 16.

Owner answer 2026-12-15: A (accepted as recommended). Marker `(Q6)` in DR-012 and DR-015.

### Decisions taken without a question

- **D-credential.** `credential.source` is part of the operator doctor: chapter 17 requires it. It examines the host sources of credential mounts by stat and access only, never opens them, and reports a source that exists but cannot be read as a fault (`failed`, exit 6). (`doctor@v3` DR-076.)
- **D-generic.** The Adapt a Feature recipe is generic; `kubernetes/k9s` is only the worked example and the acceptance exemplar. aibox stays standalone. (`guidance@v2` GD-050, GD-051.)
- **D-oi4 (was Q9, information only).** `operator-interface@v4` was frozen together with `doctor@v1` and `guidance@v1` and is unchanged here. Its only changes register the command `doctor` and its two tools, adopt the new guide set and state two supersessions for doctor only (the first exit rule of `operation-core@v1` and the fail-fast settings rule CFG-006). Decided by the coordinator under the owner's delegated approval; see `docs/specs/operator-interface/v4/CHANGES.md`.

## Decisions

Decisions of the integration owner under the owner's delegated approval of 2026-12-04 (version 2); they are not answers of the owner, and the owner may veto them.

- **V2-1 (D-1).** Case c16 keeps its project `projects/ok` and takes its selected and installed Features as facts (`local/k9s-copy`, `zig/zig`); the golden `feature.installed` is `passed`.
- **V2-2 (D-2).** DR-029 states what the goldens show: outside a container the static `harness.*` findings are `skipped` `not_applicable` and the probe findings `unavailable` `not_in_container`.
- **V2-3 (DR-S1 to DR-S8).** The journey text of c25, the subject and order of an `unknown` credential source, the inputs of `harnessFindings`, the drift record, the generation file in the probe list, the digest compared by `feature.lock-current` (`resolved`), the record state of `operation.records` (`executing`), and `SPEC.toml` without the draft comment: stated as proposed in the triage.
- **V2-4 (DR-S9).** A rejected settings layer is left out as a whole, except that a valid `--format` and a valid `--log-format` of the invocation still decide the rendering; with `--format json` standard output holds exactly one JSON document in every case (DR-050, DR-062).
- **V2-5 (layout).** `$id` and the paths in this version carry `docs/specs` (the layout of the standards v3); the frozen version 1 keeps the former prefix.

- **V3-1 (F1, F2, F6, F17).** A run does linear work, one shared nesting check (10000 levels) precedes every JSON-with-comments parse of the executable, and every probe has its own 5-second bound; a probe that reaches it is `unavailable` `probe_failed`, the findings that are made are never lost.
- **V3-2 (F3, F4, F5, F11, F12, F15, F16).** What doctor did not look at or could not read is `unavailable` or `skipped` with the true reason, never `passed`: the record store, the creation record, the listing, the endpoint, the launcher, the lock entries, the manifests of the copies, the bounded files, the cgroup metrics.
- **V3-3 (F7, F13, F14, F18).** A `path` with a control character is `<invalid>`; the mount alias `src` and a dangling link count; the build members and the context outside the project count; a reference with dot segments is invalid; a local manifest is read as JSON with comments.
- **V3-4 (F8).** `feature.installed` is judged only where the install record is defined and only in the workspace container of the project; otherwise it is `skipped` `not_applicable`.
- **V3-5 (F9, F10).** The registry client sends no Referer and follows no redirect with userinfo; it makes exactly one anonymous token request per reference and run (a token is valid for one repository only), under the rules of `readOnly.probes.online.tokenFlow`.
- **V3-6 (IN-20).** The probe codes of `harness.*` inside a container come from the probe.
- **V3-7 (layout).** `$id` and the paths carry `docs/specs`.

## Approval

- **Version 3:** frozen 2026-12-20 for V1-16 under the owner's delegated approval (2026-12-04) by the integration owner, after the independent verification round 1 (`reviews/v116-verify-r1.md`, findings 1 to 24 and the surviving mutants). The corrections listed in `CHANGES.md` are decisions of the integration owner, not answers of the owner; the owner may veto. The owner answers of version 1 stand unchanged.

- **Version 2:** frozen 2026-12-20 for V1-16 under the owner's delegated approval (2026-12-04) by the integration owner, after the first integration of the implementation with the acceptance suite (`reviews/v116-int1-triage.md`). The corrections listed in `CHANGES.md` are decisions of the integration owner, not answers of the owner; the owner may veto. The owner answers of version 1 stand unchanged.

- **Version 1:** Frozen 2026-12-15 for V1-16 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `a58c46a3`. Owner answers of 2026-12-15 are recorded in SPEC.toml `decisions`. Co-frozen with operator-interface@v4, doctor@v1 and guidance@v1 in one commit (V1-16). Owner answers of 2026-12-15, all A.
