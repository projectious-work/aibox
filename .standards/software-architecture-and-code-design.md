# Software architecture and code design standard

## Purpose and scope

This standard defines the default structure of projectious.work software:
how boundaries, modules, and code are shaped, how a running unit holds
state and passes work, when code is optimized, and how architecture is
documented. It applies to applications with domain logic and external
integrations — CLIs, services, workers, and MCP servers. Libraries apply the
inner rules and leave composition to their host. Language-specific tools and
rules live in the [language guides](language-guides.md).

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Principles

- The core does not know its delivery mechanism or infrastructure
  (`ARC-007`, `ARC-008`).
- **ARC-002** Each architectural frame has one job; frames are not mixed into
  vague hybrids.
- **ARC-003** Module boundaries are as deliberate as service boundaries.
- **ARC-004** Architecture documentation records what a reader cannot recover
  from the code, especially decisions and their reasons.
- **ARC-005** The simplest design that meets the specification wins (*KISS
  Principle*); nothing is built for a need the specification does not state
  (*YAGNI (You Aren't Gonna Need It)*).
- **ARC-081** Before new code is written, its author SHOULD read the code that the
  change touches and take the first of these that fully solves the task:
  1. no code, because the specification does not ask for it;
  2. what the repository already has, used the way the code around it does;
  3. the standard library or a feature of the platform;
  4. a dependency that is already installed; and
  5. the least new code that works.

  A new dependency follows `SSC-001` and `SSC-032`. Input validation, error handling,
  security, accessibility, and tests are part of the task and are never left out to
  save code.

- **ARC-091** A change SHOULD remove what it makes unused: functions, parameters, settings,
  imports, dependencies, and the tests and documents that only served them. Before that,
  its author searches for uses by name, also in templates, configuration, and other
  languages, because a tool does not see every call.
  - What is part of a public interface is deprecated and removed as its contract says.
  - What was unused before the change is named in the pull request, not removed
    (`WRK-003`).

## Boundaries: Hexagonal Architecture

*Hexagonal Architecture* governs the system boundary:

- **ARC-006** Domain and application form the core. Public functionality
  lives there.
- **ARC-007** The core defines ports (interfaces) for everything external: CLI
  and MCP entry points, filesystems, processes, container engines, Git,
  network services, model providers, clocks, and randomness.
- **ARC-008** Adapters implement ports. Dependencies point inward only; the
  core never imports an adapter.
- **ARC-009** A composition root at the edge (the program's `main`, server
  bootstrap, or test harness) wires adapters to ports.

## Inside the core: Clean Architecture

**ARC-010** *Clean Architecture* governs the inside of the core.

## Modules

- **ARC-011** Cut the core along bounded contexts (*Domain-Driven Design
  according to Evans*, tactical patterns). Use one Ubiquitous Language: the
  same terms in specification, code, tests, CLI output, and documentation.
- **ARC-012** Code never crosses a bounded context: one context does not use
  another context's entities, terms, or storage. Contexts meet only at an
  explicit module API that translates between their languages.
- **ARC-013** Modules are *Deep Modules*: a small interface over substantial
  behavior. Do not split code into shallow pass-through layers.
- **ARC-014** Module boundaries follow ownership, because the structure will
  mirror the owning teams (*Conway's Law*): one owner per module. A
  repository holds one concern.
- **ARC-015** Modules are feature-centric and own their data and state. They
  communicate only through explicit module APIs and never reach into another
  module's internal types, tables, or files.
- **ARC-016** Module and package dependencies are acyclic.
- **ARC-017** Code follows *DRY (Don't Repeat Yourself)*, including its
  Rule of Three.

## Modularization levels

- **ARC-072** A repository sets one level as `architecture.modularization` in
  `standards.toml`. Changing it is an architecture decision (`ARC-048`).

  | Level | Rules that apply | For |
  |---|---|---|
  | `none` | `ARC-006` to `ARC-016` and their checks in `ARC-070` do not apply | scripts, documentation, prototypes |
  | `minimal` (default) | `ARC-006` to `ARC-016`, `ARC-070` | applications and libraries |
  | `advanced` | as `minimal`, plus the module tree: `ARC-073` to `ARC-078` | large codebases whose boundaries must hold, or several teams or agents at work in parallel |

  `advanced` is not free. In a pilot on a tool of 3,600 lines, agents were as
  correct with the tree as without it and used 7% more tokens, 20% on a
  change that crossed modules. Larger codebases are not measured yet.

### The module tree (level `advanced`)

The tree shows who owns what. Dependencies are a second, restricted graph on
top of it.

- **ARC-073** Modules form a tree. Each module hides one decision that can
  change on its own. Code outside a module uses only the module's public API;
  its submodules are private to it and lie inside its path.
- **ARC-074** A module uses its siblings and the siblings of its ancestors. It
  does not use its own parent, and at no level do siblings depend on each
  other in a cycle.
- **ARC-075** Shared code lives at the lowest common parent of its users.
  Code that everything needs goes into one small foundation module.
- **ARC-076** A module is not split further when a part would not change
  independently, when its interface would be nearly as complex as its content
  (`ARC-013`), when it cannot be tested through its own API, or when it needs
  its parent's internals.
- **ARC-077** The tree is declared in the module map `modules.toml` in the
  repository root: for each module its `id` (`parent/name`), `path`, what it
  `owns`, the files of its public `api`, and the modules it `uses`. The map
  MAY stop at any depth. It changes in the same pull request as the code.
  `boundary_check` names the command that compares the code with the tree;
  that command is a fitness function in the local fast gate (`ARC-070`).
  `standards.py check` validates the map itself.
- **ARC-078** Agents read the map first, then only the modules the task
  touches and the public APIs these use. A `feature` specification names the
  modules it changes. A change that crosses many modules is a reason to review
  the cut, not a prohibition.

Example (informative):

```toml
schema = 1
boundary_check = "lint-imports"

[[module]]
id = "billing"
path = "src/billing"
owns = "How an order becomes an invoice"
api = ["src/billing/__init__.py"]
uses = ["foundation"]

[[module]]
id = "billing/tax"
path = "src/billing/tax"
owns = "Tax rules per country"
api = ["src/billing/tax/__init__.py"]
uses = ["foundation"]

[[module]]
id = "foundation"
path = "src/foundation"
owns = "Money and dates"
api = ["src/foundation/__init__.py"]
```

Tools for the boundary check: import-linter or Tach (Python),
dependency-cruiser (TypeScript), `internal/` directories or arch-go (Go),
crate boundaries and `pub(in path)` (Rust), ArchUnit (Java).

## Code conventions

- **ARC-019** The repository's formatter and linter configuration is
  authoritative (`LNG-008`). Code that does not pass them is not finished. A repository
  without a linter configuration enforces the language's standard formatter
  and static checks (for example `gofmt` and `go vet`) in its verification
  scripts; adopting a linter commits its configuration and names the tool in
  the `architecture` specification, or in the `concept` specification where
  the product has no `architecture` specification.
- **ARC-020** Clean-code rules are enforced by the language's linter, not by
  prose in review comments or agent instructions. A recurring review finding
  becomes a deterministic check (`ABL-025`).
- **ARC-021** Language idioms and tools follow the
  [language guide](language-guides.md) of each language the repository
  declares, for example *Effective Go* for Go, *Effective Python* for Python,
  and the Rust API Guidelines for Rust; configuration wins over the idiom
  source (`LNG-008`).
- **ARC-022** *SOLID Principles* apply at type and module level; code aims at
  the *CUPID Properties*.
- **ARC-023** Functions keep a *Single Level of Abstraction Principle*: a use
  case reads as calls to ports and domain operations; details move into named
  functions.
- **ARC-024** The function-length limit is set in the linter configuration,
  not in prose. It is generous enough for a reasonably large function that
  reads as one step (the language guide gives the starting value); a function
  above it is split or carries a reviewed lint suppression (`LNG-012`).
- **ARC-025** Name a recurring structure by its *GoF Design Patterns* name (an
  adapter is an Adapter). Introduce a pattern only when it removes a present
  problem.
- **ARC-026** Core operations state preconditions, postconditions, and
  invariants (*Design by Contract*); a violation inside the core is a
  programming error and fails fast. Adapters validate everything that crosses
  a trust boundary (*Defensive Programming according to McConnell*) and never
  pass unchecked input inward; input-safety rules are in the
  [application security standard](application-security.md).
- **ARC-027** An error is never swallowed. Code handles it, wraps it with
  context and propagates it, or propagates it unchanged. An empty catch block,
  a discarded error value, or a log-and-continue without a decision is a
  defect; the language guide names the lint rule that finds it.

## Code as agent input

The codebase is the main input of the agents that change it: they copy what
they see. Rules for agent instructions are in the
[agent-building standard](agent-building.md).

- **ARC-028** A construct that needs nuance to use safely is banned by a lint
  rule everywhere outside the layer that needs it. Example: React `useEffect`
  is banned in product code and allowed only inside a framework layer that
  wraps it.
- **ARC-029** Fix the root cause. Workarounds, hacks defended by comments, and
  deprecated patterns are not left in place; a deprecated pattern is migrated
  or tracked in a ticket with a lint rule that blocks new uses.

## Comments and documentation in code

- **ARC-030** Comments are written in the repository's comment language:
  `writing.surfaces.comments` in `standards.toml`, defaulting to
  `writing.language`, which defaults to English. Code identifiers follow
  `RDO-008`.
- **ARC-031** A comment explains why, not what; it is short. Code that needs a
  comment to say what it does is renamed or restructured first.
- **ARC-032** A comment is updated in the same change as the code it
  describes; a stale comment is a defect.
- **ARC-033** Commented-out code is not committed; version control keeps old
  code.
- **ARC-034** Every `TODO` and `FIXME` names its ticket, for example
  `TODO(#123): ...`; one without a ticket is not merged.
- **ARC-035** Every public element (exported function, type, constant,
  module, command) has a doc comment in the language's format, checked by the
  language's tools as the language guide names them.
- **ARC-036** Every package or module has an overview: a package doc comment,
  module docstring, or a short overview file where the language has no
  comment form.
- **ARC-037** Scripts and CLI programs explain themselves: a header comment
  states purpose and usage, and `--help` follows the
  [command-line interface standard](command-line-interface-design.md#baseline-for-every-style).

## Feature flags and debug code

- **ARC-038** In deployed services and user-interface applications, a new
  user-visible feature ships behind a release flag until it is released.
  Other profiles MAY use release flags.
- **ARC-039** Every flag is listed in a committed flag registry, the file
  `flags.toml` in the repository root, as one `[[flag]]` table with these
  fields: `name`; `kind` (`release`, `operational`, or `experiment`); `owner`
  (a team or role); `created` (date); `remove-by` (date, required for
  `release` and `experiment`); and optionally `default` (`on` or `off`,
  `ARC-079`). Dates are quoted. A flag absent from the registry is not read by
  code.
- **ARC-079** A `release` or `experiment` flag is off in production until it is
  switched on deliberately. A flag whose value is missing, unknown, or
  unreadable takes its default, and the application logs that it did so. The
  default is off for these two kinds; an `operational` flag states in
  `default` which state is the safe one, because for a kill switch off can be
  the dangerous one.
- **ARC-040** Tests cover the flagged behavior in both flag states.
- **ARC-041** A release flag and the code path it disables are removed after
  the feature is released, no later than its `remove-by` date.
  `standards.py check` reports an incomplete or duplicate entry as an error
  and an overdue flag as a warning. It reads only the registry: that code
  reads no unlisted flag, and that the old code path is gone, stays with the
  repository's own tools and review.
- **ARC-042** Debug code is guarded by a flag, a build tag, or a
  preprocessor macro, and is absent or disabled in production builds.
- **ARC-043** Unfinished functionality follows the
  [implementation-integrity rules](software-verification-and-release-engineering.md#implementation-integrity)
  of the verification standard; a flag does not license a fake result.

Example of a registry (informative):

```toml
schema = 1

[[flag]]
name = "new-checkout"
kind = "release"
owner = "payments team"
created = "2026-11-02"
remove-by = "2027-02-01"

[[flag]]
name = "fraud-check"
kind = "operational"
owner = "payments team"
created = "2026-11-02"
default = "on"
```

## Testing consequences

**ARC-044** The core is tested through its ports with in-memory fakes;
adapters receive their own integration tests against the real dependency. The
test style follows the
[software verification standard](software-verification-and-release-engineering.md)
(*TDD, Chicago School*).

## Architecture documentation

- **ARC-045** The architecture contract is a frozen `architecture`
  specification as defined in the
  [specification standard](specification-layout-and-lifecycle.md#specification-kinds).
  The following structure rules apply to that specification's content.
- **ARC-046** Structure per *arc42 Architecture Documentation*. Fill only
  sections that carry information; at minimum context and scope (§3),
  building blocks (§5), crosscutting concepts (§8), architecture decisions
  (§9), and risks and technical debt (§11). The sections of `SPL-058` hold
  their part of it under the names given there, with or without the number
  (`## 11. Risks`). Quality goals and requirements,
  where documented, use the *ISO/IEC 25010* characteristics.
- **ARC-047** Diagrams per *C4-Diagrams*: context and container views for
  every product, component views where a container's structure is not
  obvious.
- **ARC-048** Architecture decisions are recorded as *ADR according to
  Nygard* at `docs/adrs/NNNN-<slug>.md`, where `NNNN` is a four-digit
  sequence number that is never reused.
  Superseded decisions are marked with the superseding ADR, never deleted.
- **ARC-049** A decision about technology or technique compares the options
  with the current *SOTA (State-of-the-Art)* and dates that comparison.
- **ARC-050** Before removing a boundary, check, or rule whose purpose is
  unclear, find the reason it exists (*Chesterton's Fence*), usually in an
  ADR. `REF-005` applies it to refactoring.
- **ARC-069** The `architecture` specification ranks the top three quality
  goals of the product, each as an *ISO/IEC 25010* characteristic with a
  *Quality Attribute Scenario*. A `feature` specification that adds or
  removes a deployable unit restates them or names what changed. The
  system's architecture style is decided from them under the
  [architecture style decisions standard](architecture-style-decisions.md).
- **ARC-070** Structural rules that a tool can check are fitness functions
  in the local fast gate (`VER-017`): inward dependencies (`ARC-008`),
  bounded contexts and module boundaries (`ARC-012`, `ARC-015`), acyclic
  dependencies (`ARC-016`), and the composition root (`ARC-060`). They are
  checks of the repository's own, built as in `VER-055` and after, or
  tools such as import-linter, dependency-cruiser, ArchUnit, or arch-go. The
  `architecture` specification names them.
- **ARC-071** Every ADR has a Governance section that says how compliance
  with the decision is checked: by a fitness function (`ARC-070`) where one
  can check it, otherwise by a named review step.

## Diagrams

Diagrams make a structure or a flow checkable. These rules apply to every
diagram in a specification, in `docs/`, and in pull-request evidence
(`VER-014`); `ARC-047` names the views an architecture needs.

- **ARC-051** A diagram is code: a text source in the repository, reviewed
  in the diff. Mermaid is the default because the hosts render it.
  Structurizr DSL MAY be used where one *C4-Diagrams* model must yield
  several views; another notation needs an ADR. Inside
  `docs/specs/` a diagram is a drawing (`ARC-080`) instead. A rendered image is
  committed only where a surface cannot render the source, for example an
  SVG in a README, and is regenerated with its source.
- **ARC-052** A diagram answers one question with the view made for it:
  C4 context, container, or component for structure; a sequence diagram for
  a flow across containers; a deployment diagram for runtime placement; a
  state diagram for a lifecycle; an entity-relationship diagram for
  persisted data; a flow view, a flowchart of steps and decisions, for how
  something proceeds; a network view for zones, hosts or services, and for
  each connection its direction, protocol, and port, and whether it crosses
  a trust boundary. One diagram does not mix views.
- **ARC-053** A diagram has a title, states its scope and level of
  abstraction, and has a legend for notation that is not obvious. Element
  names come from the Ubiquitous Language (`ARC-011`), the interface
  catalog, and the code.
- **ARC-054** An arrow states who initiates it and the action, and where it
  matters the protocol, the direction, and whether the call is
  asynchronous. A condition or gate is written on the arrow it affects, and
  an optional path names the condition that enables it.
- **ARC-055** Every key element cites its source: a requirement ID, or a
  file and line range at a pinned revision. An arrow is cited on the element
  that owns it. An unresolved point is written beside the claim; a label or
  configuration value never becomes a component nobody observed; configured,
  injected, stubbed, and durable components are told apart. In a drawing of a
  specification, the sources stand in the field `source`.
- **ARC-056** A diagram has a text alternative that states what it shows,
  carries no meaning by colour alone, and is legible in light and dark
  themes.
- **ARC-057** A diagram changes in the same change as the structure it
  shows. Review checks it against its sources (`ARC-055`).
- **ARC-058** An agent MAY check a diagram by rendering it locally without
  network access. Rendering is never required; the report states whether
  anyone looked at the rendered result.

### Drawings in specifications

**ARC-080** A diagram of a specification is a TOML file in `diagrams/` of the version. The
tool draws it, so nobody commits a picture. For every kind except `sequence`:

```toml
[[node]]
id = "customer"          # [a-z][a-z0-9-]*
name = "Customer"        # two lines of 18 characters
type = "person"          # optional, 22 characters
text = "asks for money"  # optional, four lines of 22 characters
column = 0               # 0 to 4
row = 0                  # 0 to 7
height = 1               # optional, rows the box takes
role = "person"          # optional: person, main, outside, decision
new = true               # optional, what the version adds
source = "PAY-012"       # optional, not shown

[[link]]                 # one per pair of boxes
from = "customer"
to = "shop"
text = "asks"            # up to 40 characters; four lines of 14, or two of 22 when vertical
both = false             # optional, an arrow at both ends; also new and source

[[zone]]                 # optional, a frame around cells
name = "Private network"
columns = [1, 2]
rows = [0, 1]
trust_boundary = true
```

- A link of the kind `network` also has `protocol`, `port`, `sign_in`, and `data`.
- A `sequence` has two to six `[[participant]]` (`id`, `name`, `type`, `role`, `new`,
  `source`) from left to right, and `[[message]]` (`from`, `to`, `text` up to 60
  characters, `reply`, `new`, `source`) from top to bottom.
- A drawing has at most 12 boxes, 4 zones, and 20 links or messages. A larger one is split.
- Boxes that are linked stand side by side or one below the other. A line runs straight in
  a row or a column that both boxes share; otherwise along the middle row of `from`, then
  up or down beside the column of `to`. A line through another box, two texts in one
  place, two lines on one piece, or a text without room is an error. A box with several
  lines on one side gets a `height` of as many rows.
- Up to three columns, or four participants, fit on the page without scrolling.

### Procedure

**ARC-059** Drawing or updating a diagram follows these steps:

1. **Question**: write the question the diagram answers and who reads it;
   choose the view (`ARC-052`).
2. **Sources**: collect the specification requirements and the code that
   hold the answer, and pin the revision.
3. **Draw**: write the source; name, label, and cite each element and arrow
   (`ARC-053` to `ARC-055`). Stop when every responsibility asked for is
   covered by a source, not at a number of boxes.
4. **Check**: check every element and arrow against its source. Read the
   diagram back: answer the question from the diagram alone, with a fresh
   reviewer where possible.
5. **Finish**: add the title, legend, and text alternative (`ARC-056`).
   Place the source in the draft specification's `diagrams/` or under
   `docs/`. Report the level of abstraction, what was left out, missing
   evidence, and whether the rendering was looked at (`ARC-058`).

## Runtime structure

How a running unit holds its state and passes work between its parts. The
rules draw on Robert Nystrom's
[Game Programming Patterns](https://gameprogrammingpatterns.com/), whose
lessons are not specific to games. Games and simulations with a frame or
tick loop also apply the
[real-time simulation standard](realtime-simulation.md) (`PRF-037`).

- **ARC-060** Code receives its dependencies explicitly, as constructor or
  function parameters wired by the composition root (`ARC-009`). Outside the
  composition root, code does not reach a collaborator through global
  mutable state, a *GoF-Singleton Pattern* instance, or a service locator.
  Where a framework imposes a global, one adapter wraps it (`ARC-028`).
  Constants and a logger configured once at start-up are not global mutable
  state.
- **ARC-061** A lifecycle with more than two states, or with states that
  forbid some operations, is an explicit *Finite State Machine*: its states,
  allowed transitions, and triggering events are defined in one place, and
  an illegal transition fails instead of being ignored. Several booleans
  that together encode one state are replaced by that machine. Nested or
  parallel states use a statechart. The state diagram (`ARC-052`) shows that
  definition, and `VER-012` covers its tests.
- **ARC-062** Every queue, channel, buffer, and event bus states its
  capacity, its ordering guarantee, what happens when it is full (block,
  reject, or drop and count), and what happens when a handler fails (retry
  with a limit, dead-letter, or stop). An unbounded queue needs its reason in
  the `architecture` specification.
- **ARC-063** Every *GoF-Observer Pattern* subscription has an owner that
  ends it, so no listener outlives its use: it is released when the subject
  or the listener ends, or held weakly. Notification is synchronous unless
  the subject documents otherwise, so a listener with slow or blocking work
  hands it to a queue (`ARC-062`).
- **ARC-064** In a product that offers undo, redo, replay, or an action
  history, each user action that changes state is a *GoF-Command Pattern*
  object. A command has an inverse, or is marked as not undoable, and the
  interface says so before it runs.
- **ARC-065** Code whose results must reproduce (replays, simulations,
  saved-state loading, golden tests) takes time, randomness with its seed,
  and iteration order from ports or explicit inputs (`ARC-007`). It never
  reads the wall clock, an unseeded generator, or the order of an unordered
  collection. Identical floating-point results across platforms are promised
  only where the specification says so. Tests follow `VER-011`.

## Performance

- **ARC-066** An optimization that makes code harder to change (a cache, an
  object pool, a spatial index, a data-layout change, hand-written
  concurrency) is made only against a measurement on representative data,
  recorded in the change's evidence (`VER-014`): numbers before and after,
  the tool, and the environment. Without a measured problem, the simpler
  design stays (`ARC-005`). Object pools in runtimes with a generational
  garbage collector are measured with special care, because they often make
  things slower. [Finding bottlenecks](#finding-bottlenecks) says how to
  measure.
- **ARC-067** Every cache names its key, the events that invalidate an
  entry, and the code that owns the invalidation. A cache that can serve
  stale data states the staleness its users accept. Build and package
  caches follow `SSC-021`.
- **ARC-068** A performance target is written as a *Quality Attribute
  Scenario* of the *ISO/IEC 25010* characteristic performance efficiency,
  with its load and environment, and is checked by a benchmark or test that
  the change-risk gate selects (`VER-018`).

## Finding bottlenecks

`ARC-066` says when an optimization is allowed and `ARC-068` how a target is written. The
profiler of each language is in its guide under `## Profiling`
([language guides](language-guides.md)).

- **ARC-082** A bottleneck is named only from a measurement of the running program that
  covers waiting as well as processor time. Reading the code gives a guess (`EVD-007`),
  which the measurement confirms or refutes.
- **ARC-083** A profiler can need rights that the account does not have, for example to
  attach to a running process or to read the counters of the kernel. An agent MUST NOT
  change such a setting of the host, or profile a production system, without the approval
  of a person. It starts the program under the profiler instead, or uses a tool that needs
  no extra rights.

## Retired rules

- ARC-001: retired in v3.0.0; see `ARC-007`, `ARC-008`
- ARC-018: retired in v3.0.0; the Rule of Three is part of *DRY (Don't
  Repeat Yourself)*; see `ARC-017`
- ARC-084: retired in v5.4.0, no benefit measured; see `ARC-082`
- ARC-085: retired in v5.4.0, no benefit measured; see `ARC-082`
- ARC-086: retired in v5.4.0, no benefit measured; see `ARC-082`
- ARC-087: retired in v5.4.0, no benefit measured; see `ARC-082`
- ARC-088: retired in v5.4.0, no benefit measured; see `ARC-082`
- ARC-089: retired in v5.4.0, no benefit measured; see `ARC-082`
- ARC-090: retired in v5.4.0, no benefit measured; see `ARC-082`

## Agent briefing

> Ports in the core, adapters at the edge, dependencies inward and explicit (*Hexagonal
> Architecture*); *Deep Modules* per bounded context; *KISS Principle*. Before new code, use what
> the repository, platform, or dependencies have (`ARC-081`); remove what your change makes unused.
> At level `advanced`, read `modules.toml` first, use only public APIs. Never swallow errors; fix
> root causes. State machines, bounded queues; measure before optimizing. Comments say why; public elements
> documented; release flags off; ADRs in `docs/adrs/`.
