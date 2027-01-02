# Software verification and release-engineering standard

## Purpose and scope

This standard defines the evidence required to integrate, release, and publish
projectious.work software. The
[Git branching and release standard](git-branching-and-releases.md)
defines branches, merges, and tags; this document defines what must be
proven about the exact commit and artifacts at each gate.

**VER-001** Repositories document the verification checks that apply to them. A
skipped non-applicable check is explicit (`PRF-036`); an unexpected skip in a required
gate is a failure.

**VER-045** A gate that checked nothing has not passed. A required gate MUST
report how many items it selected, for example tests, files, or records. Zero
items, such as after a wrong test filter, MUST count as a failure unless the
reason is recorded.

**VER-002** The company has no CI: every gate in this standard runs locally
or in the development container, and its evidence comes from that run. A
repository contains no `.github/workflows/` directory and no other
project-authored CI pipeline. Repository-host settings, such as dependency
alerts or the Pages source, are not CI.

**VER-003** Repositories requiring native-host, container-engine, signing, or publication
authority also apply the
[human-controlled host-phase execution standard](human-controlled-host-phase-execution.md).

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Release identity and chain of custody

**VER-004** Every release has one immutable identity: source tree, version,
channel, configuration, dependency locks, toolchain, declared inputs, and
distribution targets, as applicable, plus the digests of its artifacts.

**VER-005** The candidate freezes after its final mutable step and before
authorization, signing, attestation, or publication. A material change after
the freeze creates a new candidate and invalidates downstream evidence. A
check, approval, signature, or receipt is reused only when it is bound to the
unchanged subject it assessed.

**VER-006** A release moves forward only: preparation, freeze, production,
verification, authorization, distribution. Projects MAY rename or combine
inseparable steps but MUST keep this order and the invalidation of `VER-005`.
Missing, stale, contradictory, ambiguous, or mismatched evidence stops the
release.

**VER-007** Evidence names the producer, verifier or approver, and publisher,
even when one person or tool holds several roles. Higher-risk releases SHOULD
separate them further or use distinct credentials, as the threat model
decides.

## Test layers

**VER-008** Tests are organized in these layers:

| Layer | Purpose |
|---|---|
| Unit | Prove pure behavior and edge cases quickly. |
| Component | Prove collaboration behind one boundary with controlled dependencies. |
| Black box | Prove public behavior from outside implementation internals. |
| Integration | Prove supported dependency, protocol, platform, or tool contracts. |
| Disposable end to end | Prove a complete real workflow with explicit credentials, cost, isolation, and cleanup. |

**VER-009** Higher layers are smaller than lower layers (*Testing Pyramid*).
End-to-end tests do not replace focused negative, boundary, and failure-path
tests.

**VER-010** Unit and component tests follow *TDD, Chicago School*. Test
doubles (named per *Test Double (Meszaros)*) replace only ports to external
systems, time, and randomness.

**VER-011** Default local tests MUST be deterministic, offline,
credential-free, parallel-safe, and isolated from real user state (developer
home, locale, and mutable global state). External
integration and live tests are opt-in and declare prerequisites.

**VER-012** Logic with a large input or state space (parsers, encoders,
state machines, numeric or date logic, merge and diff algorithms) SHOULD
have tests by *Property-Based Testing* in addition to example-based tests; failing cases
found that way become permanent regression examples.

**VER-044** Parsers, decoders, and archive readers of untrusted input MUST
have fuzz tests or tests by *Property-Based Testing*. Crashing inputs become
permanent regression examples.

**VER-047** Tests of critical code SHOULD be checked with mutation testing: a
tool builds small faults into the code, and at least one test must fail for each.
Code is critical when an unnoticed fault breaches security, loses or corrupts
data, or causes a wrong payment.
- The run covers the changed critical code, not the whole repository.
- A fault that no test finds leads to a new test, or to a note why it does not
  change the behavior.
- The score is evidence for the review. It is not a gate with a fixed threshold.

**VER-013** Distributed or concurrent protocols (replication, locking,
cross-device notification, retry and ordering guarantees) MAY be specified
and model-checked with formal methods, for example TLA+; the model lives with
the code, and its checked properties are cited in the evidence.

Feature flags are tested in both states; that rule is owned by the
[architecture standard](software-architecture-and-code-design.md) (`ARC-040`).

## Review the proof, not the diff

- **VER-014** Every change carries its verification evidence in the pull
  request: the commands run and their results, screenshots or recordings for
  user-interface changes, and diagrams where they make a structure or flow
  checkable.
- **VER-015** Reviewers check the evidence first: does it exist, does it
  cover the change and its risk, and does it belong to the exact revision.
  They read the diff to judge what the evidence cannot show. A change without
  evidence is returned unreviewed.
- **VER-016** For user-interface work, agents drive the running application
  themselves (for example through browser developer tools or a test driver),
  check the result against the specification, and attach what they observed.
  An agent that cannot run the application says so; it does not claim the
  change works.

### Review of a code change

A security review follows its own steps (`SEC-020`) and keeps every finding
(`SEC-024`). For every other review of a code change:

- **VER-048** The review SHOULD account for each changed file. The list comes from
  git, not from the reviewer:
  `git diff --name-status --no-renames --ignore-submodules=none <base>...<head>`.
  Each file ends as reviewed, or as skipped with a reason, such as "generated from X".
  The result names the reviewed commit and the counts. A long change is read in groups
  of files that belong together.
  - The command `change-review --base <ref>` of `.standards/standards.py` prints this
    list as a record to fill in, with room for findings, questions, and changed behavior.
    With `--check <record>` it fails while a file has no answer. Reviewers SHOULD use it.
  - The record also lists each place where the change touches a test or a check, in all
    languages with a guide: a test that was removed, skipped, or changed, fewer assertions,
    changed settings of a check, a new comment that silences a finding, and a file that was
    too large or no UTF-8 text and so not read. The reviewer, not the author, answers each with `harmless` and a reason, or `approved` with a reason
    and a name (`GIT-076`). The command compares text and does not say that a test got weaker.
  - It cannot see: a test that was weakened without a removed line; code outside the test
    files that makes a test pass; a script that the entry point calls under another name; a
    rule inside a preset of a linter; a mark that takes the place of an equal one in the same
    file; a style of tests or settings that `safeguards.toml` does not know; and a change of
    that file itself.
  - The record goes with the proof of the pull request (`VER-014`) and is not committed.
    After a fix, `--base` can name the last reviewed commit.
- **VER-049** The reviewer SHOULD also read what the diff does not show: the callers of
  each function whose signature, result, or behavior changed, and the tests that cover
  it.
- **VER-050** A finding SHOULD name the place and a concrete case: which input or state
  leads to which wrong result. A doubt without a case is written as a question and
  blocks nothing.
- **VER-051** Where findings are checked a second time, by an agent or a person, one
  SHOULD be dropped only when it is refuted, with the reason. "Not confirmed" keeps it:
  a wrong finding costs a minute, and a lost one is never seen again.
- **VER-052** The review SHOULD list changed behavior that users or callers notice
  apart from the findings, with before and after, also when the change is intended.
- **VER-053** A review of agent-written code SHOULD look for the smells in `REF-016`. In
  a refactoring it SHOULD also check that existing tests are unchanged (`REF-015`).

## Checks built from the standards

A rule that stands only in text can be overlooked. A program finds the same violation
every time, whatever the model and whatever `AGENTS.md` says. This section leads from the
standards and the settings of a repository to checks that fit exactly this repository. It
carries out `ABL-025`, `ABL-026`, and `ARC-070`. The `s-project-checks` skill carries
these rules.

- **VER-054** A green run proves only what the checks cover. Each run SHOULD be reported
  with the list of `VER-056`, and it MUST NOT be reported as conformity with the
  standards.

### Procedure

- **VER-055** Choose the rules. Read `standards.toml` with its exceptions, the standards
  that apply, and the documented architecture. Start with about five rules that this
  repository has broken before, or whose violation is expensive, and that a program can
  decide. A person can name others.
- **VER-056** Keep a list in the repository, next to the checks, with one line for each
  chosen rule:
  - its ID, and the check that covers it;
  - how the rule is read here: what counts as a violation, and what is allowed; and
  - what the check cannot see, and who judges that part.

  Write the line before the check. Where the rule leaves its strictness open, the check
  takes the mildest reading that still serves the rule, and the line says so. A stricter
  reading is a decision of a person.
- **VER-058** For each rule that is still open, take the first of these that decides it:
  1. a check that `standards.py` already has;
  2. the compiler, the type checker, or the linter of the language guide, with a setting;
  3. a small program of the repository's own that uses only the standard library or a
     parser that is already installed.

  A further tool SHOULD be added only where the program would have to rebuild a compiler,
  a browser, a secret scanner, or vulnerability data. It then follows `SSC-001` and
  `SSC-032`.
- **VER-061** Go through every finding of the first run in the real code. A wrong one
  repairs the check. A right one becomes a repair or a ticket, or it needs an exception
  (`PRF-005`); it is never listed as a place where the check is wrong. The report keeps
  violations of a rule apart from proven defects.
- **VER-062** Only then does the check join the local fast gate (`VER-017`) and may block
  a merge. The command stands in `AGENTS.md`. From then on `GIT-076` protects the check
  against weakening. When a new release of the standards is installed, compare the list
  with the changed rules.

## Checks for each step

A quick fix for an older line does not need what a release needs. This section says which
checks belong to which step, how a repository changes that, and how it shows what ran.
Setting it up is recommended, not required.

- **VER-063** There are five occasions. The branch that receives the change decides, and
  whether it is a release:

  | Occasion | When |
  |---|---|
  | `push` | A push of a work branch (`feat/`, `fix/`, `chore/`, `spec/`, or a track branch) |
  | `merge` | A work branch into `main` |
  | `merge-lts` | A work branch into `lts/*` |
  | `release` | `release/*` into `main`, prereleases included |
  | `release-lts` | `release/*` into `lts/*` |

- **VER-064** The matrix below, `checks.toml` of the bundle, says which checks an occasion
  needs. `always`: the check runs. `changed`: it runs if the change touches its subject.
  `never`: it is not asked for. A star marks the core (`VER-066`).

  | Check | `push` | `merge` | `merge-lts` | `release` | `release-lts` |
  |---|---|---|---|---|---|
  | `secrets` | always* | always* | always* | always* | always* |
  | `lint` | always | always | always | always | always |
  | `tests` | changed | always* | always* | always* | always* |
  | `standards` | never | always | always | always | always |
  | `docs` | never | changed | changed | always | always |
  | `risk` | never | changed | changed | always | always |
  | `compatibility` | never | changed | always | always | always |
  | `dependencies` | never | changed | changed | always* | always* |
  | `platforms` | never | never | never | always | always |
  | `performance` | never | never | never | changed | changed |
  | `build` | never | never | never | always | always |

  In a repository with the table `[checks]`, `VER-017`, `VER-018`, and `VER-020` ask only
  for the checks in force. Each of their duties belongs to one check, and a duty that is
  missing here remains:

  | Check | Duties |
  |---|---|
  | `secrets` | Search for credentials (`SDC-001`) |
  | `lint` | Formatting, static analysis, types |
  | `tests` | Unit, component, contract, and schema tests |
  | `standards` | The repository's own checks (`VER-062`) and `standards.py check` |
  | `docs` | Documentation build, links, migration guides, maintained examples, generated references, golden output, changelog, and roadmap |
  | `risk` | Black-box, integration, concurrency, race, fuzz, security, and migration tests as the changed risk asks; at a release also the evidence for public extension contracts |
  | `compatibility` | Public interfaces against the last release of the line |
  | `dependencies` | Licences and known vulnerabilities |
  | `platforms` | The complete matrix of versions and platforms, with the lowest and highest supported version of each dependency |
  | `performance` | A measurement against the last release of the line |
  | `build` | Artifacts for each release target, installed and started |

- **VER-065** A repository SHOULD have the table `[checks]` in `standards.toml`. `runner`
  names its entry point (`VER-067`). `preset` is `standard`, the matrix above, or `light`
  for small projects. A table for each occasion changes single values:

  ```toml
  [checks]
  runner = "scripts/check"

  [checks.push]
  tests = "always"

  [checks.release]
  docs = "changed"
  ```

  `python3 .standards/standards.py check-plan` prints the values in force, with an occasion
  only the checks that are due. With `--base <ref>`, the branch that the change goes to, the
  stronger value of both sides applies to each check, so a change passes a check once more
  before it switches it off, and the output names it.
- **VER-066** The core is always due. Another value for it does not apply without an
  exception to this rule (`PRF-005`), and one exception opens the whole core, so its reason
  names the check. Every other value is free. In the core, a check that found nothing to
  check has not passed; only `dependencies` may be empty, with a reason.
- **VER-067** The entry point is a program of the repository that runs the checks:
  1. It is called as `<runner> <occasion> [--base <ref>]`, asks `check-plan` for the checks,
     with `--base` except for `push`, and holds no copy of the matrix. Each
     `--skip <check> <name> <reason>` leaves out one check (`VER-069`). Without `--base`, it
     takes the branch that the occasion goes to: the main branch of the remote, or the nearest
     `lts/*` branch, and the commit before `HEAD` if that branch already contains `HEAD`. If
     the remote does not have the branch yet, it compares with nothing and says so.
  2. It ends at the first failure with an exit status other than 0, and prints no proof
     then.
  3. It fails if a check selected nothing and there is no reason (`VER-045`).
  4. Except for `push`, it refuses to start while the work tree differs from the commit,
     untracked files that are not ignored included, because a proof names a commit.
  5. After success it prints the proof on standard output and everything else on standard
     error. For `push` it prints no proof.
  6. It reports a check as `not-applicable` only by a condition that is written in it, never
     by the judgment of the agent that calls it.
- **VER-068** The proof names the occasion, the tree (`git rev-parse HEAD^{tree}`), and one
  result for each check that is due:

  ```text
  Checks: merge 2b36a333f6a7107a092cd1160afb39dc8bfb1a08
  Check: secrets passed 312
  Check: lint passed 96
  Check: tests passed 418
  Check: standards passed 7
  Check: docs skipped by Dana: the link checker is broken, ticket 88
  Check: risk not-applicable: no file of an adapter changed
  Check: compatibility passed 12
  Check: dependencies passed 0: the project has none
  ```

  A number has at most nine digits and no leading zero, and 0 needs a reason. A name and a
  reason have 1 to 200 printable characters on one line, and a name holds no colon.

  Save it outside the repository. It goes into the pull request and into the message of
  the squash commit. An agent merges only after
  `check-plan <occasion> --base <target branch> --proof <file>` accepted it. If the target branch moved, so that the merged files differ, the checks of
  the occasion run again on the merged commit (`GIT-025`), and the new proof goes into a
  comment of the pull request. After the merge, `--base` names the commit before it. The proof
  shows gaps; it cannot show whether a check really
  ran.
- **VER-069** Only a person decides that a check is skipped once, with a reason. The line in
  the proof is the record that `GIT-075` asks for, and it holds for this one merge or
  release. `secrets` cannot be skipped, and at a release no check of the core,
  unless an exception to `VER-066` changed its value. The name
  stays in the history for good, as public as the repository; a role is enough.
- **VER-070** A `pre-push` hook SHOULD call the entry point with `push`. Keep it in the
  repository, for example in `.githooks/`; each clone activates it once with
  `git config core.hooksPath .githooks`. It is a help, not a lock: `git push --no-verify`
  bypasses it.
- **VER-071** A repository MAY report the result to its git host, for example as a commit
  status, and require it there before a merge. The checks still run locally, so this is no
  CI (`VER-002`).

## Verification gates

### Local fast

**VER-017** Every change passes:

- formatting and static analysis applicable to the language;
- unit and focused component tests;
- contract/schema and maintained-example validation;
- documentation checks affected by the change.

### Change-risk

**VER-018** Local-fast evidence plus checks selected from changed risk: black-box,
integration, concurrency, race, fuzz smoke, security, migration,
compatibility, performance, and platform tests.

**VER-019** Impact selection retains a mandatory core and starts from a reviewed universe
of conditional surfaces. Evidence records comparison provenance and proves a
complete partition: every surface is either selected by a deterministic
trigger or skipped with a reason. A publisher revalidates that partition.

### Release preparation (`release/*` pull request)

**VER-020** A release pull request passes:

- the complete supported test and compatibility matrix, including the
  lowest and highest supported version of every declared dependency range;
- dependency, license, vulnerability, and secret review;
- schemas, examples, generated references, and golden output;
- documentation build, links, migration, changelog, and roadmap consistency
  (`done` items match the release scope);
- clean-room or integration evidence for public extension contracts;
- builds for every supported release target.

### Candidate artifacts

**VER-021** Tests run against the exact candidate artifacts where practical, not only the
source tree. Candidate evidence records toolchain versions, skips, reruns,
platforms, and sanitized external-system evidence.

**VER-022** Readiness evidence MAY replace a nested run that would widen the
outer trust boundary without proving a release claim. The full nested run is
required when its inputs changed or the release claims that boundary.

### Published release

**VER-023** Download artifacts from the publication surface and independently verify
checksums, signatures or attestations, SBOM presence, installation, version,
help, and a minimal workflow. Publication is incomplete until verification
succeeds or the release is explicitly declared failed.

**VER-024** Validation, publication, and post-publication verification are
separate facts. An upload, tag, deployment, or HTTP response alone does not
prove the release complete; evidence binds the public result to the approved
candidate and checks the claims of every publication surface.

**VER-025** Distribution is idempotent and resumable where the destination
permits it. Recovery first reconciles remote state (tags, records, uploads,
packages, sites, verification) against the release identity: matching
immutable work is reused, missing steps resume, conflicts fail closed, and
existence alone never proves identity. Recovery MUST NOT rebuild, reapprove,
or re-sign unchanged artifacts because publication was interrupted.

## Implementation integrity

- **VER-026** Product code and production systems contain no dummy, test,
  seed, demo, sample, or placeholder data or implementations. Unfinished
  functionality is either not exposed or shows an explicit
  not-yet-implemented state that its interface contract defines, never a
  fake result. A machine interface with a closed set of
  result or error codes does not expose unfinished operations unless that set
  defines a not-implemented code.
- **VER-027** Values are computed from their live sources, not hardcoded stand-ins.
- **VER-028** Problems are never fixed by hand inside a running container. Change the code,
  image, or configuration, then rebuild the container or volume, so the fix is
  reproducible and reviewed.

Test doubles and fixtures remain legitimate inside test code.

## Regression, isolation, and reliability

- **VER-029** Every confirmed defect adds or identifies permanent regression
  coverage.
- **VER-072** The author SHOULD run the test of a fix against the code without the fix,
  and the pull request SHOULD show both results: it fails without the fix, for the reason
  that the defect describes, and passes with it. A test that also passes without the fix
  proves nothing. If the old state cannot be run, the pull request says why.
- **VER-030** A user-visible defect has a public-boundary assertion when
  feasible.
- Security defects add the permanent negative test that `SEC-025` requires.
- **VER-032** Tests use temporary roots and controlled environments.
- **VER-034** Flaky tests are defects. Quarantine is a time-boxed exception
  (`PRF-036`) and requires an owner, issue, scope, and expiry; silent retry-until-green is prohibited.
- **VER-035** Coverage is a risk signal, not a universal percentage target.
- Cache reuse never waives validation; it follows `SSC-021` and `SSC-022`.
- **VER-037** Security-relevant operator interfaces receive structural rendering tests in
  addition to semantic event tests. Layout remains unambiguous at narrow and
  wide sizes. `HCP-027` lists the checks for host-gated operator gates.

## Release artifacts and provenance

**VER-038** Releases originate from clean worktrees. The annotated release
tag is created on the squash commit, and its tree MUST equal the approved
candidate tree. Repositories publish the artifacts appropriate to their
application profile plus:

- source/tag reference;
- human-curated release notes; and
- installation and verification guidance.

Checksums, SBOMs, and signatures or attestations follow the
[software supply-chain standard](software-supply-chain.md#release-supply-chain)
(`SSC-013`, `SSC-014`).

**VER-039** Build metadata (`SSC-013`) also identifies the product version and
the supported contract versions.

## Release record

**VER-040** The release record includes the release-branch commit, squash commit, tag,
approved tree, target branches, intended version,
approvals, checks, tool versions, artifacts, hashes, warnings, and
post-publication verification. Warnings requiring judgment are acknowledged
explicitly; release gates fail closed on errors.

**VER-041** The record preserves distribution destinations and receipts, and
lets a reader reconstruct what consumers received, from which inputs, and
under whose authorization. Failed, skipped, waived, or
incomplete gates keep their real outcome and rationale.

**VER-042** Emergency paths are explicit, attributed, scoped, time-bounded,
reviewed, and backed by documented compensating controls; they never silently
weaken release identity or evidence.

**VER-043** Repositories select assurance controls according to release risk and document
each applicable control as passed, not applicable, or covered by an exception
(`PRF-036`). No company-wide phase count, registry, signing
product, or implementation language is required.

## Retired rules

- VER-031: retired in v3.0.0; see `SEC-025`
- VER-036: retired in v3.0.0; see `SSC-021`
- VER-033: retired in v3.0.0; see `VER-011`
- VER-057: retired in v5.4.0, no benefit measured; see `VER-058`
- VER-059: retired in v5.4.0, no benefit measured; see `VER-061`
- VER-060: retired in v5.4.0, no benefit measured; see `VER-056`

## Agent briefing

> Every change carries its proof (commands and results, screenshots for UI; drive the running app).
> Code review: each changed file from git reviewed or skipped with a reason; findings name a
> concrete case (`VER-048`). Gates run locally (no CI); an empty one fails. The test of a fix fails
> without the fix (`VER-072`). With `[checks]` in `standards.toml`, `check-plan` names the checks
> due; their proof goes into the squash message (`VER-068`). Verify candidate artifacts, then what
> was published.
