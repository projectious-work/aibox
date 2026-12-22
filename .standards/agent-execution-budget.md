# Agent execution budget standard

## Purpose and scope

This standard limits how AI agents spend parallelism, review rounds,
verification runs, and waiting time. It applies to every projectious.work repository and to every
harness that dispatches sub-agents or drives verification loops.

The
[spec-driven development cycle](spec-driven-development-cycle.md) decides
which work may run in parallel; this standard caps how much runs at once
and how long loops may continue.

## Principles

- Parallelism is a tool, not a goal: uncapped fan-out exhausts usage limits
  before it produces results (`BUD-005`).
- **BUD-002** The primary agent keeps the core work: concept, core
  implementation, integration, and review of delegated results. Sub-agents
  lack the full conversation context.
- **BUD-003** Every loop has an exit: a round limit, a rerun limit, or an
  escalation.
- Waiting is not work (`BUD-014`).

## Concurrency

- **BUD-005** At most **3 sub-agents** run concurrently, including short
  tasks.
- **BUD-006** Work exceeding that capacity runs in waves: a new sub-agent
  starts only after a running one has finished. Bundle related tasks instead
  of splitting them.

## Models and cost

- **BUD-015** Each task runs on the cheapest model that does it reliably.
  Cost-efficient models take bounded search, inventories, mechanical edits,
  fixtures, formatting, and routine checks. Deeper reasoning takes
  architecture, security, migrations, ambiguous failures, synthesis, and
  conformance review. Where `models.toml` has a route for the task type, take
  its model and level ([model routing](model-routing.md)). Otherwise, pick the
  cheapest model of the class that the repository declares (`ABL-015`).
- **BUD-016** Reasoning effort stays at the default. Raise it only for a task
  of the deeper class or after a failure that shallow reasoning caused; a
  vague brief is fixed by a better brief, not by more effort.
- **BUD-017** Before delegating, choose the cheapest route:
  - do it yourself when it takes a few tool calls or the target is known;
  - continue an agent that already holds the context for a follow-up instead
    of starting a fresh one;
  - start a fresh agent only for a bounded side task: independent parallel
    work, a planned work package from an approved plan, a broad search,
    research, or inventory whose details you do not need, or a review that
    must not be anchored on your conclusions;
  - keep work in one agent when it depends on one evolving shared mental
    model.
- Briefs and reports follow `COM-024` and `COM-025`.
- **BUD-019** Agents that write at the same time own disjoint files or work
  in isolated worktrees; the primary agent integrates and runs the checks.
- **BUD-020** Each delegated batch records the agents started, their model
  classes, review rounds, and the usage the harness reports. Where a
  repository has a `models.toml`, the results also go there
  ([model routing](model-routing.md#evidence)). Recurring waste
  becomes an improvement item and, where possible, a check (`ABL-025`).

## Review and verification loops

- **BUD-008** An external or independent review gate runs at most **2
  rounds**, or fewer where `agents.review_rounds` in `standards.toml` sets
  it. After that, the primary agent decides open points against the
  baseline, records the decisions with rationale, and does not renegotiate
  rejected findings. Decisions that another standard reserves for a person
  (an `accepted` disposition under `SEC-023`, a risky change under
  `GIT-058`) go to that person.
- **BUD-009** Low-severity findings become owned follow-up work, not merge
  blockers.
- **BUD-010** Fixes from one review round are applied and pushed as one
  batch, never one push per finding.
- **BUD-011** Get the affected suites green locally before pushing. Heavy
  suites (full browser acceptance, native contract suites, image builds) run
  once at the ready-for-merge gate or on the phase branch — not on every
  push.

## Failures and waiting

- **BUD-012** A failed verification run or required check gets at most **1
  rerun**. A second failure is a defect to analyse.
- **BUD-013** A verification run or required check that fails only because
  of infrastructure or settings (also failing on the base branch or in
  unrelated changes) is reported once to the owner, with evidence, instead of
  waiting or retrying.
- **BUD-014** Do not poll. End the turn and resume on a completion or failure
  signal, or after a single long delay of at least 30 minutes.

## Retired rules

- BUD-007: retired in v3.0.0; see `BUD-017`
- BUD-018: retired in v3.0.0; see `COM-024`, `COM-025`
- BUD-001: retired in v3.0.0; see `BUD-005`
- BUD-004: retired in v3.0.0; see `BUD-014`

## Agent briefing

> At most 3 sub-agents at once, in waves; keep core work yourself. Cheapest
> model that does the task reliably (`models.toml`, if present), default
> effort; small or known work yourself, follow-ups to the agent holding the context. Narrow, self-sufficient
> briefs. Review gates get at most 2 rounds (`agents.review_rounds`), failed
> verifications 1 rerun, infrastructure failures one evidenced report to the
> owner. Push batches, not findings. Never poll.
