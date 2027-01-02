# Standard design

Attribution: see ATTRIBUTION.md.

## Purpose and scope

This standard is the meta-standard of the bundle: it defines how a standard is
written, numbered, kept, versioned, and authored. It applies to every standard
in the bundle, including itself. It owns the rule-ID format, the use of RFC
2119 keywords, Semantic Anchors, agent briefings, generated skills, the owner
of a topic, the lifecycle and versions of standards, and the kinds of
standards with their required sections. It owns no domain rule.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Rule IDs

Rule IDs let reviews, findings, exceptions, and mappings cite one rule
exactly.

- **STD-001** Every normative rule has a stable ID `<PREFIX>-<NNN>`, for
  example `STD-001`. The prefix has two to four capital letters, is owned by
  exactly one standard, and is listed in the prefix table of the bundle's
  `README.md`. `NNN` has three digits. Language guides use
  `LNG-<LANG>-<NNN>`.
- **STD-002** An ID is defined by writing it in bold at the start of the
  rule's list item or paragraph, or in the `ID` column of a rule table. Each
  ID is defined exactly once, in the file that owns its prefix. A reference
  writes the ID in code format, and every reference resolves to a defined or
  retired ID.
- **STD-003** Every normative statement of a standard has an ID, wherever it
  stands, including a binding sentence in `## Purpose and scope`. Descriptive
  text, informative examples, references, and the `## Agent briefing` carry no
  IDs. One ID covers one decision.
- **STD-004** IDs are assigned in reading order when a standard is first
  numbered, and are never renumbered or reused. A rule keeps its ID while its
  intent is unchanged; a rule with a new intent gets a new ID.
- **STD-005** A removed rule is listed under `## Retired rules` in the
  standard that owns its prefix, as
  `- <ID>: retired in vX.Y.Z; <reason or successor ID>`. A retired ID is never
  defined again. When a whole standard is removed, the standards it served list
  its retired IDs.
- **STD-006** A rule whose ID changes for a reason other than retirement
  lists the old IDs in a `## Former rule IDs` table with the columns
  `Former ID` and `Rule ID`. References to former IDs stay resolvable.
- **STD-007** The checker verifies format, uniqueness, prefixes, references,
  and retirements. A change to a standard passes
  `python3 scripts/standards.py sync --check` in the standards repository
  before it is merged; a consuming repository runs
  `python3 .standards/standards.py check`.

## Normative language

- **STD-008** A rule uses MUST, MUST NOT, SHOULD, and MAY in capitals with the
  meaning of RFC 2119. Lowercase forms are ordinary prose. A rule states one
  decision that a reader can check.

## Semantic Anchors

- **STD-009** A term in *italics* is a Semantic Anchor of the catalog the
  bundle names. Its canonical meaning applies, and a standard states only
  where it deviates. The catalog is pinned to one commit; adopting a later
  revision is a change of the standards. A standard MAY use the short form of
  a catalog title when the short form is unambiguous.
- **STD-010** A standard that uses an anchor carries one line that links the
  catalog at the pinned commit, as the line under `## Purpose and scope`
  above does.

## Agent briefings

- **STD-011** Each standard ends with `## Agent briefing`, the binding
  summary that is loaded into agent context. It is a quoted block of at most
  six lines and 80 words, except the briefings that the manifest lists as
  long. It contains no rule definitions. Briefing, skill, and full standard
  form three levels of *Progressive Disclosure*.
- **STD-012** Skills are generated from the standards; a generated file is
  never edited by hand. A skill is named `s-<function>`, and its description
  has at most 40 words that say what the skill does, when to use it, and when
  not to: a clause `Not for <topic> (s-<other>)` names the skill to use
  instead. The always-on words of all briefings and descriptions stay within
  the limit of the manifest.

## One owner per topic

- **STD-013** Each topic has one owning standard (*MECE Principle*). Other
  standards link to it or cite its rule IDs instead of restating the rule
  (*DRY (Don't Repeat Yourself)*). Before a rule is written, the author
  searches the bundle for its topic.
- **STD-014** A standard depends on no external process tool or agent
  framework. A repository MAY use such tools in addition; a standard never
  requires one.
- **STD-015** A standard states defaults. A choice that differs between
  repositories is declared in the repository's settings file, not in the
  standard.

## Lifecycle of a standard

- **STD-016** A decision that is not yet made is written as a placeholder
  `{{decide: <question>}}`, in the prose of a standard or in a string of
  `bundle.toml`. The checker lists every placeholder as an open item and
  ignores code spans, fenced code, and TOML comments. A bundle is released
  only when no placeholder remains.
- **STD-017** Every change to a standard has an entry under `## [Unreleased]`
  in `CHANGELOG.md`, and reaches a consuming repository only by a release and
  a reinstall. A consuming repository never edits a vendored standard.
- **STD-018** A rule is removed only by retiring it (`STD-005`). A rule whose
  intent changes is replaced by a new rule with a new ID, and the old ID is
  retired.
- **STD-026** Before a rule is changed or retired, its author SHOULD run
  `standards.py impact <rule ID>` and check every place in the list. The change
  updates the places that no longer fit.

## Versions of the standards

- **STD-019** The standards are released as `vX.Y.Z` tags under *Semantic
  Versioning*, with a changelog in the form of *Keep a Changelog*.
- **STD-020** A change of wording, links, or examples that leaves every rule's
  intent unchanged is a patch. A new rule, or a change to a rule, is at least
  a minor version. A rule that products must newly act on, or a renamed or
  removed file, is a major version.

## Kinds of standards

Each standard has exactly one of the seven kinds below.

| Kind | Required sections in order | Placement |
|---|---|---|
| `practice` | `Purpose and scope`, `Principles`, `Rules`, `Verification`, `Agent briefing` | skill group or on-demand skill |
| `process` | `Purpose and scope`, `Cycle`, `Roles and approvals`, `Evidence`, `Agent briefing` | skill group or on-demand skill |
| `layout` | `Purpose and scope`, `Layout`, `Names`, `Validation`, `Agent briefing` | skill group or on-demand skill |
| `interface` | `Purpose and scope`, `Interface`, `Errors and exit codes`, `Compatibility`, `Agent briefing` | skill group or on-demand skill |
| `policy` | `Purpose and scope`, `Policy`, `Responsibilities`, `Exceptions`, `Agent briefing` | skill group or on-demand skill |
| `always-on` | `Purpose and scope`, `Behaviour`, `Agent briefing` | always-on entry of the manifest; no skill |
| `language` | `Purpose and scope`, `Style sources and toolchain`, `Verification commands`, `Libraries`, `Rules`, `Agent briefing` | `languages/<language>.md`, covered by a glob; no own skill |

- **STD-021** A standard of kind K starts with `## Purpose and scope`,
  contains the `##` sections of its row in the table, in that order, and ends
  with `## Agent briefing`. A standard MAY add `###` subsections anywhere and
  further `##` sections between the required ones. It adds none before
  `## Purpose and scope` and none after `## Agent briefing`, except
  `## Retired rules` and `## Former rule IDs`.
- **STD-022** A standard is registered in the manifest once, according to its
  placement in the table, and its prefix is listed in the prefix table of the
  bundle's `README.md`. A standard that no skill, always-on entry, or glob
  covers is an error.
- **STD-023** A standard for a managed folder (kind `layout`) states, each in
  the section where the kind puts it: the folder's path and its required
  fields and lifecycle in `## Layout`, the file-name pattern in `## Names`, and
  the validation, that is, what checks the folder and how, in `## Validation`.

## Authoring a standard

- **STD-024** A change moves along the chain idea → roadmap item → concept →
  architecture → feature or fix, as the repository's specification chain
  standard defines it. The procedure of a standard starts at the idea. A
  small standard needs no concept or architecture specification; a large one
  follows the chain, and the steps below map to it.

### Procedure

**STD-025** A new standard, or a change of the rules of an existing one,
follows these five steps in this order. A step starts when the result of the
previous step exists.

1. **Brief or concept**: begin with the idea.
   - Search the ideas folder for an idea behind the standard: `docs/ideas/`,
     unless the repository's specification chain standard names another
     folder. Compare the titles and sources of all ideas.
   - If no idea exists, record one before any other step: a file
     `<YYYY-MM-DD>-<slug>.md` with the front matter fields `title`,
     `status: open`, `recorded`, and `source`.
   - Before the brief is written, the idea must be adopted: `status: adopted`
     and `roadmap` naming a roadmap item. An adopted idea becomes a roadmap
     item before any specification or standard text exists. A `declined` or
     `superseded` idea stops the procedure.
   - Then write the brief: problem, audience, scope, non-goals, and sources,
     on one page, or a concept specification for a large standard. Later steps,
     commits, and the changelog entry cite the roadmap item.
2. **Outline or architecture**: choose the kind from the table of
   `## Kinds of standards`, the prefix, the file name, and the placement.
   Search the bundle for every topic of the brief and name the owner of each;
   a topic that has an owner is linked, not restated. List the sections of
   the kind, and write one line of intent for each. A large standard gets an
   architecture specification.
3. **Rules**: create the file with
   `python3 scripts/standards.py new-standard`, which adds the file from the
   template of its kind, the row of the prefix table, and the manifest entry.
   Write the rules as `<PREFIX>-001` onward, in reading order, with RFC 2119
   keywords and Semantic Anchors where a catalog term fits. Write each open
   decision as `{{decide: <question>}}`. Write the `## Agent briefing` last.
4. **Integrate**: check the placement. For a new skill group, replace its
   placeholder description by at most 40 words with a `Not for` clause that
   names the other skill. Link the standard from the standards that cite its
   topic, run `python3 scripts/standards.py sync`, and add an entry under
   `## [Unreleased]` in `CHANGELOG.md`.
5. **Verify**: run `python3 scripts/standards.py sync --check`; before a
   release, run it with `--release --base <last release tag>`, so that no
   placeholder remains and no rule ID vanished. Read the generated skill as
   its user would, and count the lines and words of the briefing. The owner
   approves the merge.

## Agent briefing

> Pick one of seven kinds; keep its sections in order, ending with the briefing
> (six lines, 80 words). Number rules `<PREFIX>-<NNN>` in bold; never renumber
> or reuse; retire in the retired-rules section. One owner per topic: link, do
> not restate. RFC 2119 keywords; italic Semantic Anchors with their line. Open
> decisions: `{{decide: ...}}`. A folder standard states path, names, fields,
> lifecycle, validation. Start at the idea, adopted into a roadmap item; then the five steps.
