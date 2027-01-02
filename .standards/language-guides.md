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
| `cpp` | [C++](languages/cpp.md) | `LNG-CPP` |
| `web` | [HTML and CSS](languages/web.md) | `LNG-WEB` |
| `shell` | [Shell](languages/shell.md) | `LNG-SH` |
| `sql` | [SQL](languages/sql.md) | `LNG-SQL` |
| `dockerfile` | [Dockerfile](languages/dockerfile.md) | `LNG-DKR` |
| `terraform` | [Terraform and HCL](languages/terraform.md) | `LNG-TF` |
| `ansible` | [Ansible](languages/ansible.md) | `LNG-ANS` |
| `yaml` | [YAML](languages/yaml.md) | `LNG-YML` |
| `markdown` | [Markdown](languages/markdown.md) | `LNG-MD` |

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Contents of a guide

- **LNG-001** Each guide builds on the language's recognized style guide and
  states only additions and deviations; it does not restate the source.
- **LNG-002** Each guide names, in this order: style sources, doc-comment
  format, formatter, linter, type checker where the language has one, test
  runner, the verification commands, the profiler where the language has an
  established one, a library list, and language-specific rules.
- **LNG-003** Each guide names one tool per job (version and package
  management, formatting, linting, type checking, testing, and each kind of
  profiling). A repository does
  not add a second tool for a job the guide already covers.
- **LNG-004** The library list has three classes: use (the default choice),
  allowed (acceptable with a reason), and avoid (not added to new code). In a
  language with many libraries it is a table with one row per topic: at most one
  default, and the allowed ones. A topic without a sensible recommendation is
  left out. The list names only well-established libraries and stays short; a
  library absent from it follows the
  [software supply-chain standard](software-supply-chain.md) when added.
- **LNG-005** Each guide gives a starting value for the function-length limit
  of `ARC-024` where its linter supports one.

## Applying a guide

- **LNG-007** A repository applies the guide of every language it declares in
  `repository.languages` and declares every language it contains beyond
  one-off generated files. Three things need no declaration: a script that only
  runs the checks of the declared languages and tests their preconditions, the
  configuration and tests that the guide of a declared language asks for, and
  YAML and Markdown files that are not a product of the repository, such as the
  configuration of a tool or a README.
  A repository that used a language before its guide existed MAY declare it
  later.
- **LNG-008** The repository's committed tool configuration (formatter,
  linter, type checker, compiler flags) is authoritative. Where it differs
  from the guide, the configuration wins and the difference is deliberate.
- **LNG-009** A new repository starts its tool configuration from the guide's
  settings. It SHOULD start from the template of its language: `new-project` of
  the standards repository creates a small working program with these settings
  ([Project templates](#project-templates)).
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
- **LNG-016** Whoever writes code uses the library that `[libraries.<language>]`
  in `standards.toml` names for a topic, else the default of the guide. An entry
  needs neither a reason nor an approval; for a topic that the guide leaves out,
  it is the recommendation of the project. A library that a project already uses
  stays, also without an entry. The table does not lift the check of name and
  publisher (`SSC-032`), the waiting time (`SSC-031`), the licence rules
  (`SSC-007`), the rules for cryptography and secrets, or the list to avoid,
  which needs an exception (`PRF-005`).

## Adding a guide

- **LNG-014** A guide for a further language is added when a repository first
  uses that language, or earlier when the owner asks for it, together with its
  key in the repository-settings schema and its prefix in the
  [rule-ID table](README.md#rule-ids).
- **LNG-015** A guide names only real, well-known tools and style sources.

## Project templates

These rules apply to the standards repository, which holds one template for each
language that `new-project` knows in `templates/projects/`. From its checkout,
this command creates a project in a new folder:

```sh
python3 scripts/standards.py new-project ../billing-api --language python
```

- **LNG-017** Before a release of the standards, every template MUST have the
  newest versions that `SSC-031` allows, or the development note names each
  version that is kept back and why. The trial of all templates
  (`scripts/check-templates.py`) MUST then pass.
- **LNG-018** After a change of a template or of its guide, the trial of this
  language MUST pass. The changelog MUST name each change of a template that
  existing projects should copy.

## Retired rules

- LNG-006: retired in v3.0.0; the README conventions require the agent briefing

## Agent briefing

> Apply the guide of each language in `standards.toml` `repository.languages`
> (`languages/<key>.md`). The committed tool config wins; new repositories
> start from the guide. One tool per job, versions pinned, verification
> commands in the local-fast gate. Libraries: first `[libraries.<language>]` in
> `standards.toml`, then the default of the guide; others go through supply-chain
> review. New repository: `new-project`. Suppressions name rule and reason.
