# YAML language guide

## Purpose and scope

YAML rules for repositories that declare `yaml` in `standards.toml`: files that a system
runs or deploys from, such as Compose files, Kubernetes manifests, and workflows of GitHub
Actions. The configuration of a tool alone needs no declaration (`LNG-007`). Playbooks
follow the [Ansible guide](ansible.md). The general rules are in the
[language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-YML-001** | Style source | YAML 1.2.2; the default rules of yamllint |
| **LNG-YML-002** | Comments | A comment says why a value is set (`ARC-031`) |
| **LNG-YML-003** | Formatter | None beyond yamllint; Prettier where the repository already uses it |
| **LNG-YML-004** | Linter | yamllint with a committed `.yamllint`, started with `--strict` |
| **LNG-YML-005** | Schema check | check-jsonschema, for a format with a published schema |
| **LNG-YML-006** | Workflows of GitHub Actions | actionlint for mistakes, zizmor for security |

## Verification commands

**LNG-YML-007** The local-fast gate runs:

```sh
yamllint --strict .
check-jsonschema --schemafile schemas/compose-spec.json compose.yaml   # per format
actionlint && zizmor --offline .                                       # with workflows
```

## Libraries

**LNG-YML-008** The library that reads YAML is chosen in the guide of the host language. It
loads data only, never objects: in Python `yaml.safe_load`.

## Rules

- **LNG-YML-009** A text that YAML 1.1 reads as something else SHOULD be quoted: `"no"`,
  `"on"`, `"1.10"`, `"0644"`. Truth values are `true` and `false`. `truthy` and
  `octal-values`, which `.yamllint` enables, report a part of it, but not a version such as
  `1.10`.
- **LNG-YML-010** A key SHOULD stand only once in a mapping (`key-duplicates`); most
  readers silently take the last one.
- **LNG-YML-011** The schema SHOULD be a file in the repository with its source and version,
  so that the check needs no network.
- **LNG-YML-012** A workflow SHOULD pin each action to a full commit hash, set
  `permissions` to the least it needs, and pass text from outside through `env`, never with
  `${{ }}` inside `run`. zizmor reports all three.

## Agent briefing

> YAML: yamllint `--strict`, check-jsonschema against a committed schema. Quote texts such as
> `"no"`, `"on"`, `"1.10"`, `"0644"`; no duplicate keys; load data only (`safe_load`).
> GitHub workflows: actionlint and zizmor; actions pinned to a commit hash, least
> `permissions`, outside text through `env`, never `${{ }}` in `run`.
