# Application configuration standard

## Purpose and scope

This standard defines predictable, inspectable, and safe configuration for
projectious.work applications. It applies to applications that combine two or
more configuration sources. Libraries with no autonomous runtime use their
host application's configuration contract instead.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

Services and workers take configuration from the environment; CLIs use
layered files. Both positions are owned by `PRF-021` (*Twelve-Factor App*
factor III).

## Precedence

**CFG-001** When present (CLIs; services normally use only defaults, environment, and
flags), configuration layers resolve from lower to higher precedence:

```text
built-in defaults
→ system configuration
→ user configuration
→ project or repository policy
→ environment variables
→ command-line or invocation overrides
```

**CFG-002** A project MAY omit layers but MUST NOT reorder layers silently. Invocation
overrides affect only that invocation unless an explicit write command is
used.

## Authority is separate from precedence

**CFG-003** Higher precedence does not grant unlimited authority. Every setting belongs to
an authority class, such as presentation, operation, security, credential,
executable discovery, storage, or policy. A committed project file MUST NOT,
without explicit authorization:

- select or replace executables;
- introduce credentials or secret values;
- weaken system or user security policy;
- redirect logs, caches, or durable state outside permitted roots; or
- enable a new network or output destination.

**CFG-004** Rejected settings produce actionable diagnostics rather than being ignored.

## File and value behavior

- **CFG-005** Configuration file locations and path anchors are documented.
- **CFG-006** Project policy and mutable operational state use separate locations.
- **CFG-007** Unknown keys and unsupported versions follow an explicit fail or
  compatibility-warning policy.
- **CFG-008** Relative paths resolve against the configuration file or another documented
  anchor, never an accidental current directory.
- **CFG-009** Environment variables use a project-specific uppercase prefix.
- **CFG-010** Empty, absent, null, and default values have distinct documented semantics.
- **CFG-011** Configuration schemas are versioned when the file is a public contract.
- **CFG-012** Deprecated keys identify their replacement and removal horizon.

Secrets in configuration: see `SDC-001`.

## Effective configuration and provenance

**CFG-014** Applications with layered configuration MUST expose a diagnostic view of the
effective configuration. It reports, in deterministic key order:

- every supported key exactly once;
- its redacted effective value;
- the winning source and source layer;
- loaded and absent file layers;
- overridden sources when useful; and
- rejected settings with reasons.

**CFG-015** Sensitive paths, credentials, tokens, personal data, and secret-shaped values
are redacted as `LOG-010` requires. Diagnostic output MUST be available in a stable
machine-readable form for applications that expose machine interfaces.

## Testing

**CFG-016** Tests cover precedence permutations, authority restrictions, missing and
malformed files, unknown keys, deprecated values, path anchoring, environment
isolation, redaction, and deterministic provenance output, isolated as
`VER-011` requires.

## Retired rules

- CFG-013: retired in v3.0.0; see `SDC-001`

## Agent briefing

> Configuration precedence answers which source wins; authority answers
> whether that source may set the key at all. Preserve both, expose redacted
> provenance, and never use committed project configuration as an implicit
> privilege escalation path. Services and workers are environment-first
> (*Twelve-Factor App* III); layered files are for CLIs.
