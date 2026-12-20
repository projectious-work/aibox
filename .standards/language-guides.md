# Language guides standard

## Purpose and scope

This standard defines what every language guide under `languages/` contains
and how a repository applies it. The guides turn the
[software architecture and code design standard](software-architecture-and-code-design.md)
into concrete tools, settings, and rules per language. A repository declares
the guides that apply in `standards.toml` under `repository.languages`; see
[`schemas/repository-settings-v1.schema.json`](schemas/repository-settings-v1.schema.json).

| Key | Guide | Prefix |
|---|---|---|
| `python` | [Python](languages/python.md) | `LNG-PY` |
| `typescript` | [TypeScript and JavaScript](languages/typescript.md) | `LNG-TS` |
| `go` | [Go](languages/go.md) | `LNG-GO` |
| `rust` | [Rust](languages/rust.md) | `LNG-RS` |
| `zig` | [Zig](languages/zig.md) | `LNG-ZIG` |
| `c` | [C](languages/c.md) | `LNG-C` |
| `shell` | [Shell](languages/shell.md) | `LNG-SH` |
| `sql` | [SQL](languages/sql.md) | `LNG-SQL` |
| `dockerfile` | [Dockerfile](languages/dockerfile.md) | `LNG-DKR` |
| `terraform` | [Terraform and HCL](languages/terraform.md) | `LNG-TF` |
| `ansible` | [Ansible](languages/ansible.md) | `LNG-ANS` |

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Contents of a guide

- **LNG-001** Each guide builds on the language's recognized style guide and
  states only additions and deviations; it does not restate the source.
- **LNG-002** Each guide names, in this order: style sources, doc-comment
  format, formatter, linter, type checker where the language has one, test
  runner, the verification commands, a library list, and language-specific
  rules.
- **LNG-003** Each guide names one tool per job (version and package
  management, formatting, linting, type checking, testing). A repository does
  not add a second tool for a job the guide already covers.
- **LNG-004** The library list has three classes: use (the default choice),
  allowed (acceptable with a reason), and avoid (not added to new code). It
  names only well-established libraries and stays short; a library absent
  from the list follows the
  [software supply-chain standard](software-supply-chain.md) when added.
- **LNG-005** Each guide gives a starting value for the function-length limit
  of `ARC-024` where its linter supports one.

## Applying a guide

- **LNG-007** A repository applies the guide of every language it declares in
  `repository.languages` and declares every language it contains beyond
  one-off generated files.
- **LNG-008** The repository's committed tool configuration (formatter,
  linter, type checker, compiler flags) is authoritative. Where it differs
  from the guide, the configuration wins and the difference is deliberate.
- **LNG-009** A new repository starts its tool configuration from the guide's
  settings.
- **LNG-010** The verification commands of each declared language run in the
  local-fast gate of the
  [software verification standard](software-verification-and-release-engineering.md#local-fast)
  and fail the gate on any finding.
- **LNG-011** Tool and compiler versions are pinned in committed files (lock
  file, toolchain file, or version file) so every machine and agent runs the
  same versions.
- **LNG-012** A lint suppression names the rule it suppresses and states its
  reason on the same line; blanket suppressions of a file or a whole rule set
  are not used outside generated code.
- **LNG-013** Generated code is marked as generated and excluded from lint
  rules it cannot meet; it is never edited by hand.

## Adding a guide

- **LNG-014** A guide for a further language is added when a repository first
  uses that language, together with its key in the repository-settings schema
  and its prefix in the [rule-ID table](README.md#rule-ids).
- **LNG-015** A guide names only real, well-known tools and style sources.

## Retired rules

- LNG-006: retired in v3.0.0; the README conventions require the agent briefing

## Agent briefing

> Apply the guide of each language in `standards.toml` `repository.languages`
> (`languages/<key>.md`). The committed tool config wins; new repositories
> start from the guide. One tool per job, versions pinned, verification
> commands in the local-fast gate. Use/allowed/avoid library lists; others go
> through supply-chain review. Suppressions name rule and reason.
