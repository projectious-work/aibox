# Ansible language guide

## Purpose and scope

Ansible rules for repositories that declare `ansible` in `standards.toml`.
The general rules are in the [language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-ANS-001** | Style sources | The ansible-lint rules and the Red Hat Community of Practice automation good practices |
| **LNG-ANS-002** | Documentation | A README per role; role variables documented in `meta/argument_specs.yml`; a `name` on every play and task |
| **LNG-ANS-003** | Versions | ansible-core version pinned in the Python lock file; collections pinned to versions in `requirements.yml` |
| **LNG-ANS-004** | Formatter | `ansible-lint --fix` for supported rules; yamllint for YAML layout |
| **LNG-ANS-005** | Linter | ansible-lint with the `production` profile, and yamllint, both with committed configuration |
| **LNG-ANS-006** | Test runner | Molecule, including its idempotence step |

## Verification commands

**LNG-ANS-007** The local-fast gate runs:

```sh
yamllint .
ansible-lint
molecule test   # per role with a Molecule scenario
```

## Collections

| ID | Class | Collections |
|---|---|---|
| **LNG-ANS-008** | Use | `ansible.builtin`, `ansible.posix` |
| **LNG-ANS-009** | Allowed | `community.general` and vendor-maintained collections, after supply-chain review |
| **LNG-ANS-010** | Avoid | Unpinned collections; roles copied from Galaxy without review |

## Rules

- **LNG-ANS-011** Modules are referenced by fully qualified collection name
  (`ansible.builtin.copy`, not `copy`); ansible-lint `fqcn` is enforced.
- **LNG-ANS-012** Tasks are idempotent: a second run reports no changes,
  verified by Molecule's idempotence step or by a run in check mode
  (`--check --diff`) that reports none.
- **LNG-ANS-013** `command` and `shell` are used only when no module does
  the job, and then with `changed_when` or `creates`/`removes`.
- **LNG-ANS-014** Secrets come from Ansible Vault or a secret-store lookup,
  never from plain variables or inventory files; tasks that handle them set
  `no_log: true`. See the
  [secrets standard](../secrets-data-and-cryptography.md#secrets-and-sensitive-data).
- **LNG-ANS-015** Role variables are prefixed with the role name; defaults
  live in `defaults/main.yml` and are validated by the argument spec.
- **LNG-ANS-016** Playbooks against shared environments run in check mode
  with `--diff` first; the diff is reviewed before the real run.
- **LNG-ANS-017** `.ansible-lint` SHOULD set `strict: true` and enable the rules
  `no-log-password` and `role-argument-spec`, which the profile `production` leaves out;
  they check `LNG-ANS-014` and `LNG-ANS-002`. Without `strict`, the first one only warns.

## Agent briefing

> Ansible: ansible-lint `production` profile, yamllint, Molecule. Pin
> ansible-core and collections. Fully qualified collection names; idempotent
> tasks proven by a second run or check mode; `command`/`shell` only with
> `changed_when`. Secrets from Vault or a secret store with `no_log`, never
> plain vars. Check-mode diff reviewed before shared runs.
