# Security Policy

## Supported versions

Two lines of aibox exist.

| Line | Release state | Security fixes |
| --- | --- | --- |
| v1 (Go, `main`) | In development, not released | Fixed on `main`; no release to patch yet |
| v0 (Rust), latest release | Released | Yes |
| v0, older releases | Released | No |

Upgrade to the latest release, or update your checkout of `main`, before
reporting a problem that may already be fixed. Compatibility of v0 with the
pinned processkit version is documented in the
[compatibility matrix](https://projectious-work.github.io/aibox/docs/reference/compatibility).

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability or exposed secret.
Use GitHub's private vulnerability reporting form:

https://github.com/projectious-work/aibox/security/advisories/new

Include the affected version or commit, operating system and container
runtime, the steps to reproduce, the impact, and any suggested mitigation.
Remove live tokens, private keys, personal data and customer data from reports
and attachments.

The maintainers acknowledge a complete report within seven calendar days,
triage severity and affected versions, and coordinate disclosure after a fix is
available. Response and release timing depend on severity and reproducibility.

Findings of `aibox doctor` are diagnostics of your own setup. They are not a
channel for disclosing a vulnerability.

## Scope

For v1, reports may cover the `aibox` executable (command line and MCP
server), the `aibox-harness` helper, the operator policy and its approvals,
the definitions, Features, Templates and images that the project ships, and
the handling of secrets and credentials by any of them.

For v0, reports may cover the Rust CLI, generated devcontainer configuration,
release binaries, published images, addon installers and aibox-owned
credential or isolation behavior.

Processkit-owned skills and checks are reported to the
[processkit repository](https://github.com/projectious-work/processkit/security).

The authority model, the claims and the limits of v1 are on the
[security page](docs-site/content/docs/security.md).
