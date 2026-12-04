# aibox v1 — Software implementation specification

> **Product documentation.** Moved from `spec/v1/` under issue #504. Where a
> feature specification under [`spec/<slug>/vN/`](../../../spec/) covers a topic,
> that specification is the contract and these chapters are non-normative
> background. Path changes: [specification layout migration](../../engineering/spec-layout-migration.md).

Version: **0.10, 2026-10-26**. Development line: `main`; v0 is maintained on `lts/v0`.

aibox combines native Dev Container artifacts with a Go operation core,
an MCP-first interface and a thin human CLI. Configuration is edited in files;
the application does not expose a configuration-mutation API.

The numbered chapters, schemas, feature ledger and roadmap define the
implementation contract. The [command disposition](command-disposition.md)
maps the v0 CLI to v1 operations and delegated workflows.

## Read in this order

1. [Product boundary and requirements](01-product.md)
2. [Configuration, persistence and migration](02-configuration.md)
3. [CLI, MCP and authority contracts](03-interfaces.md)
4. [Reuse assessment, target and dependency matrices](04-reuse-targets.md)
5. [Feature ledger and acceptance criteria](05-acceptance.md)
6. [Requirements trace and technical qualification](06-delivery.md)
7. [Go architecture and package boundaries](07-architecture.md)
8. [Native artifacts, Features and ownership](08-native-artifacts.md)
9. [Lifecycle algorithms and failure recovery](09-lifecycle.md)
10. [CLI, MCP, doctor and progressive guidance](10-interfaces-and-guidance.md)
11. [Workspace UX and full v0 parity](11-workspace-experience.md)
12. [Migration, named environments and persistence](12-migration-and-state.md)
13. [Security and trust boundary](13-security.md)
14. [Verification, target qualification and release](14-verification-and-release.md)
15. [Version-line documentation and prerelease publication](15-documentation.md)
16. [Layered CLI/MCP configuration and operational logging](16-configuration-and-logging.md)
17. [Secret and credential transfer into the Dev Container](17-secrets-and-credential-transfer.md)
18. [Executable operation, policy, recovery and quality contracts](18-operational-contracts.md)
19. [Configuration realization, installer and private-state rules](19-configuration-realization.md)
20. [Human and AI personas, user stories and solution paths](20-personas-and-user-stories.md)
21. [Engineering practice for the v1 implementation](21-engineering-practice.md)

The [roadmap](../../../roadmap.yaml) is the canonical phase graph: twenty-three
content-specific phases in six capability groups. Each phase links the
chapters governing its implementation;
[chapter 21](21-engineering-practice.md) applies to every phase from V1-05
without being listed. Display order follows the intended
implementation sequence, with dependencies pointing only backward; IDs remain
stable references. The roadmap tracks delivery separately from these target
requirements. `status: done` records integrated, validated, documented completion;
only release-backed work with published conformance evidence becomes `released`.
From V1-03,
the roadmap's `demos` map requires a feature-specific run of the Go executable
and an observable outcome for every phase. The executable and matching Hugo
walkthrough remain demonstrable after each integrated increment; V1-03 must
deliver the first safe read-only binary and stdio MCP tool with equivalent
inspection results. Every executable roadmap phase proves CLI/MCP parity for
its operations; V1-09 expands the guarded registry and client coverage.
Verified checkpoints may publish scoped alpha/beta releases before full v0
parity. V1-19 hardens the cross-line archive/navigation matrix rather than
postponing the first matching prerelease documentation.

The [phase ID crosswalk](phase-id-crosswalk.md) maps identifiers used before
this sequential renumbering to their current IDs.

Implementation evidence and remaining gaps belong in the
[development logbook](../../../dev-notes/README.md), not in the target contract.

### Detailed v0 evidence

Baseline: v0.35.0 release-line commit
`9061bf76d2a1f6ac3c7093d8c605bcc4de7eddf6`.

- [Configuration ledger](../../../ledger/v0-parity/configuration.md), [machine-readable rows](../../../ledger/v0-parity/configuration.json),
  [type/enum/alias declarations](../../../ledger/v0-parity/configuration-types.json),
  [default-function and Default-implementation evidence](../../../ledger/v0-parity/defaults.json),
  [closed aibox customization schema](../../../spec/workspace-customization/v1/schemas/customization.schema.json).
- [Tool/dependency ledger](../../../ledger/v0-parity/addons.md), [full recipe metadata](../../../ledger/v0-parity/addons.json).
- [Complete CLI declarations](../../../ledger/v0-parity/commands.json), [atomic action rows](../../../ledger/v0-parity/command-actions.json)
  and [argument rows](../../../ledger/v0-parity/command-arguments.json),
  including argument annotations, aliases and resource enums; pair with the
  command disposition table rather than assuming every flag survives.
- [Runtime asset census](../../../ledger/v0-parity/runtime-assets.json), [documentation coverage](../../../ledger/v0-parity/documentation.json),
  [environment identifier census](../../../ledger/v0-parity/environment.json), [counts](../../../ledger/v0-parity/census.json).
- [Base image build/entrypoint declarations](../../../ledger/v0-parity/base-build.json) retain
  package lists, tool pins and installation behavior outside the addon catalog.
- [Behavioral feature source map](feature-trace.md) links each F row to primary
  v0 implementation and its v1 implementation component.
- [Versioned operation result schema](../../../spec/operation-core/v1/schemas/operation-result.schema.json) is the
  shared CLI/MCP envelope; [request schema](../../../spec/operation-core/v1/schemas/operation-request.schema.json)
  closes common fields and operation-required selectors. Actual client checks
  and generated per-tool SDK conformance remain G04.
- [Process settings schema](../../../spec/settings-and-logging/v1/schemas/process-settings.schema.json) and
  [log event schema](../../../spec/settings-and-logging/v1/schemas/log-event.schema.json) define the separate bounded
  configuration and diagnostic contracts; chapter 16 fixes precedence,
  authority, sinks and failure handling.

The census is exhaustive for the declared source scopes and includes custom
deserializer exceptions described in chapter 2. It is not a claim that all
v0 behavior is inferred from declarations, that every environment identifier
is public, or that source inventory proves v1 behavior. The behavioral ledger supplies
the user-facing contract; unresolved mappings block the affected conversion.
Default implementations and validation logic remain authoritative in the
linked immutable source; migration tests must check effective values, not
merely parse the type inventory.

Reproduce the census from repository root (Git history containing the baseline
is required; no product runtime or credentials are needed):

```sh
node scripts/spec/inventory.mjs --check
node scripts/spec/contracts.mjs --check
node scripts/spec/render-devcontainer-examples.mjs --check
node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
```

Omit `--check` only when intentionally regenerating inventory evidence.
The Node/Python scripts are specification maintenance tooling, not an exception to
the Go product-language decision. They do not run hooks or container commands.

## Normative convention

`R-*` requirements and `AC-*` acceptance groups are normative contracts.
A ledger row inherits its referenced acceptance group and the all-features rule.
`candidate`, `unverified` and `blocked` are not support claims. Verify each
requirement against implemented behavior. Before replacing a later v0 release,
extend the ledger and parity tests to cover its changes.
