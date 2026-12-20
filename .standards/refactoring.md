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

> Name the *Code Smells*, learn why code exists (*Chesterton's Fence*), secure
> behavior with characterization tests, apply *Refactoring Catalog* steps one
> at a time with green tests at every commit, use the *Mikado Method* for large
> changes, extract *Deep Modules*, limit scope by the *Boy Scout Rule* with
> cleanups in their own commit, and keep behavior changes out of `refactor:`
> commits.
