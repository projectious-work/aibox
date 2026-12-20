# Architecture style decisions standard

## Purpose and scope

This standard governs how a system is split into deployable units: which
architecture style it uses (layered or modular monolith, pipeline,
microkernel, service-based, event-driven, microservices, service-oriented,
space-based, simulation core), how that choice is decided against an advisory complexity
budget, when it is revised, and how an existing system is reviewed against
it. The inside of each unit (ports and adapters, *Clean Architecture*,
modules, runtime structure) stays with the
[architecture standard](software-architecture-and-code-design.md), which
also owns ADRs (`ARC-048`) and quality goals (`ARC-069`). The procedure
skill `s-architecture-decision` carries the procedure below.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Principles

- **ASD-001** A system has one recorded architecture style. The cheapest
  style that reaches the fit its quality goals need wins (`ARC-005`):
  distribution is paid for every day, so it is chosen only for a quality
  goal a monolith cannot meet.
- **ASD-002** The budget, the points, and the ratings are advice for a
  decision, never a gate. No check fails on them. A choice over budget is
  allowed when its ADR says why.
- **ASD-003** The ratings and points below are the company's own estimates,
  informed by Richards and Ford (Fundamentals of Software Architecture,
  2nd ed., 2025) but not taken from them. They are a first calibration; a
  change to them is a change to this standard, backed by the results of
  decisions and reviews.

## Rules

### When a decision is needed

- **ASD-004** A style decision is made for a new system and for any change
  that adds or removes a deployable unit, a database, or a message broker.
  The decision is recorded before the change merges.

### Quality goals and fit

- **ASD-005** A decision ranks the top three quality goals of the system
  (`ARC-069`) and maps each to one characteristic of the catalogue, with
  weight 3 for the first, 2 for the second, and 1 for the third. The
  characteristics, with their *ISO/IEC 25010* source:

  | Characteristic | Meaning (5 = best) | ISO/IEC 25010 |
  |---|---|---|
  | simplicity | Easy to understand and change as a whole | maintainability: analysability |
  | cost | Cheap to build and run | (none; cost of ownership) |
  | deployability | Parts ship independently and often | flexibility: installability |
  | testability | Behaviour is tested in isolation and quickly | maintainability: testability |
  | evolvability | Domain changes stay local | maintainability: modifiability |
  | performance | Low latency and high throughput per request | performance efficiency |
  | scalability | Grows with steady load | flexibility: scalability |
  | elasticity | Absorbs sudden peaks | flexibility: adaptability |
  | fault tolerance | One failing part does not stop the rest | reliability: fault tolerance |
  | interoperability | Integrates many heterogeneous systems | compatibility: interoperability |

- **ASD-006** The fit of a style is the weighted sum of its ratings for the
  three characteristics (maximum 30). Its cost is its style points plus the
  points of its add-ons (`ASD-008`).

### Style catalogue

- **ASD-007** These are the styles, their points, and their ratings
  (1 to 5):

  | Style | Partitioning | Deployment | Points | simplicity | cost | deployability | testability | evolvability | performance | scalability | elasticity | fault tolerance | interoperability |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|---|
  | Layered | technical | monolith | 2 | 5 | 5 | 1 | 2 | 1 | 3 | 1 | 1 | 1 | 2 |
  | Modular monolith | domain | monolith | 3 | 4 | 5 | 2 | 3 | 4 | 3 | 1 | 1 | 1 | 2 |
  | Pipeline (pipes and filters) | technical | monolith | 3 | 4 | 5 | 2 | 4 | 3 | 3 | 2 | 1 | 1 | 2 |
  | Microkernel | technical or domain | monolith | 5 | 4 | 4 | 3 | 3 | 3 | 3 | 1 | 1 | 1 | 3 |
  | Service-based | domain | 4 to 12 coarse services, often one database | 8 | 3 | 4 | 4 | 4 | 4 | 3 | 3 | 2 | 4 | 3 |
  | Event-driven | technical | distributed, broker | 13 | 1 | 3 | 3 | 2 | 4 | 5 | 5 | 3 | 4 | 3 |
  | Microservices | domain | distributed, database per service | 21 | 1 | 1 | 5 | 4 | 5 | 2 | 5 | 5 | 4 | 4 |
  | Service-oriented (orchestration) | technical | distributed, central bus | 21 | 1 | 1 | 1 | 1 | 1 | 2 | 3 | 3 | 3 | 5 |
  | Space-based | technical | distributed, in-memory data grid | 21 | 1 | 2 | 3 | 1 | 3 | 5 | 5 | 5 | 3 | 2 |
  | Simulation core | technical (systems) | one process, optionally an authoritative server | 5 | 3 | 4 | 2 | 4 | 3 | 5 | 2 | 1 | 2 | 2 |

  *Hexagonal Architecture* and *Clean Architecture* are not styles here:
  they shape the inside of every unit and apply at every
  modularization level except `none` (`ARC-006` to `ARC-010`, `ARC-072`).

- **ASD-008** Patterns that combine with any style are priced on top of it:

  | Add-on | Points |
  |---|---|
  | Each deployable unit beyond the first (beyond the style's typical count) | +1 |
  | Database per service or module | +3 |
  | Message broker | +3 |
  | *CQRS* | +5 |
  | Event sourcing | +8 |
  | Multi-region or active-active | +8 |
  | Each programming language beyond the first | +2 |

### Styles in practice

Informative notes for each style: what it is good for, what goes wrong, the
fitness functions that keep it healthy (`ARC-070`), and when to move on.

- **Layered:** good for small applications with one team and little domain
  logic. Goes wrong as a "big ball of mud" when layers are skipped or every
  change crosses all layers. Fitness functions: layer dependency rules.
  Move to a modular monolith when the domain grows.
- **Modular monolith:** the default for a new product. Goes wrong when
  modules share tables or reach into internals (`ARC-012`, `ARC-015`).
  Fitness functions: module boundary contracts and acyclic dependencies
  (`ARC-016`). Move to service-based when one module needs its own
  deployment, scaling, or fault isolation.
- **Pipeline:** good for one-way processing such as imports, builds, and
  batch jobs. Goes wrong when filters share state or the flow needs
  interaction. Fitness functions: filters depend only on their input and
  output contracts. Often a part of a larger system rather than its style.
- **Microkernel:** good for products customised per customer through
  plug-ins. Goes wrong when plug-ins depend on each other or on core
  internals. Fitness functions: plug-ins import only the plug-in API.
- **Service-based:** a pragmatic split into a few coarse domain services.
  Goes wrong when services call each other in synchronous chains or the
  shared database couples them. Fitness functions: no service reads another
  service's tables; call-chain depth limits.
- **Event-driven:** good for responsiveness and decoupled reactions. Goes
  wrong with unclear ordering, lost or duplicated events, and hard-to-trace
  failures. Fitness functions: every queue meets `ARC-062`; contract tests
  for every event.
- **Microservices:** for many teams that must deploy independently. Goes
  wrong as a distributed monolith: shared databases, synchronous chains,
  coordinated releases. Fitness functions: database per service, no
  cross-service joins, independent release of each service.
- **Service-oriented:** mostly legacy enterprise integration; not chosen
  for new systems without an ADR that names the integration need.
- **Space-based:** for extreme, spiky load on shared data. Goes wrong in
  cost, testing, and data consistency. Fitness functions: load tests at the
  peak the quality goal names (`ARC-068`).
- **Simulation core:** a fixed-step simulation with systems over
  components, for games and simulations under the `realtime` overlay
  (`PRF-037`). Chosen when a frame budget is a top-three goal (performance).
  Goes wrong with variable steps, hidden update-order dependencies, and
  allocation in hot paths. Fitness functions: headless replays and
  frame-time benchmarks (`RTS-019`, `RTS-020`). For multiplayer, add an
  authoritative server as a second unit (`RTS-012`).

### Budget

- **ASD-009** The budget estimates how much structural complexity the team
  can carry, in the same points as the styles:
  budget = (team + operations + horizon + scale) × risk.

  | Factor | Low | Medium | High |
  |---|---|---|---|
  | Team: people and teams that build the system | 1 team, up to 5 people: 3 | 2 to 3 teams: 8 | 4 or more teams: 13 |
  | Operations: what the platform provides | manual deploys, no shared platform: 0 | automated deploys, container orchestration, central logs: 5 | also on-call, tracing, and alerting: 8 |
  | Horizon: how long the system lives | prototype, under 6 months: 0 | product, 1 to 3 years: 3 | over 3 years: 5 |
  | Scale: load the quality goals demand | steady and low: 0 | peaks of 10 times: 3 | elastic, or peaks of 100 times: 8 |
  | Risk appetite (multiplier) | regulated production: 0.75 | default: 1.0 | internal experiment: 1.25 |

  Example: one team of four, a platform with automated deploys, a two-year
  product, and steady load give (3 + 5 + 3 + 0) × 1.0 = 11 points; a
  modular monolith with a broker (6) fits, microservices (21) do not.
- **ASD-010** The recommendation is the option with the best fit whose cost
  is within budget; on equal fit, the cheaper one. The reply shows, for
  every option considered, its cost, fit, fit per point, and the amount by
  which it is within or over budget. When only an option over budget
  reaches the needed fit, the reply says so, and the ADR either justifies
  the overrun or lowers a quality goal.
- **ASD-011** Every number is computed from named inputs and shown with its
  working: each factor with its level, the sum, the multiplier, and each
  rating used. A factor that is not known is asked for or written as an
  assumption, never guessed silently.

### Record

- **ASD-012** The decision is an ADR in `docs/adrs/` (`ARC-048`), with this
  block in its YAML front matter, so the decision can be recomputed:

  ```yaml
  architecture:
    catalogue: 3.2.0          # standards version whose ASD tables were used
    reviewed: 2026-12-15      # date of the last decision or revision
    budget:
      team: low               # low, medium, or high (ASD-009)
      operations: medium
      horizon: medium
      scale: low
      risk: default           # regulated, default, or experiment
    characteristics: [evolvability, fault tolerance, testability]
    style: modular-monolith
    add_ons: [message-broker]
  ```

  The ADR body lists the options with cost and fit (`ASD-010`) and has the
  Governance section of `ARC-071`. The agent writes it as `proposed`; only
  the owner accepts it.
- **ASD-013** The decision is revised when the team changes level
  (`ASD-009`), a top-three quality goal changes, a major incident is traced
  to the style, or `reviewed` is older than 12 months. A revision that
  changes the style or an add-on writes a new ADR that supersedes the old
  one; a revision that confirms it updates `reviewed` in the same ADR and
  names the re-estimate in the change.

### Review

- **ASD-014** A review of an existing system detects what is built and
  checks it:

  | Check | Detected from | Typical suggestion |
  |---|---|---|
  | Actual style and spent points | deployment manifests (compose, Kubernetes, unit files), databases, broker clients, module layout | an ADR draft if none exists (`ASD-012`) |
  | Over budget | spent points above the recorded budget | merge services, drop an add-on, or record the reason |
  | Under fit | a low rating on a top-three characteristic | change one part (for example a pipeline for batch jobs) or the style |
  | Distributed monolith | services sharing a database or calling in synchronous chains | service-based or modular monolith |
  | Boundary drift | imports across module internals, dependency cycles | a fitness function per boundary (`ARC-070`) |
  | Layer skipping | interface code that reaches storage directly | restore the layer or record the exception |
  | Runtime structure | service locators, implicit state, unbounded queues, lapsed listeners | the rules `ARC-060` to `ARC-065` |
  | ADR gaps | a style, broker, or database without an ADR | an ADR draft |
  | Stale decision | a trigger of `ASD-013` | a revision |

- **ASD-015** Each finding states the rule ID, the location (`file:line` or
  the manifest), a severity, a short description, and the suggestion, with
  the points it saves or the fit it gains. Severity: `high` (blocks a
  quality goal or risks an outage; fix before the next unit is added),
  `medium` (raises cost or coupling; plan a fix), `low` (drift without
  present harm), `info` (observation). High and medium findings become
  tasks in the ticket system (`RMP-035`) after the owner agrees. A review
  never changes code itself; *ATAM* is used where the owner wants a full
  trade-off analysis.

## Deciding an architecture style

`s-architecture-decision` decides, revises, or reviews a system's
architecture style and writes the style ADR. Its numbers come from the
tables in `## Rules` of `standards/architecture-style-decisions.md`
(`ASD-005` to `ASD-015`): read that section before step 3, and the style
notes of the candidate styles only.

### Procedure

**ASD-016** Deciding, revising, or reviewing a style follows these steps:

1. **Mode:** choose Decide (`ASD-004`), Revise (`ASD-013`), or Review (asked
   for, or before an audit or a major version), and say which.
2. **Inputs:** read the `architecture` specification, its quality goals
   (`ARC-069`), and the current style ADR, if any. Collect the budget
   factors (`ASD-009`); ask the owner for any that the sources do not give,
   or write it as an assumption (`ASD-011`).
3. **Decide:** map the top three quality goals to characteristics
   (`ASD-005`); compute the budget, then cost and fit of every style with
   the add-ons it needs (`ASD-006` to `ASD-008`); recommend (`ASD-010`); and
   draft the ADR as `proposed` (`ASD-012`), with the fitness functions of
   the chosen style in its Governance section (`ARC-071`).
4. **Revise:** recompute with the changed inputs, show the difference to
   the recorded decision, and supersede the ADR or update `reviewed`
   (`ASD-013`).
5. **Review:** detect the built style and its spent points, run the checks
   of `ASD-014`, and list every finding (`ASD-015`). Propose tickets; do not
   create them or change code without the owner.
6. **Report:** reply with the mode, the budget and its working, the options
   table or the findings, the recommendation, the files written, and the
   next decision the owner must take.

## Verification

- **ASD-017** A style decision is complete when its ADR has the front
  matter of `ASD-012`, the options table of `ASD-010`, and a Governance
  section; when its numbers can be recomputed from that front matter and
  the catalogue version it names; and when the fitness functions it names
  run in the local gates (`ARC-070`).

## Agent briefing

> One recorded style per system; the cheapest style that reaches the needed
> fit wins. Rank three quality goals (weights 3, 2, 1), compute budget, cost,
> and fit from the tables with the working shown; the budget advises, never
> gates. Record the decision as a `proposed` ADR with the `architecture`
> front matter; revise on triggers or after 12 months. Reviews report
> findings with severity and never change code.
