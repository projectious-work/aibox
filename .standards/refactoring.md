# Refactoring standard

## Purpose and scope

This standard defines how projectious.work software changes structure
without changing behavior: breaking up large files, extracting libraries
from monoliths, and paying down technical debt. It applies to every
refactoring larger than a local rename.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Principles

- **REF-001** Refactoring follows the *Refactoring Catalog according to
  Fowler*, including its Two Hats: behavior changes are separate work with
  their own review.
- **REF-002** The build and the test suite stay green at every commit.
- **REF-003** A refactoring has a named target, not a general urge to "clean up".

## Procedure

1. **REF-004** **Name the target.** State the *Code Smells* to remove and
   the catalog refactorings to apply.
2. **REF-005** **Know why the code is as it is** before removing a check, boundary, or
   oddity (*Chesterton's Fence*, `ARC-050`).
3. **REF-006** **Secure behavior first.** If existing tests do not cover the code at its
   public boundary, add characterization tests before changing structure.
4. **REF-007** **Move in small steps.** Each step is one catalog
   refactoring, done by its mechanics, followed by the affected test run.
5. **REF-008** **Larger changes use the *Mikado Method*.** Record the Mikado
   graph in the pull request or development note. Never leave the build broken
   while digging.
6. **REF-009** **Respect the target architecture.** Refactorings move code towards the
   [software architecture and code design standard](software-architecture-and-code-design.md),
   never across its boundaries in the wrong direction. Extractions produce
   *Deep Modules*, not shallow pass-through layers.
7. **REF-010** **Keep scope.** Clean up code you touch anyway (*Boy Scout Rule*); larger
   findings become explicit follow-up work.
8. **REF-011** **Commit cleanups separately.** A *Boy Scout Rule* cleanup goes
   into its own commit, separate from the change that motivated it (Two
   Hats, `REF-001`).
9. **REF-015** **Leave the existing tests alone.** From the commit that holds the
   characterization tests (`REF-006`) to the end, a refactoring SHOULD change no
   existing test. This command then lists nothing:
   `git diff --name-status <that commit> -- <test paths>`.
   - Where code moves or is renamed, its tests MAY follow, but only in names, imports,
     and paths, never in inputs or expected results. The pull request lists them.
   - If a step cannot get green without another change to a test, the step is undone
     and the reason reported. Either the step changed behavior, or the test checks an
     internal detail; a person decides which.

## Smells of agent-written code

**REF-016** Agent-written code SHOULD also be checked for these smells, which linters
find only in part. A smell is a reason to look, not a finding by itself.

| Smell | Sign | Usual step |
|---|---|---|
| Copied block | The same logic stands in several places with small differences | Extract Function, or use what the repository has (`ARC-081`) |
| Speculative generality | A parameter, setting, or layer that nothing uses | Remove it |
| Redundant guard | A check for a state that the types or an earlier validation rule out | Remove it; validation at a trust boundary stays (`ARC-026`) |
| Function that does everything | Reading, deciding, and writing in one function | Extract Function (`ARC-023`) |
| Modules only in name | Many small files that always change together or only pass calls on | Move or inline until a *Deep Module* remains |
| Code made for one test | A branch asks for exactly the input of a test and returns the expected result | Remove the branch and solve the general case (`VER-026`) |
| Commented-out code | Old code kept as a comment | Delete it; git keeps it |

## Commits and review

- **REF-012** Refactoring beyond Boy Scout cleanups (`REF-010`) happens on
  `chore/` branches; its commits use the `refactor:` type
  ([Conventional Commits](git-branching-and-releases.md#commit-messages))
  and contain no behavior change.
- **REF-013** Generated output, golden fixtures, and public contracts are unchanged by a
  refactoring. A diff in them is a behavior change and stops the refactoring.
- **REF-014** The pull request lists smells removed, refactorings applied, tests run, and
  deferred findings.

## Agent briefing

> Name the *Code Smells*, also those of agent-written code (`REF-016`); learn why code exists
> (*Chesterton's Fence*). Secure behavior with characterization tests, then leave existing tests
> unchanged (`REF-015`). Apply *Refactoring Catalog* steps one at a time, green at every commit;
> *Mikado Method* for large changes. Extract *Deep Modules*, limit scope by the *Boy Scout Rule*
> with cleanups in their own commit, and keep behavior changes out of `refactor:` commits.
