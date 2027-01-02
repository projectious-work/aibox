# Terraform and HCL language guide

## Purpose and scope

Terraform rules for repositories that declare `terraform` in
`standards.toml`. The general rules are in the
[language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-TF-001** | Style source | HashiCorp's Terraform style guide |
| **LNG-TF-002** | Engine | Terraform; OpenTofu MAY replace it per repository, with the same rules applied to `tofu` commands |
| **LNG-TF-003** | Documentation | A `description` on every variable and output; a README per module (terraform-docs MAY generate it) |
| **LNG-TF-004** | Versions | `required_version` and `required_providers` with version constraints; `.terraform.lock.hcl` committed |
| **LNG-TF-005** | Formatter | `terraform fmt` |
| **LNG-TF-006** | Linter | `terraform validate` and TFLint with a committed `.tflint.hcl`, the Terraform ruleset with `preset = "all"`, and the provider's ruleset |
| **LNG-TF-007** | Types | A `type` constraint and, where values are restricted, a `validation` block on every variable |
| **LNG-TF-008** | Test runner | `terraform test`; local-fast tests use `command = plan` and `mock_provider`, and tests that apply real resources are opt-in integration tests |

## Verification commands

**LNG-TF-009** The local-fast gate runs:

```sh
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
tflint --recursive
terraform test
```

## Providers and modules

| ID | Class | Sources |
|---|---|---|
| **LNG-TF-010** | Use | Official and partner providers from the public registry; the repository's own modules |
| **LNG-TF-011** | Allowed | Community modules after supply-chain review, pinned per `LNG-TF-013` |
| **LNG-TF-012** | Avoid | Unmaintained modules; `local-exec` and `null_resource` scripts where a provider resource exists |

## Rules

- **LNG-TF-013** Modules from registries or Git are pinned to an exact
  version or commit; providers are pinned through the committed lock file.
- **LNG-TF-014** State is remote, with locking and encryption at rest, and
  access is restricted to the deploying identities. Local state is used only
  for disposable experiments.
- **LNG-TF-015** No secrets in code, variables files, or plain outputs.
  Secrets come from a secret store at apply time; outputs that carry them are
  `sensitive = true`. State is treated as secret because it contains them.
  See the [secrets standard](../secrets-data-and-cryptography.md#secrets-and-sensitive-data).
- **LNG-TF-016** Every apply runs a saved plan (`terraform plan -out`) that a
  person reviewed; `terraform apply -auto-approve` without a reviewed plan is
  not used against shared environments.
- **LNG-TF-017** Resources and variables use `snake_case` names without
  repeating the resource type; files follow the style guide's layout
  (`main.tf`, `variables.tf`, `outputs.tf`, `terraform.tf`, `providers.tf`).
- **LNG-TF-018** Changes made outside Terraform are not left in place; drift
  is imported or reverted.
- **LNG-TF-019** The preset `all` of the Terraform ruleset SHOULD be used, because the
  preset `recommended` does not report missing descriptions (`LNG-TF-003`), names, and the
  file layout (`LNG-TF-017`). No scanner for insecure cloud settings is a default; a
  security review covers them (`SEC-020`).

## Agent briefing

> Terraform: HashiCorp style guide. `terraform fmt`, `validate`, TFLint,
> `terraform test`. Pin Terraform, providers (lock file), and modules.
> Remote state with locking and encryption; no secrets in code or plain
> outputs; state is secret. Apply only a saved, reviewed plan; no unmanaged
> drift.
