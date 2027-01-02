# Spec-driven development cycle standard

## Purpose and scope

This standard defines how projectious.work implements a feature, fix, or
roadmap phase against frozen specification versions. It applies when a
repository has normative specifications. "Phase" below means the roadmap item
being implemented, whether of `kind` `feature` or `phase` (`RMP-012`).

Where specifications live, what a version contains, and how versions are
frozen and changed is defined in the
[specification layout and lifecycle standard](specification-layout-and-lifecycle.md).
This standard requires the selected baseline and every change to it to be
explicit.

**SDD-001** A repository adopting this standard, or a later revision of it,
names the first phase it applies to. Phases completed before that point are not reopened
or re-gated; their evidence stands as recorded.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Small-change path

**SDD-002** A direct, narrowly scoped change request from the owner (for example "move
this hint into the sidebar, collapsible, also on mobile") does not restart the
cycle. The agent:

1. creates the next specification version of the affected feature (or its
   `v1`, if none exists) on its own `spec/` branch and freezes it; the owner's
   request approves its content, the squash merge follows the
   [Git standard](git-branching-and-releases.md#approval-and-merge-authority),
   and the version must still be test-ready. The author compares its answers and
   summary with the contract (`SDD-051`), and the page accompanies the request to merge
   (`SDD-052`);
2. implements the change against that version, with the affected tests, on a
   `feat/` or `fix/` branch;
3. decides open details with sensible defaults and lists them afterwards.

No new alternatives, review round, or phase is required. During an active
phase, the integration owner hands the new version to both tracks (`SDD-034`).

**SDD-059** While a phase is active, the integration owner MAY collect the small
changes to one specification in a single draft of its next version, instead of one
version per request. In this case only, the work starts before the freeze:

1. The owner's request goes into the draft on its `spec/` branch, and both tracks get
   the changed requirements at once.
2. The owner approves the collected draft once (`SDD-052`), and it is frozen before the
   phase branch merges into `main` (`SPL-039`).
3. What the owner changes in this approval is corrected in tests and code, and the
   acceptance tests pass against the frozen version.

**SDD-003** A change that alters scope, public interfaces, security,
compatibility, or persistence, or that needs a new `concept` or
`architecture` version, is not a small change and follows the full cycle.

## Principles

- **SDD-004** Establish the contract before distributing implementation work.
- **SDD-005** Trace normative requirements, not every explanatory sentence as
  if it were an independent requirement.

Further principles are owned by later rules: parallel work (`SDD-024`),
independent review (`SDD-026`, `SDD-043`), specification drift (`SDD-041`,
`SDD-042`), and phase completion (`SDD-048`).

## 0. Establish the baseline

**SDD-010** Before planning, record:

- frozen specification versions (`<slug>@v<N>`) of the affected features and
  the `concept` and `architecture` versions in their `basis`;
- roadmap phase or change scope;
- applicable specification files, normative requirements, schemas, examples,
  and acceptance journeys;
- governing decisions and company standards;
- unresolved ambiguities and blockers; and
- evidence required for completion.

**SDD-011** Essential ambiguity is a stop condition.

**SDD-012** Explanatory prose is reviewed for contradiction; normative
requirements and executable contracts receive strict traceability.

### User-facing behavior

**SDD-013** When the change introduces user-facing behavior, the baseline
also defines how it looks and feels, not only what exists:

- where the feature lives, how users reach it, how they notice pending work,
  and how it moves;
- at least three alternatives for a new mental model, each a distinct stance
  (different place, navigation, or attention guidance), with a mockup, what it
  makes easy, what it costs, when it wins, and a reasoned recommendation;
  extending an existing feature needs one alternative with a mockup;
- the chosen alternative phrased as testable *EARS* requirements.

**SDD-058** For a feature that users have to learn, the baseline SHOULD also define how
they get to know it: for example a hint in place, a helpful empty state (`UID-018`), or a
short introduction that does not keep them from their task. It is a requirement and ships
with the feature. If no introduction is needed, `Decisions and alternatives` in
`overview.md` says why.

**SDD-014** The owner approves the chosen alternative with the baseline; from then on it is
as normative as the functional requirements.

### Specification contract

**SDD-015** A roadmap item names an outcome; it is not a contract. The
contract is a frozen specification version `<slug>@v<N>` per feature, laid
out as the
[layout standard](specification-layout-and-lifecycle.md#contents-of-a-version)
defines: *EARS* requirements with their security and data section, an
interface catalog for everything the feature makes observable, acceptance
journeys, schemas, fixtures, and examples, read together with its `basis`
versions. A roadmap phase is covered by the specification versions of its
features.

For changes to the product concept or architecture, see `SPL-006`.

**SDD-017** Owner decisions a specification depends on are made here, not
during implementation. While drafting, the agent asks why each requested attribute
matters until the owner's goal is clear (*Laddering (Interview Technique)*),
batching the questions per round, and records that goal under `Goal` in
`overview.md`. The options that were weighed and the plan stand in the summary, if the
answers bring them (`SPL-066`).

**SDD-018** A specification version that is not **test-ready**, as the
[layout standard](specification-layout-and-lifecycle.md#lifecycle) defines it,
blocks approval.

## 1. Build requirement, dependency, and risk inventories

**SDD-019** Classify applicable requirements by component, public interface, security,
compatibility, persistence, migration, concurrency, failure behavior,
documentation, test level, external dependency, and implementation order.
Quality requirements name their *ISO/IEC 25010* characteristic.

**SDD-020** Produce a traceability matrix that maps every normative requirement to planned
work, expected evidence, and test layer. The method and the proof of each requirement
come from `Verification` in `journeys.md` (`SPL-060`). End-to-end journeys cover main paths and
security-critical cases; everything else uses lower test layers (*Testing
Pyramid*).

**SDD-021** Identify cross-cutting invariants before tasks are distributed.

## 2. Draft the implementation plan

**SDD-022** The plan defines:

- a task dependency graph;
- affected and expected files or components;
- interfaces created or changed;
- tests, fixtures, and validation commands;
- documentation, roadmap, and development-note work;
- security, compatibility, migration, and recovery consequences;
- integration checkpoints and rollback strategy;
- owner and reviewer for every task; and
- requirement IDs addressed by every task.

**SDD-023** The plan covers specification conformance work as well as
feature code. Tasks follow the *MECE Principle*: together they cover every requirement, and
each requirement and file has one owning task.

## 3. Assign agents and models

**SDD-024** Use the parallelism justified by the task graph, ownership boundaries, and
integration cost, within the limits of the
[agent execution budget standard](agent-execution-budget.md); its cap counts
both tracks and all work packages together. The plan
records:

- independent work packages;
- tasks that must remain sequential;
- exclusive or coordinated file ownership;
- frozen shared interfaces;
- expected deliverables and evidence;
- integration owner; and
- model class chosen for cost, complexity, and risk.

Model classes and the choice between a sub-agent and the primary agent
follow `BUD-015` to `BUD-017`.

## 4. Review the plan against the complete baseline

**SDD-026** Within the review-round limit of the
[agent execution budget](agent-execution-budget.md), a reviewer other than the
primary plan author checks the draft against every
applicable specification file, normative requirement, schema, maintained
example, acceptance journey, decision, and company standard.

**SDD-027** The reviewer is a different agent, model, or person than the
author and does not receive the author's reasoning.

**SDD-028** If the designated reviewer is unavailable,
the gate is blocked and reported. It is never skipped, and the reviewer, model,
or provider is never switched silently; a substitute requires explicit
authorization and is recorded in the cycle record. The designated reviewer
(person or agent identity, and for an agent its model and provider) is
recorded before the review starts; a reviewer proposed by automated model
routing is recorded the same way.

**SDD-029** The reviewer also confirms that every specification version in
the baseline is test-ready.

**SDD-051** The reviewer compares the answers, the summary, and the views with the
contract: every answer is right, every promise is kept by the requirements it cites,
`What you decide` is complete (`SPL-054`), pictures of the state before and of the options
are there where they are needed (`SPL-057`, `SPL-067`), and nothing goes beyond the
contract. The reviewer runs a prototype, compares it with the requirements, and reads its
program, above all for addresses it could contact: the frame does not stop every browser
from that. A wrong no hides a part from the person who approves; it blocks the freeze. A
question that may stay open (`SPL-066`) but calls for a yes is a remark that blocks
nothing. A change of a theme (`UID-044`) is reviewed like a change of a contract, its typefaces and
its logo included.

**SDD-030** Each normative requirement is classified:

```text
covered
not applicable, with rationale
blocked by an unresolved decision
requires a specification change
deferred with explicit authority
```

"Not applicable" follows `PRF-036`.

**SDD-031** Missing coverage, inconsistent sequencing, overlapping ownership, inadequate
tests, and unjustified exclusions amend the plan before implementation.

## 5. Approve and baseline the revised plan

**SDD-032** Record the specification baseline, plan revision, ownership, expected
evidence, accepted exclusions, risks, and integration order. The owner approves
the reviewed specification versions, which are then frozen as the
[layout standard](specification-layout-and-lifecycle.md#lifecycle) defines. The
cycle record holds their `<slug>@v<N>` references; both tracks (`SDD-034`) start
from the commit that carries all their tags. Baselining makes changes
visible; it does not prohibit learning.

### The page for the approval

- **SDD-052** An agent that asks a person to review or approve specification versions
  hands over one HTML page for all of them, made by
  `python3 .standards/standards.py spec-page <slug>@v<N>...` (in the standards repository
  `python3 scripts/standards.py`) from a work tree in which they are committed and
  unchanged; `--findings <file>` adds the result of the review. The versions stand in the
  order in which the person should read them. The message says in the language of the
  reader what the contract is about, what changes, and what is to be approved. If that is
  not `writing.language`, the agent adds a translation of each `summary.md` with
  `--translation <slug>@v<N>:<language>=<file>`. In `Switches` it keeps `Key`, `Starts` with
  its value, and `Removed`, and in `Order of work` the words of the last column.
- **SDD-053** Where the environment offers private pages on which the reader can comment,
  the agent SHOULD hand over the page there and answers each comment with a change or a
  reason. The service must be allowed to receive the class of the repository (`SDC-026`),
  and only people who may read the repository have access. If the service adds
  scripts of its own to a page, for comments for example, the agent makes the page with
  `--hosted`. Without such a service, the agent hands over the file. It deletes the page there when the version is frozen or dropped.
- **SDD-054** The request names the fingerprint of each version, which the page shows: the
  SHA-256 of the `FREEZE.sha256` that a freeze of this content writes. The agent records
  the approval with these fingerprints in the pull request. If the content changes
  afterwards, other than `status` and `FREEZE.sha256`, it makes a new page and asks again.
  After the freeze it compares `sha256sum FREEZE.sha256` with the approved fingerprint.
- **SDD-060** Choices from the page (`SPL-069`) that differ from the proposal are not an
  approval. The agent names each choice that contradicts a requirement, makes the choices
  the new proposal of the version, has it checked again (`SDD-051`), and asks again with a
  new page. An approval without choices, or with unchanged ones, approves the proposal.
- **SDD-055** A person approves in any words, also without opening the page. The page does
  not change the approval rules of the
  [Git standard](git-branching-and-releases.md#approval-and-merge-authority).

## 6. Implement in controlled waves

**SDD-033** Implementation proceeds in dependency order:

1. shared contracts and foundations;
2. independent components;
3. planned integration checkpoints;
4. affected verification after each wave; and
5. resolution of interface drift before dependent work continues.

**SDD-034** For user-facing behavior, acceptance tests and implementation
are separated by an information barrier that lasts until the integration loop below has passed.
The primary session is the integration owner: it starts both tracks, writes
the acceptance-test track's brief from the contract only, and is the only
participant that sees both. It does not implement; the implementation track
is a separate session or sub-agent.

- **SDD-035** **Acceptance-test track.** A fresh agent session, with no conversation
  history, works in its own worktree created from the frozen specification
  versions and commits to a tests-only branch. Its input is the contract, the
  applicable acceptance journeys, and the test harness at the freeze commit (`SDD-032`).
  It does not read implementation branches and receives no implementation
  reasoning. Its tests exercise only public interfaces and name the requirement
  or acceptance ID each test verifies.
- **SDD-036** **Implementation track.** Works from the frozen specification versions and the
  codebase on its own branch, writes its unit and component tests test-first
  (*TDD, Chicago School*, `VER-010`),
  and does not see the acceptance tests, test plan, or test identifiers while
  the barrier lasts.

Before both branches are merged for the first time, the acceptance tests are tested
themselves:

- **SDD-056** A reviewer under the rules of `SDD-027` and `SDD-028` SHOULD compare the
  acceptance tests with the contract: each requirement whose `Verification` names an
  acceptance test (`SPL-060`) has one, that test would fail if the requirement were
  broken, and no test asks for more than the contract says. The reviewer sees neither the
  implementation nor its reasoning. Findings go only to the acceptance-test track;
  `BUD-008` limits the rounds.
- **SDD-057** The acceptance tests SHOULD run once on the freeze commit, without the
  implementation. Each test of new behavior fails there, because the behavior or its
  public interface is missing and not because the setup is broken. A test that passes
  there covers behavior that already existed and says so, or it is corrected.

**SDD-037** Both tracks start after the freeze and run in parallel. An implementer who
cannot see the tests optimizes for the contract, not for test structure. The
integration owner then runs the integration loop:

1. Merge both branches onto the phase branch (see the
   [Git branching standard](git-branching-and-releases.md#specifications))
   and run the acceptance tests. Both tracks keep working on their own
   branches; neither reads the phase branch while the barrier lasts.
2. Classify every failure and record the classification in the cycle record:
   - **implementation defect:** returned to the implementation track as expected
     versus observed behavior in contract terms, never as test source;
   - **test defect:** the test contradicts the contract; returned to the
     acceptance-test track with the test ID, the specification reference, and
     the rationale, never with implementation details;
   - **contract defect:** the contract is ambiguous or wrong; affected work
     stops and `SDD-041` applies;
   - **infrastructure failure:** handled under the
     [agent execution budget](agent-execution-budget.md) rerun rule.
3. Repeat until every acceptance test passes without skips. A test changes
   only through the test-defect route and is never weakened to make it pass.

**SDD-038** A track that disputes a classification gets at most 2 review
rounds; then the integration owner decides against the contract and records
the decision.

**SDD-039** The acceptance tests and the implementation merge into `main` together, as one
squash merge of the phase branch. The barrier covers black-box acceptance
tests only.

**SDD-040** Every work package reports requirements addressed, files changed, tests run,
deviations, remaining risks, documentation impact, and proposed specification
changes. Implementers do not expand scope without revising the plan.

## 7. Control discoveries and baseline changes

**SDD-041** When implementation reveals a specification defect or necessary
change, stop
affected work and record a proposed baseline change with rationale and impact
on requirements, plans, tests, security, compatibility, documentation, and
roadmap. Continue only after the change is accepted or rejected through the
project's governing process. An accepted change produces a new frozen
specification version; work in flight follows the layout standard's rule for
new versions.

**SDD-042** An accepted change updates the baseline and plan. Already completed work is
rechecked against affected requirements. Implementation convenience never
silently redefines the contract.

## 8. Verify implementation independently

**SDD-043** After integration, an independent reviewer, under the same reviewer rules as
`SDD-026` to `SDD-028`, checks the implementation and evidence against the same complete baseline
used for plan review. Summaries are
inputs, not proof. Inspect source, tests, schemas, examples, generated output,
documentation, roadmap, development notes, and applicable standards. The
implementation evidence follows the verification standard's
[proof-first review](software-verification-and-release-engineering.md#review-the-proof-not-the-diff).

**SDD-044** Each normative requirement is classified:

```text
satisfied
partially satisfied
not satisfied
not applicable
unverifiable
specification inconsistency
```

**SDD-045** Verification includes negative and failure behavior, not only successful
acceptance paths.

## 9. Close gaps and repeat verification

**SDD-046** Every result other than satisfied or accepted non-applicability
causes one of:

- implementation correction;
- added or corrected tests and evidence;
- documentation correction;
- controlled specification change;
- authorized roadmap deferral; or
- blocked phase completion.

**SDD-047** Repeat affected conformance checks after correction. A gap report without
closure is not completion.

## 10. Complete phase evidence

**SDD-048** A phase is complete only when its roadmap item meets the
*Definition of Done* of `RMP-025` and also:

- the conformance matrix is accepted;
- implemented behavior conforms to the frozen specification versions and
  executable contracts;
- user documentation describes observed behavior;
- the development note captures decisions, deviations, and validation;
- roadmap evidence links are updated (the status follows `RMP-029`);
- changelog and release material are updated where applicable; and
- follow-up work has explicit ownership and location.

## 11. Retrospect and improve

This step closes the cycle's *PDCA* loop (plan: steps 0 to 5, do: 6 and 7, check: 8 to 10).

**SDD-049** For significant phases, compare planned and actual
decomposition, agent/model cost and effectiveness, integration friction, specification gaps, late defect
detection, and validation value. Feed reusable improvements into company
standards, repository agent guidance, project guidance, or model routing.

## Required cycle record

**SDD-050** The cycle leaves a reviewable record containing baseline, frozen specification
versions (`<slug>@v<N>`), plan, task graph, ownership, traceability matrix,
designated reviewers, plan-conformance result, integration-loop failure
classifications, implementation evidence, implementation-conformance result,
accepted baseline changes, gap closures, and completion approval.

## Retired rules

- SDD-025: retired in v3.0.0; see `BUD-015`, `BUD-017`
- SDD-016: retired in v3.0.0; see `SPL-006`
- SDD-006: retired in v3.0.0; see `SDD-024`
- SDD-007: retired in v3.0.0; see `SDD-026`, `SDD-043`
- SDD-008: retired in v3.0.0; see `SDD-041`, `SDD-042`
- SDD-009: retired in v3.0.0; see `SDD-048`

## Agent briefing

> Baseline frozen, test-ready feature versions and their `basis`; concept or architecture first.
> Map each requirement, plan, and review independently. Ask for approval with one page from
> `spec-page` and the fingerprints. For user-facing behavior, write acceptance tests in a fresh
> session from the specifications only, have them reviewed, and see them fail first; implement in
> parallel without seeing them; loop until all pass. Verify against the same baseline. No
> requirement changes silently; small changes get the next version.
