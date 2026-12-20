# Host-gated release conformance

## Purpose and scope

This document defines reusable acceptance cases for implementations of the
[human-controlled host-phase execution standard](human-controlled-host-phase-execution.md).

**HGC-040** Projects MAY add stronger cases but MUST NOT silently omit
applicable cases.

**HGC-041** Each case records candidate identity, platform, adapter, outcome,
evidence paths, and the reason for every skip.

**HGC-042** Negative cases pass only when the gate refuses safely and produces
the expected failure evidence.

## Mandatory case groups

### Handover and lifecycle

- **HGC-001** Accept a valid version-bound handover from a checkout at a different root.
- **HGC-002** Reject producer-local absolute operator locators and identity mismatches.
- **HGC-003** Reject missing, additional, mutable, traversing, linked, special, or
  world-writable inputs where prohibited.
- **HGC-004** Reject pre-existing runtime/evidence and attempted run reuse.
- **HGC-005** Prove lifecycle ownership and manifest finalization ordering.
- **HGC-006** Prove publication journals do not mutate validation evidence.
- **HGC-007** Retain failure evidence while performing exact cleanup.

### Bootstrap and environment

- **HGC-008** Neutralize inherited home, path, language, package-manager, container,
  scanner, credential, and project-configuration variables.
- **HGC-009** Verify bootstrap manager, runtime, dependencies, and locks.
- **HGC-010** Cover acquisition and already-present exact-runtime paths.
- **HGC-011** Cover safe symlinks, unsafe targets, helpers, wrappers, and multicall tools.
- **HGC-012** Emit advisory-only remediation without executing it.

### Capability adapters

- **HGC-013** Exercise every supported adapter against its declared probes.
- **HGC-014** Cover Docker Desktop, OrbStack, Podman, missing Compose/Buildx, and invalid
  helpers where supported.
- **HGC-015** Fail on a missing capability rather than a product-name mismatch.
- **HGC-016** Test unpublished-image rehearsal without changing the candidate.
- **HGC-017** Verify offline/no-pull build policy where required.

### Coverage and runtime authority

- **HGC-018** Prove the mandatory core always runs.
- **HGC-019** Prove every conditional surface is selected or skipped with a reason.
- **HGC-020** Verify changed-path provenance and publisher revalidation.
- **HGC-021** Cover readiness without nested authority and require full lifecycle only for
  changed inputs or claimed behavior.

### Vulnerabilities and caches

- **HGC-022** Distinguish fix-available blockers, no-fix warnings, scanner failures, and
  reviewed exceptions while retaining raw output.
- **HGC-023** Run every gate check with content-addressed reuse enabled.
- **HGC-024** Reject incomplete cache identities and exercise force-fresh behavior.
- **HGC-025** Prove downloaded caches cannot be mistaken for repository applications.

### Publication and cleanup

- **HGC-026** Reject incomplete, changed, unauthorized, or partition-invalid evidence.
- **HGC-027** Retry partial publication without rerunning validation.
- **HGC-028** Prove idempotent upload/push behavior where supported.
- **HGC-029** Simulate failure after temporary resource creation and verify exact cleanup
  without prune, broad deletion, or global process kill.

### Operator presentation

- **HGC-030** Verify evidence is flushed before events are rendered.
- **HGC-031** Cover heartbeat, warning, skip, failure, cleanup, and plain fallback.
- **HGC-032** Prove UI failure does not rerun candidate execution.
- **HGC-033** Test literal control-sequence-safe rendering and copy/selection behavior.
- **HGC-034** Assert one frame per panel, no empty containers, correct heading adjacency,
  and equivalent narrow/wide semantic hierarchy.
- **HGC-035** Prove presentation and clipboard state are excluded from evidence.

### Dry-run

- **HGC-036** Run complete validation and create release-ready evidence.
- **HGC-037** Prove no commit, tag, push, signing, publication, or equivalent mutation.
- **HGC-038** Distinguish `--dry-run` from a no-execution `--plan` operation.

## Reference profiles

- **ainfra:** two-stage bootstrap, cross-compiled artifacts, version-bound
  handover, native checks, and exact image cleanup.
- **aibox:** multi-runtime adapters, impact-selected coverage, vulnerability
  disposition, retryable publication, evidence-first UI, and cache attestation.

**HGC-039** Reference fixtures express portable properties. They do not make uv, Python,
Textual, a container product, or repository-specific paths mandatory.

## Agent briefing

> Implementations of host-phase execution pass every applicable mandatory case
> group (handover and lifecycle, bootstrap, adapters, coverage, vulnerabilities
> and caches, publication and cleanup, operator presentation, dry-run). Record
> candidate identity, platform, adapter, outcome, evidence paths, and a reason
> for every skip. Negative cases pass only when the gate refuses safely with
> the expected failure evidence.
