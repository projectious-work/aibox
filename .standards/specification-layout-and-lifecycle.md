# Specification layout and lifecycle standard

## Purpose and scope

This standard defines which specifications a product has, where they live,
what one specification version contains, and how it is frozen and changed. It
applies to every projectious.work repository that implements against
specifications. The
[spec-driven development cycle](spec-driven-development-cycle.md) defines how
work proceeds against them.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Specification kinds

| ID | Kind | Contract | `basis` |
|---|---|---|---|
| **SPL-001** | `concept` | The product concept: problem, users, scope, and non-goals. | empty |
| **SPL-002** | `architecture` | The architecture contract. Its structure follows *arc42 Architecture Documentation* and *C4-Diagrams* as the [architecture standard](software-architecture-and-code-design.md#architecture-documentation) defines. | the concept version it implements, or empty when it covers the concept itself (`SPL-005`) |
| **SPL-003** | `feature` | One feature, module, or element of the product: its observable behavior. | the architecture versions it builds on; the concept version only when the repository has no architecture specification |

- **SPL-004** All three kinds are frozen, versioned, self-sufficient
  specifications with the same names, layout, lifecycle, and freeze rules
  (sections below). A slug keeps its kind in every version.
- **SPL-005** Minimum per product: before the first `feature` version
  freezes, the product has a frozen `concept` or `architecture`
  specification. A small product MAY have a single `architecture`
  specification that also covers the concept: its `basis` is empty, and its
  `requirements.md` states problem, users, scope, and non-goals in a
  `## Concept` section. A product with more than one `architecture`
  specification, or whose concept changes while its architecture does not,
  has a separate `concept` specification.
- **SPL-006** A change starts at the highest affected kind. It creates the
  next version there, then a new version of each lower specification it
  affects (concept, then architecture, then feature), each through its own
  `spec/` branch. A version freezes only after every version in its `basis`
  is frozen.
- **SPL-007** A new version cites in `basis` the latest frozen version of each
  specification it builds on. When a basis specification gets a new version,
  the owner of each dependent specification reads its `CHANGES.md`: if
  nothing the dependent specification relies on changed, the dependent
  version stays valid; otherwise it gets a new version.

## What gets a specification

- **SPL-008** Every **feature** gets a `feature` specification. It is the
  feature's contract.
- **SPL-009** A **fix** cites the specification version that already states
  the correct behavior. It adds a new version only when the specification was
  wrong or silent about the case.
- **SPL-010** A **roadmap phase** has no specification of its own. It
  references the specifications of its features (`specs` in `roadmap.yaml`,
  see the [roadmap standard](product-roadmap-and-development-evidence.md)).
- **SPL-011** Concept and architecture are contracts (see
  [Specification kinds](#specification-kinds)). A glossary, user guides, and
  architecture decision records are documentation, not contracts; they live
  under `docs/` as the
  [repository documentation standard](repository-documentation.md#repository-documentation-layout)
  defines, and specifications may cite them.

## Names

| ID | Artefact | Pattern | Example |
|---|---|---|---|
| **SPL-012** | Directory | `docs/specs/<slug>/v<N>/` | `docs/specs/payments-api/v2/` |
| **SPL-013** | Branch | `spec/[<issue>-]<slug>-v<N>` | `spec/123-payments-api-v2` |
| **SPL-014** | Tag | `spec/<slug>/v<N>` | `spec/payments-api/v2` |
| **SPL-015** | Reference | `<slug>@v<N>` | `payments-api@v2` |

- **SPL-016** `<slug>` follows the branch-name rules of the
  [git standard](git-branching-and-releases.md#branch-names), must not end in
  `-v<digits>`, is unique in the repository across all kinds, and never
  changes or is reused.
- **SPL-017** Ticket numbers appear only in branch names and in `SPEC.toml`;
  tickets change, a frozen directory name cannot.
- **SPL-018** `N` starts at 1 and increases by 1. There are no minor or patch
  versions.
- **SPL-019** `docs/specs/` contains one directory per slug, and a slug
  directory contains only its version directories `v1` … `v<N>`. There are no
  month, `current/`, or `archive/` folders; all versions stay side by side.

## Contents of a version

**SPL-020** Every version directory is self-sufficient: reading it together
with the exact versions named in its `basis` gives everything needed to
implement and test it. It never depends on an earlier version of its own slug
or on any other document; documents it cites, such as decision records
(`SPL-027`) or a glossary, give context only.

```text
docs/specs/<slug>/v<N>/
  SPEC.toml         required  slug, kind, version, status, supersedes, basis,
                              roadmap, issues, decisions, answers, views
  summary.md        required  non-normative summary for the person who approves
  requirements.md   required  normative EARS requirements with stable IDs,
                              including the security and data section
  interfaces.*      required  machine-readable interface catalog (TOML, YAML,
                              or JSON), validated with the specification
  journeys.md       required  acceptance journeys citing requirement IDs, and
                              the proof of each requirement
  overview.md       required  non-normative goal, scope, decisions, risks,
                              open points, release
  CHANGES.md        N > 1     delta to v<N-1>
  FREEZE.sha256     frozen    hash manifest of every other file
  schemas/          optional  schemas referenced by the interface catalog
  fixtures/         optional  test data and golden output
  examples/         optional  maintained, runnable examples
  diagrams/         by answer drawings as data
  design/           if seen   screen designs, chosen and rejected; prototype
  values.toml       optional  texts and numbers that the approver may set (`SPL-072`)
  artifacts.toml    optional  large binaries by reference
```

**SPL-021** The required files above are required for every kind. Their
content follows the kind: a `concept` catalogs the product's public surfaces
and journeys at user level; an `architecture` catalogs its containers,
module interfaces, and crosscutting rules; a `feature` catalogs what it makes
observable. The required sections (`SPL-058`) are the same for every kind; the
answers decide the parts of the summary and the views (`SPL-066`).

`SPEC.toml`:

```toml
slug = "payments-api"
kind = "feature"                 # concept | architecture | feature
version = 2
status = "frozen"                # draft | frozen
supersedes = "payments-api@v1"   # omitted for v1
basis = ["shop-architecture@v3"]
roadmap = ["RM-31"]
issues = ["123"]
decisions = ["ADR-0007"]

[answers]
figures = false
options = false
plan = false
concept = false
incident = false
running = false
architecture = "Shop and bank stay as they are."
module = "The refund stands in the module orders."
network = "The connection to the bank exists."
data = "A refund is stored like an order."
process = true
messages = "Only shop and bank talk."
code = false
breaking = "Nothing stops working."
costs = true

[[view]]
kind = "flow"
title = "How a refund runs"
caption = "The money is there after two days."
file = "diagrams/refund.toml"
alt = "The customer asks, the shop checks the amount, the bank pays back."
```

| ID | Field | Rule |
|---|---|---|
| **SPL-022** | `slug`, `version` | Required; equal to the directory names. |
| **SPL-023** | `kind` | Required; `concept`, `architecture`, or `feature`; the same in every version of the slug. |
| **SPL-024** | `status` | Required; `draft` or `frozen`. |
| **SPL-025** | `supersedes` | `<slug>@v<N-1>` for `N > 1`; omitted for `v1`. |
| **SPL-026** | `basis` | Required list of `<slug>@v<N>` references, which may be empty only where [Specification kinds](#specification-kinds) allows it. A `concept` has an empty list. An `architecture` names at most one `concept`. A `feature` names one or more `architecture` versions, or exactly one `concept` when the repository has no `architecture` specification. Every reference resolves to an existing version of another slug of the required kind; in a frozen version, to a frozen one. A frozen `feature` version whose `basis` names a `concept` stays valid after an `architecture` specification is added; the requirement to name an `architecture` applies to draft versions and to versions frozen after it exists. |
| **SPL-027** | `roadmap`, `issues`, `decisions` | Optional lists of roadmap item IDs, ticket references, and architecture decision records; a decision is cited as `ADR-NNNN`, the number of `docs/adrs/NNNN-<slug>.md`. |

- **SPL-028** **Requirement IDs** (for example `PAY-012`) are unique per slug
  and never reused across versions; a removed requirement keeps its ID
  retired.
- **SPL-029** **Security and data section:** `requirements.md` of every
  version contains a section headed exactly `## Security and data`, with the
  content `SDC-015` requires. The section is never empty; a version that
  handles no secrets or data says so and why.
- **SPL-030** **Interface catalog:** everything the specification makes
  observable, such as operations, artifacts, options and defaults, result
  fields, error codes, supported targets, and the observable check for each
  effect, including absence when something is disabled.
- **SPL-031** **`CHANGES.md`** lists added, changed, and retired requirement
  IDs, every file that differs from `v<N-1>`, and one line of rationale.
  Every file it does not list is byte-identical to the previous version.
- **SPL-032** **`FREEZE.sha256`** uses `sha256sum` format, one line per file
  in the version directory except itself, sorted by path, each path relative
  to the version directory.
- **SPL-033** **Large binaries** (over 1 MB) are never copied into a version.
  They are referenced from `artifacts.toml` with URI, SHA-256, size, and media
  type.
- **SPL-034** Code, test implementations, and evidence ledgers are not part of
  a specification; they live in the repository's source, test, and evidence
  locations.

### Parts of the approval page

The person who approves a version gets a page (`SDD-052`). The content decides which
parts it has. `review-parts.toml` of the bundle, the rulebook, lists the parts, the
question that brings each of them, and which parts need others.

- **SPL-065** Five parts are on every page: what changes, what it looks like, what is
  open, the main risks, and what the person decides. Every other part is there if its
  question is answered with yes, or if a part that is there needs it. A part that is
  there has its content in the version, and content for a part that is not there is an
  error. A part that is only needed by another one and has nothing to say, says so in one
  row, or for a drawing in an entry `none` with the reason.
- **SPL-066** `[answers]` in `SPEC.toml` answers each question with `true`, `false`, or
  the reason of a no. An answer is about what this version changes; in a `v1`, compared
  with the state without it. A no needs the reason for a question that brings a drawing
  and for `breaking`. An `architecture` answers `architecture` with `true`. The questions
  `interaction`, `flags`, `tuning`, and `backlog` MAY stay without an answer; that counts
  as a no.

  | Question | Yes if | Parts |
  |---|---|---|
  | `figures` | two or more numbers show the size of the change | `Key figures` below the title, two to four |
  | `options` | there was more than one serious way | `Options with pros and cons` |
  | `plan` | it is delivered in two or more steps | `Plan` |
  | `concept` | a term or an idea is new to the reader | `Terms and idea explained` |
  | `incident` | it answers an incident | `What happened`, `How it is tested` |
  | `running` | the work is already under way | `Status` |
  | `architecture` | it changes what the system consists of or talks to | drawings `context` and `container` |
  | `module` | a module is added or removed | drawing `component`, and those of `architecture` |
  | `network` | it adds a connection, a port, or a zone | drawings `network` and `context` |
  | `data` | data is stored for the first time or in a new way | drawing `data`, sections `Data` and `What you or others have to do` |
  | `process` | it has three or more steps or a branch | drawing `flow` |
  | `messages` | three or more participants exchange messages | drawings `sequence` and `flow` |
  | `code` | the person approves code, or it holds important code | `Walk through the code`, `How it is tested` |
  | `breaking` | something that works today stops working | `What you or others have to do` |
  | `costs` | it costs money | `Costs` |
  | `interaction` | one has to feel a movement or an interaction to judge it | view `prototype` (`SPL-070`) |
  | `flags` | something can be switched on and off | `Switches` (`SPL-071`) |
  | `tuning` | the person is to choose a text or a number | `values.toml` (`SPL-072`) |
  | `backlog` | there are five or more tasks to put in order | `Order of work` (`SPL-073`) |

### Summary

`summary.md` is the first thing a person reads who has to approve the version.

```markdown
# Customers can ask for a refund themselves

## In short

One paragraph: what it is about and why.

## What changes

| Topic | Before | After |
|---|---|---|
| Refund | By e-mail | One button in the app |

## What it looks like

![List of orders with the refund button](design/orders.svg)

## What you decide

| Point | What it means |
|---|---|
| Cost | The payment provider charges 0.20 euros for each refund. |

## Costs

| What | Once | Per month | Basis |
|---|---|---|---|
| Refunds | 0 euros | 40 euros | 200 refunds a month |

## Promises

| Promise | Kept by |
|---|---|
| Nobody is refunded twice. | `PAY-015` |

## The contract in prose

The whole contract told as a text.
```

- **SPL-052** Every version contains `summary.md` with a title, `In short`, one section for
  each part that is there and is not a drawing, a risk, or an open point, then `Promises`
  and `The contract in prose`. The sections have the names and the order of
  `review-parts.toml`, and none is empty. A section SHOULD have at most 200 words, the
  prose at most 800.
- **SPL-053** All sections except the last are written for a reader who does not know the
  code. They explain each technical term they cannot avoid and name no rule or
  requirement ID except in the column `Kept by`. A view on the page suits the same
  reader and shows no ID of the repository.
- **SPL-054** These sections have a table with exactly these columns. `What changes` has one
  row per topic. `What you decide` names every breaking change, cost, accepted risk, and
  rejected main alternative that the version adds, and every decision still open; if there
  is none, one row says so.

  | Section | Columns |
  |---|---|
  | `Key figures` | `Figure`, `What it says` |
  | `What changes` | `Topic`, `Before`, `After` |
  | `Plan` | `Step`, `Result`, `When` |
  | `What you decide` | `Point`, `What it means` |
  | `Order of work` | `Task`, `Why`, `Proposal` |
  | `What happened` | `Time`, `What happened`; also a table `Topic`, `Finding` with the rows `Cause` and `Effect` |
  | `Status` | `Step`, `State` (`done`, `in progress`, `not started`, `stopped`), `Deviation` |
  | `Data` | `Data`, `Kept for`, `About people` |
  | `How it is tested` | `What`, `How it is tested` |
  | `What you or others have to do` | `Who`, `What to do` |
  | `Costs` | `What`, `Once`, `Per month`, `Basis` |

- **SPL-055** `Promises` is a table `Promise`, `Kept by` of what the user of the result
  can rely on, with at least one row. Each row cites
  at least one requirement that `requirements.md` of the version defines.
- **SPL-056** `summary.md` is non-normative. Where it contradicts `requirements.md` or
  the interface catalog, those apply, and the contradiction blocks the freeze.
- **SPL-057** `What it looks like` shows one to three views (`SPL-062`) as Markdown images,
  none of them a rejected alternative, and at least one screen if the version has screens.
  If the version changes something a person sees today, one of these screens has the picture
  of the state before. Without a screen it shows the drawing that gives the best overview,
  or an example of the output or use as fenced code.
- **SPL-067** `Options with pros and cons` has two to four options, each a level-3 heading
  with a paragraph and a list: `For: …` and `Against: …` at least once each, then the same
  further criteria in the same order (`Effort: high`). Exactly one heading ends with
  `(recommended)`. If the options differ in what a person sees, each has a picture. In
  `Plan` each step begins with `Step 1:`, `Step 2:`, and so on and names its result; a date
  stands there only if it is promised. With a plan, `By when` of each open point begins
  with the step before which it has to be settled. A place in `Walk through the code` is a
  level-3 heading `<file>:<line>` with the code and one note.

### Required sections

**SPL-058** Every version has these level-2 sections, each with content. One that does
not apply says why in one sentence. Their names, columns, levels, methods, and the word
`None` are English in every `writing.language`; other sections MAY stand beside them.

| File | Section | Content |
|---|---|---|
| `overview.md` | `Goal` | the owner's goal (`SDD-017`) |
| `overview.md` | `Scope and non-goals` | also what a reader could expect and does not get |
| `overview.md` | `Success criteria` | results that can be measured or observed after the release, and how |
| `overview.md` | `Assumptions and dependencies` | what has to be true or present |
| `overview.md` | `Decisions and alternatives` | the choice, the rejected options, and why |
| `overview.md` | `Risks` | table `Risk`, `Level`, `Response` (`SPL-059`) |
| `overview.md` | `Open points` | table `Point`, `Who decides`, `By when` (`SPL-059`) |
| `overview.md` | `Release and rollback` | what existing users have to do, and how the change is taken back |
| `requirements.md` | `Quality` | see `SPL-061` |
| `requirements.md` | `Security and data` | see `SPL-029` |
| `journeys.md` | `Verification` | table `Requirements`, `Method`, `Proof` (`SPL-060`) |

- **SPL-059** `Risks` and `Open points` hold one table each, or text that starts with the
  word `None`. The level of a risk is `high`, `medium`, or `low`, as it remains after the
  response. An open point that could change a requirement blocks the freeze
  (`SDD-011`); any other names who decides and by when (`SPL-067`).
- **SPL-060** `Verification` names for each requirement a method and the proof: an
  acceptance journey, a test layer, or a review step. Methods are `test` (run with
  expected results), `analysis` (calculation, static check, or model), `inspection`
  (someone reads), and `demonstration` (a person uses it). The first column holds IDs in
  backticks, separated by commas; `` `PAY-001` to `PAY-009` `` covers the IDs between. The
  journeys cover the normal case, the limits, and the failures of what the version adds.
- **SPL-061** `Quality` states each quality requirement with a measurable value, under
  its *ISO/IEC 25010* characteristic (`SDD-019`).

### Views

- **SPL-062** A view is a drawing or a screen design. `SPEC.toml` lists the views of the
  version as `[[view]]`. For each drawing that `SPL-066` asks for it has at least one view
  of that kind. A view whose kind belongs to a part that is not there is an error. The kinds
  `state`, `deployment`, and `screen` belong to no part; `prototype` follows `SPL-070`.
- **SPL-063** A view has `kind`, `title`, `caption` (one sentence), `alt` (the text
  alternative), and `file`: a drawing in `diagrams/` (`.toml`), or a screen in `design/`
  (`.svg`, `.png`, `.jpg`, `.webp`, or a text capture `.txt`). A screen MAY have `before`, a
  picture of the state before, with `before_alt`; the page shows both side by side. No file
  of a view is larger than 1,000,000 bytes, a link, or outside the version.
- **SPL-068** A drawing is data: what stands in the picture, where, and what connects it. It
  holds no color, typeface, or size; the tool draws it, and it refuses one that would be hard
  to read, such as a line through a box. Its format stands in the
  [diagram rules](software-architecture-and-code-design.md#drawings-in-specifications)
  (`ARC-080`). What the version adds has `new = true`.
- **SPL-064** A `feature` version that changes what a person sees has a screen design of
  each new or changed view, terminal output included. A `feature` without a screen has an
  entry `none` for `screen` with the reason; it is allowed only where no person sees the
  result. A design that was not chosen (`SDD-013`) has
  `alternative = true`. Screens show invented data only.

### Parts that the reader operates

On the page the reader can start a prototype, set switches, texts, and values, and sort
tasks. Everything starts with the proposal of the version. The page puts all choices into
one text to copy; it saves and sends nothing.

- **SPL-069** An operated part is never the only place that says something the contract
  depends on: `requirements.md` states the same start values, texts, and numbers. What
  comes back changed follows `SDD-060`.
- **SPL-070** With `interaction` the version has exactly one view of the kind `prototype`: a
  small program that shows one interaction with invented data. `file` is HTML with the
  elements of the body only, `script` its program, `style` an optional style sheet, `still`
  a picture of its first state, all in `design/`; `height` is 200 to 900 CSS pixels
  (default 440). It loads nothing. The HTML has no `script`, `style`, `link`, `meta`,
  `base`, `title`, `iframe`, `frame`, `object`, `embed`, or `template`, and no attribute
  `style` or `on…`; the program contains no `</script` or `<!--`, the style sheet no
  `</style`. The three files have at most 200,000 bytes together. The page runs it in a sealed frame, only after *Start*,
  and sends it the present switches and values as an event `message`, once after the start
  and after each change. The contract applies where the prototype differs from it.
- **SPL-071** `Switches` has one to eight switches, each a level-3 heading with one
  paragraph, a picture for off, one for on (both a `file` of a `screen` view), and the list
  `` Key: `undo-bar` ``, `Starts: on` or `Starts: off`, and `Removed: …`, which says when
  the switch goes away.
- **SPL-072** With `tuning` the version has `values.toml`: one to eight `[[value]]` and one
  to eight `[[example]]` that show them in use. Each value occurs in an example, and its
  start keeps its limits; the start of a number also lies on a step. An ID, as
  `[a-z][a-z0-9-]*`, is unique among the values and the keys of the switches. A name has at
  most 60 characters, a hint 120, a unit 20, the text of an example and `longest` 300;
  numbers have at most 15 decimal places.

  ```toml
  schema = 1

  [[value]]
  id = "undo-time"
  name = "How long the bar stays"
  kind = "number"                  # or "text"; then `longest` replaces least, most, step
  start = 6
  least = 2
  most = 15
  step = 1
  unit = "seconds"                 # optional, like `hint`

  [[example]]
  name = "In the help text"
  text = "Choose Undo within {undo-time} seconds to get {note} back."
  fill = { note = "Shopping list" }   # optional: words that are no value
  ```

- **SPL-073** `Order of work` has five to twenty tasks, each once, the most important first.
  `Proposal` is `Now` (part of this version), `Next` (directly after it), `Later` (wanted,
  without a date), or `Not` (will not be done).

## Lifecycle

1. **SPL-035** **Draft.** Create `docs/specs/<slug>/v<N>/` with
   `status = "draft"` on branch `spec/[<issue>-]<slug>-v<N>`. A draft is
   edited freely, and only on its `spec/` branch.
2. **SPL-036** **Review.** The specification must be **test-ready**: an
   author who reads only this version and its `basis` versions can derive
   every acceptance test without reading code and without inventing an
   identifier, option, default, result field, error code, or supported
   target, and its security and data section is complete. Its answers, its
   summary, its sections, and its views agree with the requirements (`SDD-051`). The review
   follows
   the
   [spec-driven cycle](spec-driven-development-cycle.md#4-review-the-plan-against-the-complete-baseline);
   on its small-change path, the owner's request replaces the review, but the
   version must still be test-ready.
3. **SPL-037** **Freeze.** After the owner approves the content (`SDD-032`),
   the last commit on the branch sets the line `status = "frozen"`, without a
   comment, and adds
   `FREEZE.sha256`. The branch is squash-merged into `main` with the title
   `docs(spec): freeze <slug>@v<N>`, and the squash commit is tagged
   `spec/<slug>/v<N>` by the agent or person who merged it. The frozen
   version is the contract. A freeze counts as a release under the
   [Git standard](git-branching-and-releases.md#approval-and-merge-authority):
   its merge always needs a person's approval (`GIT-074`).
4. **SPL-038** **Change.** A frozen version is never edited, moved, or deleted.
   Every change, including a typo, creates `v<N+1>` as a full copy with its
   `CHANGES.md`, through its own `spec/` branch and the same review and
   freeze. All versions stay in the tree.
5. **SPL-039** **Implement.** Implementation pull requests (`feat/`, `fix/`,
   `chore/`) carry one `Spec: <slug>@v<N>` line per specification, naming a
   frozen version. They never change files under `docs/specs/`.

### Work in flight when a new version freezes

**SPL-040** The integration owner reads `CHANGES.md` for every open branch
that cites the previous version. If no requirement the branch implements
changed, the `Spec:` line moves to the new version without further review.
Otherwise the affected work stops and the
[baseline-change rule](spec-driven-development-cycle.md#7-control-discoveries-and-baseline-changes)
applies. Released work keeps citing the version it was released against.

## Specifications as a whole

Single specifications can be correct and still contradict or repeat each other.
These rules keep the current specifications, that is the newest version of each
slug, small and connected.

- **SPL-047** Every requirement ID and every relative link in a current
  specification resolves. An ID is defined in the version itself, in its `basis`,
  or in another current specification. Cycles cannot occur, because a `basis`
  points only from `feature` to `architecture` to `concept` (`SPL-026`).
- **SPL-048** One requirement has one owner (*MECE Principle*). Other
  specifications cite its ID instead of repeating it. Each slug has its own prefix
  for requirement IDs.
- **SPL-049** A specification SHOULD have at most 80 requirements, 8,000 words in
  `requirements.md`, and three entries in `basis`. A larger one is split, or the
  next review records why it stays whole. The limits are starting values, not
  measured ones.
- **SPL-050** **Review.** Before each major release, and at least every 12 months, a
  repository with specifications MUST review them as a whole:
  1. Run `check-specs` and go through its warnings.
  2. Compare the interface catalogs: two specifications that describe the same
     operation, format, or setting overlap, even with different words.
  3. For each specification decide: keep, split, merge into another, or end.
  4. Record the result with its date in a development note, and make each
     change a roadmap item. No specification changes in the review itself.
- **SPL-051** A specification that ends or moves into another one gets a last
  version. It retires all requirements, and its `overview.md` names the successor or
  the reason. The slug stays in the tree and is not reused (`SPL-016`).

## Reading rule for agents

**SPL-041** Agents read the latest frozen version of a specification and its
`basis` versions, or the draft they are working on. They read older versions
only to compare, for example with
`git diff --no-index docs/specs/<slug>/v1 docs/specs/<slug>/v2`.

## Validation

**SPL-042** `python3 .standards/standards.py check-specs --base main` (in the
standards repository: `python3 scripts/standards.py check-specs --base main`)
runs locally before every merge, and without `--base` on `main` after tagging.
It fails on:

- a `spec/` directory with specifications at the repository root (move them
  to `docs/specs/`);
- directory, slug, or version-number violations, entries other than version
  directories in a slug directory, missing required files, or an invalid
  `SPEC.toml`, including `kind` and `basis` violations;
- a `requirements.md` without a non-empty `## Security and data` section;
- in a draft, and with `--base` in a version that is not frozen there: an answer, a
  section of the summary, a promise, a required section, a proof, a view, or a drawing
  that is missing or breaks its format (`SPL-052` to `SPL-073`). Too many words are a
  warning;
- a frozen version whose files do not match `FREEZE.sha256`, or whose tag
  differs from its content;
- on a release commit (`GIT-035`), a frozen version without its tag. On other
  commits this is a warning, so that a tag that a person has yet to set does not
  stop other changes. With `--base`, the tag is checked only for versions already
  frozen there, since it follows the merge;
- a draft or frozen status that contradicts the presence of `FREEZE.sha256`;
- `CHANGES.md` missing, or not listing exactly the files that differ from the
  previous version;
- an interface catalog that is not `interfaces.toml`, `.yaml`, `.yml`, or
  `.json`;
- with `--base <ref>`: any change to a frozen version, or any deletion of a
  version directory, compared with `<ref>`.

It also checks the newest version of each slug against `SPL-047` to `SPL-049`:
broken references, requirements defined or worded twice, and size. A broken
reference or an ID defined twice is an error in a draft. Everything else is a
warning, because a frozen version changes only through the next one.

**SPL-046** A frozen version stays valid under the rules it was frozen with. A
version frozen before v5.0.0 needs no answers, summary, or views, and only the
sections of that time. A version without `kind`, frozen before v3.0.0 of these standards, reads as a
`feature` with an empty `basis` and needs no security and data section. A tag
that stored a version under `spec/<slug>/v<N>/` is compared by content. Every
new version meets all rules of this standard.

## Retired rules

- SPL-043: retired in v5.0.0; see `SPL-046`
- SPL-044: retired in v5.0.0; see `SPL-046`
- SPL-045: retired in v5.0.0; it was `MIG-002` since v3.0.0
- MIG-002: retired in v5.0.0; the migration from `spec/` is complete
- MIG-003: retired in v5.0.0; see `SPL-046`
- MIG-004: retired in v5.0.0; see `SPL-046`

## Agent briefing

> Kinds: `concept` → `architecture` → `feature`, linked by `basis` in `SPEC.toml`; a change
> starts at the highest. Self-sufficient `docs/specs/<slug>/vN/`: `[answers]` to the questions
> of `SPL-066` decide the parts of `summary.md` for the approver and the drawings (data, no
> Mermaid); *EARS* requirements with one owner, interface catalog, journeys, a proof per
> requirement, risks, open points. Freeze = approval, `FREEZE.sha256`, squash merge, tag; any
> change is `vN+1`. Cite `Spec: <slug>@vN`. Review all before a major release.
