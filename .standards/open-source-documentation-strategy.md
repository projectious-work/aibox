# Open-source documentation strategy

## Purpose and scope

This standard defines how public projectious.work software repositories
present themselves: information architecture, repository landing
experience, community files, release communication, local build and
deployment workflow, and quality gates expected of a credible open-source
project. Documentation rules for every repository, public or not (layout,
writing language, documentation as code, changelog, writing quality), are
owned by the [repository documentation standard](repository-documentation.md).

The standard does not prescribe Hugo, Docusaurus, a theme, or another page
generator. Projects choose technology according to their needs. The rendered
experience, source ownership, local reproducibility, and public contract are
normative.

The companion
[AI-agent accessibility and generative discovery standard](ai-agent-accessibility-and-generative-discovery.md)
defines the required Markdown, public discovery, and MCP projections of that
product contract. Repository-operability instructions are outside this
standard.

The [aibox repository](https://github.com/projectious-work/aibox) and
[documentation site](https://projectious-work.github.io/aibox/) are the
reference example. They demonstrate the intended repository-to-site flow, not
an immutable template or a claim that every current detail already conforms.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Principles

The repository documentation principles apply: `RDO-001` (documentation as
code), `RDO-017` (documentation follows implementation), `RDO-010`
(executable examples), and `DOC-066` with `VER-002` (local-first delivery).

1. **DOC-003** **Write for distinct audiences.** A new user, experienced operator,
   integrator, contributor, security reporter, and maintainer need different
   paths through the same product truth.
2. **DOC-004** **The README is a landing page and map.** It proves value and gets a reader
   to a first success; it does not duplicate the complete manual. Detail
   unfolds from README to Getting Started to guides to reference
   (*Progressive Disclosure*).
3. **DOC-007** **Honest status beats marketing.** Maturity, supported versions, platform
   limits, security boundaries, breaking changes, and known defects are
   visible before adoption.
4. **DOC-008** **Public by default, private where safety requires it.** Product decisions,
   roadmaps, and contribution processes are public. Vulnerability reports and
   code-of-conduct incidents use private channels.

## Required public surfaces

| ID | Surface | Purpose | Requirement |
|---|---|---|---|
| **DOC-016** | GitHub About panel | Discovery and immediate orientation | Required |
| **DOC-017** | Root `README.md` | Product landing page and first success | Required |
| **DOC-018** | Documentation site | Task-oriented user and contributor documentation | Required for released software |
| **DOC-019** | `CONTRIBUTING.md` | Contribution contract and local development | Required |
| **DOC-020** | `SECURITY.md` | Supported versions and private reporting | Required |
| **DOC-021** | `LICENSE` | Legal permission and conditions | Required |
| **DOC-022** | `CODE_OF_CONDUCT.md` | Community behavior and private enforcement contact | Required for public contribution |
| **DOC-023** | `CHANGELOG.md` | Cumulative, versioned user-visible changes | Required |
| **DOC-024** | GitHub Releases | Per-version notes, tags, and downloadable artifacts | Required for released software |
| **DOC-025** | Roadmap | Direction with explicit commitment status | Required once future work is discussed publicly |
| **DOC-026** | Support guidance | Correct channel for questions, bugs, and security | Required; MAY be a README/docs section or `SUPPORT.md` |

**DOC-027** `GOVERNANCE.md`, `MAINTAINERS.md`, `AUTHORS`, `CITATION.cff`, and a public
support forum are added when project scale, research use, or contributor
ownership makes them useful. They are not empty ceremony.

## GitHub repository presentation

**DOC-028** The repository's upper-right About panel MUST contain:

- a short, plain-language description that says what the product does and for
  whom;
- the documentation site's canonical HTTPS URL in the website field;
- a small set of accurate lowercase topics covering purpose, ecosystem, and
  primary implementation language;
- an intentional social-preview image using the project logo and name.

**DOC-029** The description is one sentence, avoids roadmap claims, and
matches the first README description. The website link points to the
documentation root, not the company homepage. Topics are reviewed when the
product scope changes.

**DOC-030** The repository overview SHOULD also expose an accurate latest release,
packages when applicable, a complete community profile, and a useful issue
tracker. Stale metadata is a release defect.

## Documentation-site shell

**DOC-031** Every project documentation site provides a recognizable header
with these primary destinations:

| Header item | Destination |
|---|---|
| **Getting Started** | Installation and the shortest path to first success |
| **Documentation** | Documentation landing page and full navigation |
| **Roadmap** | Current direction and status-qualified future work; only where `DOC-025` requires a roadmap |
| **Releases** | Current release, upgrade information, and release history |
| **Search** | Full-site search |
| **Light/dark switcher** | Explicit theme selection respecting system preference initially |
| **GitHub** | The canonical source repository |

**DOC-032** On narrow screens the same destinations MAY move into an
accessible menu, but none disappear. The project logo and name link to the documentation homepage.
The active section is visually and semantically identifiable.

**DOC-033** The footer contains, at minimum, links to documentation, GitHub,
`CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, releases, and projectious.work.
Copyright and trademark wording matches the repository license and brand
policy.

**DOC-034** The shell MUST provide:

- responsive layouts usable on phones and desktop screens;
- accessibility as `UID-008` requires;
- stable, human-readable URLs and useful page titles/descriptions;
- a favicon, project logo, and link-preview metadata;
- a not-found page with search and navigation back to useful content;
- no secrets, internal-only links, customer data, or unpublished operational
  evidence.

**DOC-035** Search indexes user-facing documentation and important
standalone pages. It
does not expose generated build files, private source material, or duplicate
version content without labels.

## Documentation information architecture

**DOC-036** The content model follows the *Diátaxis Framework*. The precise
sidebar reflects the product, but the content covers these questions:

1. **Overview:** what the product is, its value, intended users, maturity, and
   explicit non-goals.
2. **Getting started:** prerequisites, installation, first successful workflow,
   and next steps.
3. **Concepts:** the mental model, architecture, terminology, ownership, and
   security boundaries.
4. **How-to guides:** goal-oriented operational tasks, organized by user
   outcome rather than implementation package.
5. **Reference:** CLI/API, configuration, environment variables, file formats,
   compatibility, error behavior, and machine contracts.
6. **Troubleshooting:** symptoms, diagnostics, recovery, support escalation,
   and how to collect sanitized evidence.
7. **Roadmap:** released, done, in-progress, planned, and idea-level work with clear
   commitment semantics.
8. **Releases and migration:** supported versions, release notes, upgrades,
   breaking changes, deprecations, and rollback.
9. **Contributing:** architecture orientation, development environment, checks,
   documentation workflow, and release process.
10. **Security:** trust model, supported versions, reporting, and links to the
    canonical policy.

**DOC-037** The four *Diátaxis Framework* modes SHOULD remain visibly
distinct (*MECE Principle*) whatever the generator; "Getting started" is the tutorial and
"Concepts" the explanation.

**DOC-038** Every page, section, and release note follows the *Inverted
Pyramid Style*: what the reader gets or must do comes first.

**DOC-082** User documentation pages follow *Every Page is Page One*: each
page has one purpose, states its context at the top, and links to its
prerequisites and related pages. Page types follow `DOC-036`.

**DOC-039** Public API symbols and schemas are documented close to source and
linked from the reference section.

## Documentation homepage

**DOC-040** The homepage answers within one screen:

- what the product is;
- who it is for;
- the concrete outcome it creates;
- its maturity or current stable version; and
- how to install it or enter Getting Started.

**DOC-041** It then provides a short demonstration, major capabilities, important
boundaries, a minimal workflow, and routes to documentation, roadmap, releases,
GitHub, and contribution. Avoid a generic marketing page that hides commands
or supported behavior.

## README standard

**DOC-042** The root `README.md` uses this default order, adapting labels
where needed:

1. centered project logo, project name, and one-line value proposition;
2. a restrained badge row for maturity/status, license, documentation, and
   latest release where reliable;
3. a visible maturity and support note, including major unsupported platforms
   or use cases;
4. a two- or three-paragraph description: problem, intended user, and current
   product outcome;
5. one current screenshot, diagram, or short terminal recording with alt text
   and a caption explaining what it proves;
6. “Why” or key capabilities, grounded in user outcomes;
7. prerequisites and installation with a verifiable version command;
8. a copyable quick start that reaches the first useful result;
9. common workflow or usage examples;
10. compatibility, current limitations, and version-line status;
11. a concise architecture or “how it fits” explanation when the product is
    part of a wider ecosystem;
12. a documentation map linking Getting Started, reference, troubleshooting,
    roadmap, releases, and migration;
13. development and contribution entry points;
14. support and security-reporting links;
15. changelog/releases, license, code of conduct, and acknowledgements.

**DOC-043** Relative links are used for repository files so they work from
clones and non-default branches. Public documentation links use canonical
HTTPS URLs. Commands are tested against the maintained release.

**DOC-044** The README does not claim planned behavior as released behavior
(`RMP-006`). Detail beyond the first success links to the documentation
instead of repeating it (`DOC-004`).

## Community and policy files

### `CONTRIBUTING.md`

**DOC-045** The contribution guide welcomes contributions and states:

- supported contribution types and where to discuss larger changes;
- prerequisites and the canonical development environment;
- clone/setup/build/test/lint/format/docs commands;
- repository architecture and ownership boundaries;
- issue, branch, commit, and pull-request expectations;
- required tests, documentation, changelog, security, and compatibility work;
- generated-file rules and files contributors must not edit;
- how maintainers review, accept, defer, or decline changes;
- the release process or a link to its maintained guide;
- links to the code of conduct, security policy, license, and support channel.

**DOC-046** The fastest contributor path appears first. Maintainer-only procedures do not
obscure the external contribution path.

### `SECURITY.md`

**DOC-047** The security policy states supported versions, affected surfaces, what is out
of scope, a private reporting mechanism, the information needed to reproduce a
problem, handling of secrets/personal data, expected acknowledgement window,
and coordinated-disclosure policy. It explicitly says not to open a public
issue for an undisclosed vulnerability.

### `LICENSE`

**DOC-048** Every public repository contains the complete text of its approved open-source
license at the root. The README names and links it. Source headers are added
only where the license or project policy requires them. Third-party licenses,
vendored assets, fonts, themes, and media retain required notices in a
`NOTICE`, attribution file, or documented dependency inventory.

### `CODE_OF_CONDUCT.md`

**DOC-049** The code of conduct names expected behavior, scope, enforcement process, and a
private incident-reporting address. It links back to contributor guidance and
must identify who can act on reports without exposing reporters.

### Templates and support

**DOC-050** Public projects SHOULD provide issue forms or templates for bugs, feature
requests, and documentation problems plus a pull-request template with testing
and documentation-impact prompts. These may live under `.github/`; `VER-002`
bans only `.github/workflows/`.

**DOC-051** Questions, bugs, security reports, and conduct reports have
distinct channels. If the ticket system is not a support forum, say so and
link the correct location.

## Roadmap communication

**DOC-052** Public roadmap pages SHOULD be generated from, or mechanically
checked against, the canonical roadmap (`RMP-001`); their content, statuses,
and labels follow the
[roadmap standard](product-roadmap-and-development-evidence.md) (`RMP-032`).

**DOC-054** Removed or reshaped roadmap ideas do not require a deprecation
process; released contracts do.

## Release notes

The changelog follows `RDO-012` and `RDO-013`; development notes follow
`RMP-036` to `RMP-040`.

**DOC-060** Every published GitHub release has a human-curated description. Generated
notes MAY supply pull-request links and contributor credits, but they are input
to the release note, not the final narrative. A summary with a link to the changelog
is not enough: the description has the sections of `DOC-061`, each with the short form
of its changelog entries.

**DOC-061** A release note has a title `<project> vX.Y.Z — <short outcome-oriented
title>`, then two to four sentences on who should care, the most important
outcome, compatibility, and whether action is required. Then these sections,
omitting only genuinely empty optional ones: Highlights (the two or three
changes most users notice); Added (with documentation links); Changed
(behavior, compatibility, performance, operations); Removed (what is gone, and
what replaces it); Fixed (user-visible, with issue links where useful);
Breaking changes and migration (required actions, deprecations, deadlines,
migration and rollback links); Security (safe
disclosure summary and advisory link, never an unpatched issue); Known issues
(with workarounds); Install or upgrade (copyable commands and version check);
Artifacts and verification (checksums, signatures or attestations, SBOMs,
source tag); Contributors (credits and the full comparison link).

**DOC-062** The release title and summary use product language, not an internal ticket or
commit subject. Prereleases are marked as prereleases and explain their test
audience and support limitations. The final release links to the matching
documentation version and migration guide. Assets have predictable names;
checksums, signatures or attestations, and SBOMs follow `SSC-013` and
`SSC-014`.

**DOC-063** The documentation site's **Releases** destination provides the current stable
version, supported lines, install/upgrade link, recent release summaries, and a
clear route to GitHub Releases for assets and complete history.

## Versioned documentation

**DOC-064** The default documentation describes the current stable release. When supported
versions have materially different interfaces, preserve versioned snapshots or
an equivalent selector. Archived pages display their version, support state,
and a link to current documentation.

**DOC-065** Development documentation is visibly labeled and MUST NOT replace stable docs
before release. URLs for established pages remain stable; redirects accompany
moves. Migration pages remain available as long as affected supported users
may need them.

## Local build and verification

**DOC-066** Each repository exposes discoverable local commands, either as focused scripts
or subcommands of a transparent maintenance script:

```text
docs-serve             start a local preview with live reload when available
docs-build             produce the static site from a clean checkout
docs-check             run formatting, links, examples, accessibility smoke, and build checks
docs-deploy --dry-run  build the exact artifact without publishing
docs-deploy            publish the reviewed artifact to gh-pages
```

**DOC-067** Names MAY vary, but `CONTRIBUTING.md` and the documentation-site
README list the exact commands and prerequisites. The implementation:

- uses a committed dependency manifest and lockfile;
- does not install mutable global dependencies silently;
- fails on broken internal links, missing required pages, invalid front matter,
  duplicate routes, or build errors;
- checks external links with bounded retries and an explicit allowlist for
  known transient endpoints;
- validates copyable commands and configuration snippets where practical;
- verifies screenshots/recordings are referenced, reasonably current, and
  free of secrets or personal data;
- builds without production credentials;
- writes generated output only to ignored build directories;
- reports the source commit and generator/tool versions.

**DOC-069** Release checks build the site
from a clean checkout and inspect the rendered result, not only Markdown
syntax.

## GitHub Pages deployment

**DOC-070** Published documentation uses the repository's `gh-pages` branch
as the Pages source, served from its root. No workflow builds or publishes
it (`VER-002`).

**DOC-071** The local deployment command:

1. requires an authenticated, explicitly authorized publisher;
2. fetches remote state and requires the approved source commit and a clean
   worktree;
3. runs the complete documentation check and static build;
4. supports `--dry-run` without network mutation;
5. stages output in a fresh temporary directory;
6. includes `.nojekyll` when the generated site requires bypassing Jekyll;
7. creates a generated commit containing source repository, source commit,
   build timestamp policy, and generator version;
8. replaces or advances only the generated `gh-pages` branch;
9. verifies GitHub Pages is configured for `gh-pages` at `/`;
10. probes the canonical HTTPS URL and key routes after publication.

**DOC-072** `gh-pages` contains generated output only and is never a development or review
branch. Its documented replacement/force-push behavior is a narrow exception
to the company prohibition on rewriting `main`, `lts/*`, and `release/*`. Never edit
the branch by hand. The deploy command must not expose authentication tokens in
arguments, logs, generated files, or Git history.

## Quality, accessibility, and maintenance

Review and writing quality follow `RDO-014` to `RDO-016`. Visual design of
documentation sites follows the
[user-interface design standard](user-interface-design.md).

**DOC-076** Required quality checks cover:

- correctness against the released interface and supported platforms;
- tested commands, examples, schemas, and sample output;
- internal and external links;
- spelling, terminology, headings, and readable line lengths;
- accessibility as `UID-008` requires, including captions;
- responsive layout and representative current browsers;
- search indexing and useful zero-result behavior;
- page metadata, canonical URLs, sitemap/robots behavior, and social previews;
- secret, personal-data, and stale-version scans;
- rendered-site smoke tests for homepage, Getting Started, Documentation,
  Roadmap, Releases, Security, and not-found routes.

**DOC-077** Analytics are optional, privacy-preserving, documented, and disabled until a
project has a justified question to answer. Do not add tracking merely because
a theme supports it.

**DOC-078** The repository owner owns the documentation unless
`CONTRIBUTING.md` names an owner per area of `DOC-036`. Repeated support questions become
documentation improvements. Stale pages are corrected, explicitly archived,
or removed with redirects; they are not left discoverable as silent traps.

## AI-agent and machine-consumption guidance

Agent instructions in `AGENTS.md` follow `ABL-043`.

**DOC-080** Machine-readable schemas, CLI help, generated reference, `llms.txt`, or MCP
documentation resources MAY improve discovery, but they do not replace the
human documentation or create a second source of truth (*SSOT*). Generated references
must have drift checks against implementation.

## Minimum release documentation gate

**DOC-081** A release is not publishable until the pre-publication items pass; the last
item is checked after publication:

- README status, installation, quick start, and compatibility match the
  candidate;
- stable documentation builds cleanly and key rendered routes pass smoke tests;
- the changelog entry is complete;
- the title and description of the GitHub release are written in the structure of
  `DOC-061` and are in the release pull request, so that the approval covers them;
- breaking changes include migration and rollback guidance;
- supported versions and security policy are correct;
- roadmap `done` states match the release scope and current-version labels
  are correct (`released` follows after publication);
- artifacts, checksums, signatures/attestations, and SBOM links match what was
  actually produced;
- the GitHub About description and documentation link remain accurate;
- the exact validated documentation artifact is deployed to `gh-pages`; and
- (after publication) the public site and release links are verified, and the published
  description is the approved one.

## Authoritative references

- [GitHub: About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)
- [GitHub: Publishing Pages from a branch](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
- [GitHub: Community profiles](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/about-community-profiles-for-public-repositories)

## Retired rules

- DOC-079: retired in v3.0.0; see `ABL-043`
- DOC-001: retired in v3.0.0; see `RDO-017`
- DOC-005: retired in v3.0.0; see `RDO-010`
- DOC-006: retired in v3.0.0; see `DOC-066`, `VER-002`
- DOC-053: retired in v3.0.0; see `RMP-032`
- DOC-055: retired in v3.0.0; see `RMP-036`

## Agent briefing

> Public presentation on top of the repository documentation standard. User docs
> follow *Diátaxis Framework* and *Every Page is Page One*, most important first.
> README is a landing page to a first success; required public surfaces and community
> files; each GitHub release has the sections of `DOC-061`, not only a changelog link;
> no planned behavior shown as released. Build and deploy locally to `gh-pages`; a
> release needs the minimum release documentation gate.
