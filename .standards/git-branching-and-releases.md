# Git branching and release standard

## Purpose and scope

This is the branching standard for every projectious.work repository. It
defines how humans and AI agents develop, specify, release, and maintain
software.

The model is *GitHub Flow* with *Conventional Commits*: every change is made
on a short-lived branch from `main` and squash-merged back into `main`. The
company deviates from canonical *GitHub Flow* in five places only:

1. releases are cut on short-lived `release/*` branches (see
   [Releases and tags](#releases-and-tags));
2. specifications are written and frozen on `spec/*` branches before
   development (see [Specifications](#specifications));
3. supported older versions live on long-term-support branches `lts/*` (see
   [Long-term support](#long-term-support));
4. a spec-driven phase with separate acceptance-test and implementation tracks
   integrates them on a phase branch before it reaches `main` (see
   [Specifications](#specifications));
5. there is no CI: checks run locally before the merge (`VER-002`).

**GIT-001** This is the single company flow; repositories do not select
another branching strategy. Besides `main`, only `lts/*` lines are
long-lived; there are no development, pre-release, or release lines.

The linked
[software verification and release-engineering standard](software-verification-and-release-engineering.md)
governs the evidence, tests, artifacts, and post-publication checks required
before a merge or a tag.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Branches

| ID | Branch | Purpose | Lifetime | Merges into |
|---|---|---|---|---|
| **GIT-002** | `main` | Integrated, releasable history. | permanent | — |
| **GIT-003** | `feat/<name>` | A feature. | short | `main` or its `lts/*` line |
| **GIT-004** | `fix/<name>` | A bug fix, including a hotfix. | short | `main` or its `lts/*` line |
| **GIT-005** | `chore/<name>` | Everything else: refactoring, docs, tests, build, toolchain, dependencies. | short | `main` or its `lts/*` line |
| **GIT-006** | `spec/<name>-v<N>` | Drafting version N of a specification (`SPL-013`). | short | `main` |
| **GIT-007** | `<prefix>/<name>-tests`, `-impl` | Tracks of a spec-driven phase. | short | their phase branch `<prefix>/<name>` |
| **GIT-008** | `release/vX.Y.Z` | Preparing one release (`GIT-035`). | short | `main` or its `lts/*` line |
| **GIT-009** | `lts/vN` | A supported older major (or `lts/vN.M` for a minor line). | until end of support | never merged |

**GIT-010** `gh-pages` and other generated publishing branches are outside
this model: they are written only by their documented build command and never
developed on.

### Branch names

```text
<prefix>/[<issue>-]<slug>
```

- **GIT-011** `<slug>`: lowercase kebab-case, `[a-z0-9-]`, no further `/`.
- **GIT-012** Everything after `<prefix>/` (LTS token, ticket number, slug,
  and suffixes such as `-v2` or `-tests`) is at most 40 characters.
- **GIT-013** `<issue>-`: the tracking ticket number, when the repository
  tracks tickets.
- **GIT-014** Work for an LTS line starts the name with `lts<N>-` (for
  `lts/vN`) or `lts<N>.<M>-` (for `lts/vN.M`; the only place a `.` is
  allowed), so the merge target is visible.
- **GIT-015** `spec/` branch names, directories, and tags follow `SPL-012`
  to `SPL-014`.
- **GIT-016** `release/` names carry the exact version with `v`, including
  prereleases.

```text
feat/123-oauth-login
fix/null-crash-on-empty-config
chore/bump-go-1-24
spec/payments-api-v1
spec/123-payments-api-v2
release/v1.4.0
release/v2.0.0-rc.1
lts/v1
fix/lts1-123-null-crash        → PR into lts/v1
release/v1.4.1                 → cut from lts/v1
```

### Commit messages

**GIT-017** Commit messages and squash-merge titles follow *Conventional
Commits*. Types map to *Keep a Changelog* sections and to the *Semantic
Versioning (SemVer)* bump. Required attribution trailers follow the
repository's policy.

**GIT-018** Layout follows the *50/72 Rule*, with one deviation: a
squash-merge title MAY exceed 50 characters for type, scope, and
pull-request number, but never 72.

**GIT-019** Subject and body are written in the language of
`writing.surfaces.commits` in `standards.toml` (default: `writing.language`,
see the
[repository documentation standard](repository-documentation.md#writing-language));
pull-request titles and descriptions use `writing.surfaces.pull_requests`.
Conventional Commit types, scopes, and footer tokens such as
`BREAKING CHANGE:` and `Spec:` stay English; code identifiers follow
`RDO-008`.

**GIT-020** The squash-merge title MUST be a valid Conventional Commit whose
type matches the branch prefix:

| Branch prefix | Allowed squash-title types |
|---|---|
| `feat/` | `feat` |
| `fix/` | `fix`; `perf` when it corrects a regression; `revert` when it undoes a regression |
| `chore/` | `docs`, `refactor`, `test`, `build`, `style`, `perf`, `chore`, `revert` |
| `spec/` | `docs(spec)` |
| `release/` | `chore(release): vX.Y.Z` (`GIT-035`) |

**GIT-021** A breaking change keeps its branch prefix and carries `!` in the
squash title.

## Normal flow

**GIT-022** Every change runs the *GitHub Flow* cycle with these company
steps:

1. Fetch, then create the branch from the current tip of its target (`main`,
   or the `lts/*` line).
2. Rebase on or merge the target when the branch drifts.
3. Run the repository's documented verification on the branch head and put
   the result in the pull request.
4. Obtain approval as the repository's approval mode requires (see
   [Approval and merge authority](#approval-and-merge-authority)), then
   squash-merge.
5. Delete the branch.

**GIT-023** Documentation, tests, schemas, migrations, and release metadata
follow the same path as code.

### Keeping `main` green

**GIT-025** Verification runs locally or in the development container
(`VER-002`). After every merge the author verifies the merge commit on the
target branch.

**GIT-026** A red `main` or `lts/*` branch is fixed forward immediately,
before new work builds on it.

**GIT-027** `main` never carries an intentionally failing test; acceptance
tests written ahead of their implementation merge with it (`SDD-039`).

## Workflows

- **GIT-028** **Feature.** First freeze the affected specification versions
  in the order of `SPL-006` (for small changes in an active phase see
  `SDD-059`); then implement on `feat/`, citing
  `Spec: <slug>@v<N>`, following the
  [spec-driven cycle](spec-driven-development-cycle.md).
- **GIT-029** **Fix.** A short `fix/` branch that cites a specification
  version as `SPL-009` requires (`Spec: <slug>@v<N>`).
- **GIT-030** **Hotfix.** When production is broken, a `fix/` branch MAY land
  without a new specification version. Its pull request cites the
  specification version it restores (`Spec: <slug>@v<N>`) or opens a
  specification-gap ticket and cites it (`Spec-gap: <ticket>`). The
  follow-up, a specification version that states the corrected behavior or
  the ticket closed with the reason none is needed, is done before the next
  release of that line that is not itself a hotfix release.
- **GIT-031** **Cleanups.** Clean-ups of code the change touches anyway
  follow the [refactoring standard](refactoring.md) (`REF-010`, `REF-011`);
  their commits on the branch are typed `refactor` or `style`.

## Specifications

Specifications are written before development, following the
[spec-driven development cycle](spec-driven-development-cycle.md).

- **GIT-032** Specification versions follow the lifecycle of `SPL-035` to
  `SPL-039`: draft on a `spec/` branch, freeze, squash merge, tag.
  Implementation pull requests cite them as `SPL-039` requires.
- **GIT-034** A phase with separate acceptance-test and implementation
  tracks keeps them on `<prefix>/<slug>-tests` and `<prefix>/<slug>-impl`,
  where `<slug>` names the phase (its roadmap item), not a specification.
  The integration owner merges them (plain merge, no squash) into the phase
  branch `<prefix>/<slug>`, which squash-merges into `main` as `SDD-039`
  defines. Track branches are the only branches that do not target `main` or
  an `lts/*` line; the information barrier of `SDD-034` applies to them.

## Releases and tags

**GIT-035** A release branch contains no development. It holds exactly one
commit, `chore(release): vX.Y.Z`, which updates the changelog (its entry is
the source of the release description) and the version metadata. Roadmap
statuses change afterwards (`RMP-029`).

**GIT-036** A release follows these steps:

1. Create `release/vX.Y.Z` from the tip of `main`, or of the `lts/*` line for
   an LTS release.
2. Make the release commit and run the release gates of the
   [verification and release-engineering standard](software-verification-and-release-engineering.md);
   push the branch and open its pull request (`GIT-073`). For a public repository,
   the pull request contains the title and description of the GitHub release in the
   structure of `DOC-061`; other repositories SHOULD do the same.
3. After approval by a person, squash-merge the release branch. In a repository with the
   table `[checks]`, the message holds the proof of the checks (`VER-068`).
4. Tag the squash commit on `main` (or `lts/*`) with `vX.Y.Z` (`GIT-077`), then
   publish the release with the approved description.
5. Delete the release branch.

**GIT-037** If the release finds a defect, close the release pull request,
fix the defect through `fix/*`, and cut a new release branch.

**GIT-038** A version number is reused only if nothing was tagged or
published with it.

**GIT-039** Release tags MUST be annotated and SHOULD be cryptographically
signed. A published tag MUST never be moved or reused; a mistake is repaired
by a new version.

**GIT-077** Release tags, prereleases included, SHOULD be set with
`python3 .standards/standards.py release-tag` (in the standards repository:
`python3 scripts/standards.py release-tag`). The command finds the squash commit,
checks it against the approved commit and the rules of this section, in a repository
with the table `[checks]` also the proof of the checks. It records both in the annotated
tag and sets the tag in the clone. It replaces no approval (`GIT-074`).

1. Fetch: `git fetch origin --tags`, and the approved head of the release branch, at
   GitHub `git fetch origin refs/pull/<number>/head`.
2. `release-tag vX.Y.Z --approved FETCH_HEAD --approver <name> --channel <where>`.
   `--check` only checks. `--proof <file>` names the proof if the message lacks it.
   A release of an older line is tagged from a checkout of that line.
3. Push the tag with the command from the output. Where an agent may not push tags,
   a person runs steps 1 to 3 in their own clone.

**GIT-041** Prereleases use the same flow with a prerelease version, for
example `release/v1.0.0-rc.1`. Version ordering follows *Semantic
Versioning (SemVer)* 2.0.0:

```text
alpha.N < beta.N < rc.N < final
```

**GIT-042** Counters start at 1 and increase monotonically within each stage.
If tracked content changes after a release candidate, the next candidate gets
a higher number.

**GIT-043** A release candidate is deployed to integration or staging
environments only, never to production.

**GIT-044** The final release MUST NOT differ from its last accepted (tested)
release candidate other than in version metadata and changelog.

## Long-term support

**GIT-045** Create `lts/vN` only when a project commits to supporting major N
after `main` moves on. Branch it from the last `vN` release tag and document
its end of support.

- **GIT-046** Work on an LTS line follows the normal flow with the LTS branch
  as target: `feat/`, `fix/`, and `chore/` branches named `lts<N>-…`, and
  releases on `release/vN.Y.Z` cut from the LTS branch.
- **GIT-047** A fix that also applies to `main` lands on `main` first. It is
  then cherry-picked onto a branch from the LTS line with `git cherry-pick -x`
  and merged through the normal flow. If `main` no longer contains the
  affected code, fix directly on the LTS line and say so in the pull request.
- **GIT-048** Never merge `main` into an LTS branch or an LTS branch into
  `main`.
- **GIT-049** At end of support, delete the branch; tags and release
  artifacts remain.

## Approval and merge authority

### Approval modes

**GIT-050** Each repository declares who approves merges in `approval.mode`
of its `standards.toml`
([schema](schemas/repository-settings-v1.schema.json)). Without a
declaration, the mode is `owner`. "The owner" is the person accountable for
the repository.

| ID | Mode | Who approves a merge |
|---|---|---|
| **GIT-051** | `owner` (default) | The owner, for every merge. |
| **GIT-052** | `second-person` | A person listed in `approval.approvers` who is not the author. The author is the person who wrote the change or directed the agent that wrote it. |
| **GIT-053** | `pre-approved` | The owner, as in `owner`; except that an agent MAY merge without per-change approval a change that lies entirely in the classes listed in `approval.pre_approved`, is neither a deletion nor a release (`GIT-074`), and has every required check green. |

| ID | Pre-approvable class | The change contains only |
|---|---|---|
| **GIT-054** | `docs-only` | documentation text; not specifications (`docs/specs/`), decision records (`docs/adrs/`), agent instructions, or standards settings. |
| **GIT-055** | `dependency-patch` | a patch-level update of existing dependencies in manifests and lockfiles; no new dependency. |
| **GIT-056** | `test-only` | added or corrected tests and test data; no test removed, skipped, or weakened. |
| **GIT-057** | `formatting` | output of the repository's configured formatter, without behavior change. |
| **GIT-079** | `small-fix` | the correction of one defect, with a test that fails without the fix (`VER-072`) and the matching documentation and changelog entry; within the limits below. |

A `small-fix` restores behavior that is documented or evidently intended. It
changes at most 50 lines, added and removed, outside tests and documentation.
A change is not a `small-fix` if it:

- adds a feature, or changes intended behavior or a public interface;
- adds or updates a dependency;
- removes, skips, or weakens a test or check (`GIT-076`);
- changes a specification, a decision record, agent instructions, or
  standards settings; or
- leaves a security finding open, or asks someone to accept a risk.

**GIT-074** Two kinds of change always need a person's approval (the owner,
or a listed approver in `second-person` mode), in every mode (*Meaningful
Human Control*). They are the one-way doors of *One-Way Door / Two-Way Door
Decisions*:

- **deletions** of history or data that the repository cannot restore:
  force-pushes, deletion of `main`, `lts/*`, or a tag, and deletion of
  persisted data, also as part of a migration. Removing a file in a commit, a
  merged work branch, or a temporary file is not such a deletion; and
- **releases**, including `release/*` branches, release tags, and
  specification freezes.

Every other change follows `approval.mode`. A change that an agent cannot
assign with certainty to a pre-approved class is outside that class.

**GIT-075** A failing required check is a repair job, not an approval request
(`BUD-021`). An agent MUST NOT merge a change while a required check fails or
is unexpectedly skipped (`VER-001`). Only a person MAY decide to merge it
anyway, and that decision is recorded as an exception (`VER-042`). For a check of the
matrix (`VER-064`), the line `skipped` in the proof is this record (`VER-069`).

**GIT-076** Removing, skipping, or weakening a test or check is not a repair.
A change that does so MUST be approved by a second model that did not write
it, or by a person. This approval comes in addition to the one that
`approval.mode` requires. The command `change-review` lists the places where a
change touches a test or a check (`VER-048`). That a place is harmless is the
judgment of the reviewer, not of the author.

**GIT-059** Changes to the approval settings themselves (`approval` in
`standards.toml`, branch protection, rulesets) need the owner's approval in
every mode.

**GIT-060** The pre-approved classes are the only standing permission. They
never authorize anything outside the declared classes, and an agent that
merges under them records the class and the check results in the pull
request. `approval.pre_approved` counts as the explicit request of `WRK-003`
for those classes only.

### Approval channels

**GIT-061** A required approval is either a recorded pull-request review or
an explicit instruction from the approving person to the acting agent in the
current, auditable conversation.

**GIT-062** An agent that has verified source and target, reported the checks
and risks, and received approval MAY merge on the approver's behalf. It
records the approver and the channel in the merge or release evidence.

**GIT-063** Standing permission other than `GIT-060`, silence, an ambiguous
"looks good", or approval of a different revision, except under `GIT-078`, does
not authorize a merge.

**GIT-078** An approval MAY also cover later revisions of the same pull request
that only merge the target branch and resolve the conflicts, if the request for
approval said so. A resolution keeps the approved content of both sides. The
agent lists the resolved files in the pull request and runs the required checks
again. Any other change needs a new approval.

**GIT-064** A repository that uses conversational approval MUST NOT configure
a required review count that blocks the approved agent merge, unless the
owner deliberately adds a recorded review as a gate.

**GIT-065** An agent never bypasses a configured protection rule because
approval exists elsewhere. If the settings are stricter than the documented
policy, or the platform reports a missing review (such as GitHub's
`REVIEW_REQUIRED`), it stops and reports the mismatch; an administrator
bypass is never the routine path.

**GIT-066** Before acting, an agent reports the branch type, source, target,
and, for a release, the version; an unclear target is a stop condition.
Before merging, it asks for approval unless a valid approval of the exact
revision is recorded or the change is pre-approved (`GIT-053`). After
approval it may merge, tag, and continue the authorized release sequence;
host publication follows the
[host-phase standard](human-controlled-host-phase-execution.md).

### Pushing

**GIT-073** Agents push their own work branches (`feat/`, `fix/`, `chore/`,
`spec/`) without asking, and push a `release/*` branch to open its pull
request (`GIT-036`). Merging, and pushing to `main`, `lts/*`, or a tag,
require approval under the repository's approval mode (`GIT-050`).

## Protection and audit requirements

- **GIT-067** Repositories SHOULD protect `main` and `lts/*` with rulesets,
  which MAY require a recorded approving review, when several maintainers,
  external contributors, regulatory controls, or project risk warrant
  platform enforcement. Owner-operated repositories MAY omit them.
- **GIT-068** Whether enforced by the platform or by the documented agent
  workflow, prohibit force-pushes to `main`, `lts/*`, and `release/*`, and
  the deletion of `main` and `lts/*` except at end of support or through an
  explicitly approved recovery procedure.
- **GIT-069** Squash merge is the only merge method into `main` and `lts/*`.
- **GIT-070** Restrict tagging rights to the release role or its explicitly
  authorized automation.
- **GIT-071** Record every release as the
  [verification standard's release record](software-verification-and-release-engineering.md)
  defines it; fetch remote state immediately before ancestry and tag checks.

## History view

The standards ship a history tool. In a consuming repository run
`python3 .standards/git-graph.py --output git-graph.html` (in the standards
repository: `python3 scripts/git-graph.py --output git-graph.html`). It
writes one self-contained HTML page with three tabs: **History** (the commit
graph bottom to top, one commit per line with details, filters, multi-select,
and copy as text; it works for any merge strategy), **Releases** (all release
tags), and **Specifications** (every specification slug with its kind,
versions, and freeze tags). The page has the look of the theme that `theme.file` in
`standards.toml` names, else the neutral one. The tool reads the theme with the
`standards.py` beside it, so both files stay together.

On GitHub, Gitea, and Forgejo the page also shows the commits behind each squash
merge, even after the branch was deleted. The tool never fetches; get the commits
first with `git fetch origin '+refs/pull/*/head:refs/pull/*/head'`.

## Authoritative references

- [GitHub flow](https://docs.github.com/en/get-started/using-github/github-flow).
- [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/).
- [Git tag documentation](https://git-scm.com/docs/git-tag), including
  annotated and signed release tags.
- [git cherry-pick `-x`](https://git-scm.com/docs/git-cherry-pick).
- [Semantic Versioning 2.0.0](https://semver.org/).

## Retired rules

- GIT-033: retired in v3.0.0; see `SPL-039`
- GIT-024: retired in v3.0.0; see `GIT-066`
- GIT-040: retired in v3.0.0; see `VER-038`, `VER-039`, `VER-040`
- GIT-058: retired in v5.0.0; see `GIT-074`, `GIT-075`, `GIT-076`
- GIT-072: retired in v5.0.0; it was `MIG-001` since v3.0.0
- MIG-001: retired in v5.0.0; the migration from version lines is complete

## Agent briefing

> *GitHub Flow*, *Conventional Commits*, *50/72 Rule*: `feat/`, `fix/`,
> `chore/`, `spec/` from `main`; unclear target: stop. Squash-merge only with
> approval per `approval.mode` (owner, second-person, pre-approved classes);
> deletions and releases need a person; repair failing checks, never merge them.
> Specs first; fixes cite `Spec:`. `release/vX.Y.Z` holds only `chore(release):
> vX.Y.Z`; tag the squash commit. `lts/vN`: `main` first, `cherry-pick -x`.
