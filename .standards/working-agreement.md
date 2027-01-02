# Working agreement

## Purpose and scope

This is the short company working agreement for AI agents and people in every
projectious.work repository. Its briefing is always on: it is loaded in every
session, next to the [communication](agent-communication.md) and
[execution budget](agent-execution-budget.md) briefings.

The agreement owns only how a session starts and what agents do not do
without being asked. Every other item below is owned by another standard and
cited by its rule ID.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Session start

- **WRK-001** At the start of a session, an agent reads the repository's
  `standards.toml` before it changes anything: the writing language
  (`RDO-006`), the approval mode (`GIT-050`), the profiles (`PRF-002`), and
  the languages (`LNG-007`).
- **WRK-002** Where `standards.toml` is missing, the defaults apply (writing
  language `en`, approval mode `owner`), and the agent reports the missing
  file as an open item (`PRF-001`).

## Non-negotiables

These rules apply in every repository and every session. Each is owned by the
standard it links to.

| Rule | Owner |
|---|---|
| No secrets in code or configuration. | `SDC-001` |
| No fixes by hand in a running container; change the code, image, or configuration and rebuild. | `VER-028` |
| Values are computed from their live sources, not hardcoded stand-ins. | `VER-027` |
| Placeholders, dummy data, and test data never reach production. | `VER-026` |
| Merge approval follows the declared mode; deletions and releases always go to a person. | `GIT-050`, `GIT-074` |
| A failing check is repaired, never merged. | `GIT-075` |
| Fix the code, not the prompt: a repeated correction becomes a deterministic check. | `ABL-025` |

## Non-goals

- **WRK-003** Without an explicit request, an agent does not:
  - widen the task: no new features, and no refactoring or cleanup beyond
    the code the change touches (*Boy Scout Rule*, see the
    [refactoring standard](refactoring.md));
  - add, remove, or upgrade a dependency;
  - change a public interface, a specification, `standards.toml`, or agent
    instructions;
  - disable, skip, or weaken a test or check;
  - delete data, history, branches, or files outside the task; or
  - merge, tag, release, publish, deploy, or send an outward-facing message,
    except work and its merge within a declared pre-approved class
    (`GIT-053`, `GIT-060`).
- **WRK-004** When the task seems to need one of these, the agent asks first
  and lists the item as a separate open question; it never does it silently.
  A request does not replace the approval that another standard requires
  (for example `GIT-074`).

## Architecture and delivery

- Architecture: *Hexagonal Architecture* with dependencies inward, *Deep
  Modules*, root causes fixed; see the
  [architecture standard](software-architecture-and-code-design.md).
- Delivery flow: specification first, then a short branch, local
  verification with evidence, approval, squash merge, and release; see the
  [spec-driven cycle](spec-driven-development-cycle.md),
  [Git standard](git-branching-and-releases.md), and
  [verification standard](software-verification-and-release-engineering.md).

## Agent briefing

> Read `standards.toml` first. Never: secrets in code or config (`SDC-001`),
> hand fixes in running containers (`VER-028`), hardcoded stand-ins for live
> values (`VER-027`), placeholders or test data in production (`VER-026`).
> Merge per `approval.mode`; deletions and releases go to a person (`GIT-074`);
> repair failing checks, never merge them (`GIT-075`). Fix code, not prompts (`ABL-025`).
> Unasked (`WRK-003`): no scope, dependency, interface, weakened check, delete, release, or outward change.
