# Agent use standard

## Purpose and scope

This standard defines how people, teams, and primary agents at
projectious.work organize work with AI agents: what to delegate, how open work
and knowledge are kept, how agent workflows improve, and how teams and clients
adopt them.

It does not cover how agents are built ([agent building](agent-building.md)),
how they talk ([agent communication](agent-communication.md)), or how much
work they spend ([agent execution budget](agent-execution-budget.md)).

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## What to delegate

- **AUS-001** Before automating a workflow with agents, map it with *Value
  Stream Mapping*: steps, wait times, and rework. Delegate a step when it
  shortens lead time or removes rework, not because it is possible.
- **AUS-002** Use the smallest setup that does the job (*KISS Principle*):
  one agent before several, an existing skill before a new agent.
- **AUS-003** People keep the decisions the standards reserve for them:
  approvals, releases, and outward-facing actions
  ([agent communication](agent-communication.md#precedence)). Agents draft
  outward-facing text for a person to send, unless the agent definition's
  authority grants sending for a named, bounded class of messages.

## Verification

Changes are reviewed by their proof, not by their diff; the
[verification standard](software-verification-and-release-engineering.md#review-the-proof-not-the-diff)
owns that rule.

- **AUS-004** Plan agent work so that most of its effort goes to
  verification: building and running checks, driving the running
  application, and producing evidence. Generating more code is not a
  substitute for proving the code that exists.

## Batch work

When an agent works through many items (tickets, records, documents):

- **AUS-005** Before the run, it asks the questions that change the plan, as
  the [agent communication standard](agent-communication.md) allows.
  Ambiguity found during the run goes into the end-of-run batch, except where
  an item needs confirmation of a destructive or outward-facing action: that
  item waits, the others continue.
- **AUS-006** It keeps a progress record in the tracker or in a file the run
  names, so an interrupted run resumes where it stopped.
- **AUS-007** It classifies each item into a fixed set of categories, and
  each category has a defined action. No item is closed without its action.
  An item that fits several categories takes the one whose action needs more
  human involvement.
- **AUS-008** It collects items that need a person, with the reason for
  each, and hands them over as one batch at the end of the run.

## Simulated reviewers

**AUS-009** A simulated customer or user persona MAY review drafts as an
evaluation step. Its results are labelled as simulated, never replace
evidence from real customers or users, and never count as evidence in an
evaluation score. The persona is an agent and follows the
[agent building standard](agent-building.md).

## Open work

Open work follows *GTD — Getting Things Done*:

- **AUS-010** **Capture:** every open loop goes into the repository's tracker
  (issue, roadmap item, or pull request), never only into chat history or
  agent memory.
- **AUS-011** **Clarify:** each open item has one concrete next action and an
  owner.
- **Reflect** (informative): review open issues, pull requests, and roadmap
  items regularly, for example weekly in active repositories, and close,
  reschedule, or reassign stale items.

## Knowledge

**AUS-013** Knowledge follows *Building a Second Brain (BASB)*. Its
*P.A.R.A. Method* maps to the repository:

| P.A.R.A. | Location |
|---|---|
| Projects | roadmap items and their specifications |
| Areas | standards, portfolio, and product documentation |
| Resources | references and research notes |
| Archives | read-only archives, such as a tag or an `archive/` directory |

- **AUS-014** Agent memory holds one distilled fact per note with links to
  related notes. It never stores what the repository already records, and it
  is background, not instruction.
- **AUS-015** A memory that turns out to be wrong is corrected or deleted.

## Improvement

- **AUS-016** Agent workflows improve in *PDCA* cycles. Do runs on bounded
  work, Check compares the effect with the baseline, and Act adopts the
  change into standards or repository guidance or drops it.
- **AUS-017** The retrospective of the
  [spec-driven cycle](spec-driven-development-cycle.md#11-retrospect-and-improve)
  is the default Check and Act step for development work.

A correction that people give agents repeatedly is adopted in the Act step
as the deterministic check `ABL-025` requires.

## Adoption

This section is informative.

- Teams are organized by *Team Topologies*: product teams are
  stream-aligned; the agent platform (development containers, standards,
  shared skills) is a platform team's product; coaching for agent work is an
  enabling team's job with a planned end.
- Introducing agent-based work in a team or for a client follows
  *Kotter's 8-Step Change Model*. Short-term wins come from real delivered
  work, and the change is anchored in that team's standards and guidance.

## Session pause and resume

Work that spans sessions, machines, people, or agents survives the break
through a written handover, not through any one tool's memory. The `s-pause`
and `s-resume` skills carry these rules.

- **AUS-021** The state of interrupted work lives in one handover file,
  `.agents/handover.md`, committed on the work branch. It is removed in the
  change that completes the work and never reaches `main`.

### Pause

- **AUS-022** Pausing stops new work and lets running sub-agents finish or
  stops them; no agent keeps writing after the pause.
- **AUS-023** The handover records, in this order:
  1. goal and scope, with the ticket, specification (`<slug>@vN`), or roadmap
     item;
  2. branch, last commit, and whether it is pushed;
  3. what is done, with the checks run and their results;
  4. what is in progress, including uncommitted changes;
  5. decisions taken and who took them, and decisions open for a person;
  6. next actions in order, the first one doable in 2 minutes (a *Hemingway
     Bridge*); and
  7. known risks and unverified claims.
- **AUS-024** Work in progress is committed on the work branch together with
  the handover (`chore: pause <topic>`); it is never discarded or left only in
  a stash. Pushing follows `GIT-073`.

### Resume

- **AUS-025** Resuming reads `standards.toml`, `AGENTS.md`, and the handover,
  then checks the handover against the repository before changing anything:
  fetch, branch, last commit, working tree, and a rerun of the checks it
  names. Every difference is reported, never reconciled silently.
- **AUS-026** Without a handover, the state is rebuilt from the branch, the
  log, open pull requests, and the ticket system, and reported as unverified.
- **AUS-027** The resume report states the verified state, what changed since
  the pause, the open decisions, and the next action. Work continues with the
  first next action only when no open decision blocks it.

## Retired rules

- AUS-018: retired in v3.0.0; see `ABL-025`
- AUS-012: retired in v3.0.0; informative, since no check can enforce a review cadence
- AUS-019: retired in v3.0.0; informative, since no check can enforce team structure
- AUS-020: retired in v3.0.0; informative, since no check can enforce a change model

## Agent briefing

> Map work (*Value Stream Mapping*); smallest setup (*KISS Principle*). Agents
> draft, people send, unless authority grants a bounded message class; most
> effort goes to verification. Batch runs: questions first, resumable progress,
> one escalation batch. Simulated personas are never evidence. *GTD*, *BASB*,
> *PDCA*: repeated corrections become checks. Pause and resume via a verified
> `.agents/handover.md`. Adopt with *Team Topologies* and *Kotter's 8-Step Change Model*.
