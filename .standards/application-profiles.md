# Application profiles for engineering standards

## Purpose and scope

Company standards describe outcomes that span several kinds of software. This
document defines applicability profiles so a CLI convention is not imposed on
a library, and a service requirement is not imposed on a documentation-only
repository. It also owns the repository settings file `standards.toml`, in
which a repository declares its profiles and the other choices the standards
leave open.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Repository settings

- **PRF-001** Every repository has a settings file `standards.toml` at its
  root. `python3 .standards/standards.py check` validates it against
  [`schemas/repository-settings-v1.schema.json`](schemas/repository-settings-v1.schema.json);
  an invalid file is a failing check.
- **PRF-002** `repository.profiles` lists every profile that applies, by the
  keys under [Profiles](#profiles); `repository.overlays` lists every active
  [conditional overlay](#conditional-overlays).
- **PRF-003** Facts that `standards.toml` cannot express are documented in
  the repository's engineering documentation: supported platforms,
  distribution surfaces, component boundaries, and stronger project-specific
  requirements.
- **PRF-004** Profile selection is reviewed when the product boundary or the
  distribution model changes.

The tables of `standards.toml` and the standards that own their meaning:

- `[repository]`: `profiles` and `overlays` (this standard); `languages`
  ([language guides](language-guides.md)); `exceptions`
  ([Exceptions](#exceptions)); `classification`
  ([data classification](secrets-data-and-cryptography.md#data-classification-retention-and-deletion),
  `SDC-010`).
- `[writing]`: [writing language](repository-documentation.md#writing-language).
- `[approval]`: [approval modes](git-branching-and-releases.md#approval-modes).
- `[architecture]` (optional): `modularization`, one of `none`, `minimal`
  (default), or `advanced`
  ([modularization levels](software-architecture-and-code-design.md#modularization-levels),
  `ARC-072`).
- `[libraries.<language>]` (optional): the library of the project for a topic, in
  place of the default of the guide ([language guides](language-guides.md#applying-a-guide),
  `LNG-016`).
- `[tickets]`: [ticket system](product-roadmap-and-development-evidence.md#tickets).
- `[design]` (optional): `file`, the path of the product design file
  (default `DESIGN.md`), `brand`, the brand release it follows, and
  `touch_target`
  ([product design file](user-interface-design.md#product-design-file),
  `UID-010`, `UID-011`).
- `[agents]`: models and AI services
  ([agent inventory](agent-building.md#agent-inventory)); `service_data_class`,
  the highest data class of each AI service
  ([data sent to AI services](secrets-data-and-cryptography.md#data-sent-to-ai-services));
  `parallel_agents`, `review_rounds`, and `repair_attempts`
  ([execution budget](agent-execution-budget.md)).
- `[security]` (optional): `fix_days`, the deadlines for known
  vulnerabilities ([software supply chain](software-supply-chain.md)).
- `[operations]` (optional): `restore_test_months`
  ([runbook](operations-and-deployment.md#runbook)).
- `[adherence]` (optional): `record`, whether agents name used skills and broken rules in
  the messages of merges ([records of use](agent-use.md#records-of-use), `AUS-043`).

Example (informative):

```toml
schema = 1

[repository]
profiles = ["cli", "library"]
languages = ["python", "shell"]

[writing]
language = "en"

[approval]
mode = "owner"

[agents]
models = { default = "<model-id>", review = "<model-id>" }
```

### Layered settings

Some values of the rules are settings: the standards give a default, and a
repository may choose another value. The file `settings.toml` of the bundle
lists them, each with its owning rule, its default, and its policy.

- **PRF-039** The value in force comes from the first of these layers that
  has one: the repository's `standards.toml`; the default of a declared
  profile or overlay; the company default. Where two declared profiles give
  different defaults, the stricter one applies.
- **PRF-040** A setting with the policy `stricter-only` MUST NOT be weaker
  than its default unless the repository has an exception (`PRF-005`) to the
  rule that owns the setting. Without one the default stays in force and the
  check fails. A setting with the policy `free` needs no exception.
- **PRF-041** An agent that needs such a value asks for the value in force
  instead of taking the number from the text of a rule:
  `python3 .standards/standards.py config <key>`. Without a key the command
  lists all settings; `--explain` adds origin, rule, and policy; `--json`
  prints the same for programs. Generated skills and the `AGENTS.md` block
  name each number that differs from the company default, so `sync` runs
  after such a change.
- **PRF-042** A value of a rule becomes a setting only when one rule owns it,
  repositories have a reason to differ, and no other file of the repository
  already holds it. The function-length limit stays in the linter
  configuration (`ARC-024`), and the age limit of the model choice in
  `models.toml` (`MRT-015`).

Example (informative): a repository with a small usage limit and a public
service.

```toml
[agents]
parallel_agents = 2

[security]
fix_days = { critical = 3, high = 14 }
```

### Exceptions

- **PRF-005** A repository never ignores an applicable rule silently. Each
  deviation is an entry in `repository.exceptions` that names one rule ID,
  the reason, the person who approved it (`approved_by`), and an expiry date
  (`expires`).
- **PRF-006** An exception is reviewed like code and approved by a person.
  An agent MAY propose an exception; it never approves one.
- **PRF-007** An expired exception no longer applies: the rule applies again
  until a renewed exception is reviewed and approved.
- **PRF-036** This standard owns the difference between the two ways a rule
  is not met:
  - **Not applicable:** the rule's condition does not hold, for example a
    profile the repository does not declare or data a specification does not
    handle. The reason is stated where the affected artifact lives (the
    specification, the verification checks, the conformance record). It
    needs no approval.
  - **Exception:** the rule applies and is not met. It needs an entry under
    `PRF-005` to `PRF-007`. A finding's `accepted` disposition (`SEC-023`)
    and a quarantined test (`VER-034`) are time-boxed exceptions recorded
    with the finding or the test, with the same approval and expiry.

## Baseline for every profile

**PRF-008** Every profile applies the
[application security](application-security.md),
[secrets, data, and cryptography](secrets-data-and-cryptography.md), and
[software supply chain](software-supply-chain.md) standards.

The guide of every language in `repository.languages` applies whatever the
profile (`LNG-007`).

## Profiles

### CLI application (`cli`)

**PRF-009** Applies configuration precedence, stdout/stderr separation,
terminal and machine rendering, exit codes, signal handling, cross-platform
distribution, and black-box command tests. Command grammar follows the
[command-line interface design standard](command-line-interface-design.md)
(*Unix Philosophy* and one recorded style).

### Service or worker (`service`)

**PRF-010** Applies API/protocol compatibility, structured logs, correlation
and tracing, health and readiness, cancellation, graceful shutdown,
deployment configuration, data retention, service-level integration tests,
and the [operations and deployment standard](operations-and-deployment.md).
Follows *Twelve-Factor App* (see
[Twelve-Factor alignment](#twelve-factor-alignment)).

### User-interface application (`ui`)

**PRF-011** Applies accessible interaction, local and remote state
boundaries, privacy, error recovery, visual regression where valuable, API
compatibility, user-journey tests, and the
[user-interface design standard](user-interface-design.md). CLI-only stream
and exit-code rules do not apply unless the project also ships a CLI.

### MCP server (`mcp-server`)

**PRF-012** Applies
[Building an MCP server](agent-native-product-interfaces.md#building-an-mcp-server)
to every MCP server,
[AI-agent accessibility](ai-agent-accessibility-and-generative-discovery.md)
for read-only resource servers, and the rest of
[agent-native product interfaces](agent-native-product-interfaces.md) for
consequential tools. A local stdio server follows the CLI stream rules; a
remote server also follows the Service or worker profile, including
[operations and deployment](operations-and-deployment.md).

### AI agent (`agent`)

**PRF-013** Applies to an agent the company builds or configures: a product
agent, a sub-agent definition, a skill, or repository agent instructions.
Follows the [agent building standard](agent-building.md).

### Library or SDK (`library`)

**PRF-014** Applies API compatibility, dependency discipline, supported
runtime versions, examples as contracts, unit/property tests, and package
publication. It normally delegates logging and configuration policy to the
host application.

### Schema, protocol, or process package (`schema-package`)

**PRF-015** Applies independent contract versioning, metaschema validation,
positive and negative fixtures, compatibility and migration,
generated-reference drift, and consumer conformance tests.

### Infrastructure or template product (`infrastructure`)

**PRF-016** Applies declarative-contract validation, provider/tool
compatibility, credential isolation, plan/review/rollback or teardown
evidence, disposable end-to-end acceptance, and cost/cleanup controls. A
product that deploys instances also applies the
[operations and deployment standard](operations-and-deployment.md).

### Documentation or website (`documentation`)

**PRF-017** Applies local reproducible builds, links, accessibility,
generated-content drift, public metadata, content/release consistency, and
the [user-interface design standard](user-interface-design.md). Runtime
configuration and application logging rules are normally not applicable.

## Twelve-Factor alignment

**PRF-018** Services, workers, and remote MCP servers follow *Twelve-Factor
App*. Other profiles follow it where a factor is meaningful. The company
deviations are exactly those in the table; a repository records any further
deviation as an exception to the factor's rule ID.

| ID | Factor | Company position |
|---|---|---|
| **PRF-019** | I Codebase | Followed: one repository per product; supported versions are `lts/*` branches ([branching](git-branching-and-releases.md)). |
| **PRF-020** | II Dependencies | Followed: declared, with applications pinned by lockfile and libraries declaring ranges ([software supply chain](software-supply-chain.md#dependency-policy), `SSC-003`). |
| **PRF-021** | III Config | **Deviation for CLIs:** layered files (system, user, project) plus environment and flags under the [configuration standard](application-configuration.md). Services and workers are environment-first. |
| **PRF-022** | IV Backing services | Followed by services, workers, and MCP servers that use them. |
| **PRF-023** | V Build, release, run | **Deviation:** no CI (`VER-002`); the release is local and human-controlled. Stages stay separate: an immutable validated candidate, then bounded publication ([host-phase execution](human-controlled-host-phase-execution.md)). |
| **PRF-024** | VI Processes | Followed by services, workers, and MCP servers. CLIs keep state only in documented state locations. |
| **PRF-025** | VII Port binding | Followed by services and remote MCP servers. |
| **PRF-026** | VIII Concurrency | Followed by services and workers. |
| **PRF-027** | IX Disposability | Followed by services, workers, and MCP servers; for CLIs it means signal handling and cancellation. |
| **PRF-028** | X Dev/prod parity | **Deviation:** development containers are not the runtime. Host-only properties are proven on real hosts (host-gated release overlay). |
| **PRF-029** | XI Logs | Followed by services and workers. **Deviation for CLIs:** logs go to stderr, and file sinks are allowed. **Addition:** evidence is a separate channel ([output, logging, and evidence](application-output-logging-and-evidence.md)). |
| **PRF-030** | XII Admin processes | Followed by services: one-off commands use the same build and configuration. A CLI is its own admin surface. |

**PRF-031** Libraries and SDKs delegate factors III to XII to their host
application. Documentation and websites apply no runtime factor.

## Conditional overlays

### Host-gated release (`host-gated-release`)

**PRF-032** Applies when native-host, container-engine, signing, or
publication authority is intentionally unavailable in the development
environment. It activates the
[human-controlled host-phase execution standard](human-controlled-host-phase-execution.md),
including the portable producer/verifier handover, lifecycle separation,
schema-versioned validation manifest, credential-free validation, bounded
publisher, capability adapters, and conformance cases.

**PRF-033** The overlay is selected because of authority and trust
boundaries, not because of implementation language or a particular container
product. Projects record the host-only properties being proven and any
reviewed non-applicable cases (`PRF-036`).

### Real-time simulation (`realtime`)

**PRF-037** Applies when the product advances its state in a frame or tick
loop under a time budget: games, simulations, and interactive
visualizations with a simulation step. It activates the
[real-time simulation standard](realtime-simulation.md). It combines with
the profiles of each part, for example `ui` for a game client, `service`
for a game server, and `library` for an engine.

**PRF-038** The overlay is selected because of the loop and its time
budget, not because of an engine or a language. A part without a
simulation step, such as an account service or an asset tool, does not
apply it (`PRF-035`).

## Composite products

- **PRF-034** A product MAY declare several profiles. Requirements combine;
  one profile does not weaken another.
- **PRF-035** The repository documents component boundaries so reviewers can
  identify which profile governs each artifact.

## Agent briefing

> Read `standards.toml` (schema-validated); ask `standards.py config <key>` for a
> value in force. Weaker than a `stricter-only` default needs an exception.
> Select standards by product behavior, not language; combine every declared
> profile. Deviations are exceptions with rule ID, reason, approving person, and
> expiry. Security, secrets, and supply chain apply to every profile; services,
> remote MCP servers, and deployed infrastructure add operations. *Twelve-Factor App* with listed deviations.
