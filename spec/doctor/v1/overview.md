# Doctor: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-16, "Deliver doctor and task-sized guidance". Its companion is `guidance@v1`, which owns the how-to guides, the templates and the Adapt a Feature recipe.

## Goal

Give a user, a project agent and an operator one read-only way to ask "what is wrong here, which layer set that value, and what is the one next step". The answer is a list of findings with a closed code, a severity, a status, the layer or probe that the fact came from and a remediation that names a guide the same binary serves as an MCP resource.

Four facts shape the design.

1. **The payload already exists.** `operation-core@v1` freezes `check_workspace` and `check_environment` with a closed finding (`code`, `severity`, `status`, `message`, `source`, `path`, `observedAt`, `remediation`). This version adds no member. It closes the *content* of those members: a registry of 45 codes, a message grammar that carries the reason, a source grammar that carries the layer, a path grammar that carries the key and a remediation grammar that carries the guide.
2. **Provenance is the layer of the key.** `settings-and-logging@v1` already tells which layer set each effective value. Doctor does not recompute it. A finding about a key repeats the layer of the entry that `inspect_workspace` gives for the same key, and a case proves that the two agree.
3. **Findings are data; exit codes are a projection.** A doctor that found problems still did its job. The envelope says `succeeded`, MCP says `isError` false, and the CLI derives the exit class that chapter 18 prescribes (0, 2, 3, 4, 6). Owner question Q1 records the alternative.
4. **Read-only is provable.** The set of files and child processes a run may touch is a closed table; a hash of the project, home and state before and after is the proof. v0's doctor wrote migration files while diagnosing and always exited 0; neither survives.

## What is built on

`operation-core@v1`, `operator-interface@v3`, `environment-lifecycle@v2` (read-only probes and policy), `settings-and-logging@v1` (layers and rejection reasons), `workspace-customization@v1` (the `diagnostics` section), `harness-state@v2` (its findings are mirrored, not recomputed), `terminal-workspace@v2` (markers), `credential-transfer@v2` (doctor never reads a secret), `tool-catalog@v1`, `docs-matrix@v1` and `processkit-integration@v1` (no finding about a third-party product).

## Gaps against frozen specifications

`interfaces.json` `baseline.gaps` lists them. The one that blocks implementation is G1: `operator-interface@v3` forbids registering `check_workspace`, `check_environment` and the command `doctor` (OI-006, OI-003, OI-333, `registry.absent`, `notIncluded`) and fixes the guide and template set. A minimal `operator-interface@v4` is proposed there; it is not drafted here.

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

Q1, Q2, Q6 and Q7 concern this version; Q3 to Q5 concern `guidance@v1`. The file `/home/aibox/worktrees/reviews/v116-owner-questions.md` holds each question in plain language with options and the recommended one first. The contract is written on the recommended options.
