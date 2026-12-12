# Documentation matrix: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-19, "Qualify the alpha and beta documentation matrix". It is written on the recommended answer to each owner question (Q1 to Q16, below); none is decided yet and the version is not frozen.

## Goal

Make every alpha or beta of aibox v1 show, to a reader of the documentation site, exactly which release it is, and make that provable: the downloaded binary, the immutable Hugo archive of its documentation and the Releases dropdown all name the same candidate. And make it safe for two documentation lines (v0 on `lts/v0`, v1 on `main`) to publish to one site without ever damaging each other.

The roadmap demo is `aibox inspect --context local --project examples/minimal --format json`: "a verified alpha or beta binary completes its documented inspection journey while its immutable Hugo archive and Releases navigation identify the same candidate."

## What exists today (observed)

- `scripts/deploy-docs.sh` exists in both lines and publishes to the `gh-pages` branch. It builds the line's current area and an optional archive, **scans the directories** to write `releases.json` (schema version 1: version and URL only), and guards one direction each: a v0 deployment must not change `v1.x/`, a v1 deployment must not change anything outside `v1.x/`, `releases.json` and `.nojekyll`. A repeated `--version` wipes and rewrites the archive.
- The published site has `releases.json` with 35 v0 archives (current `v0.35.6`) and one v1 archive, `v1.0.0-alpha.1`, which documents the reverted v1 architecture.
- Both lines render the dropdown from `releases.json` (`version-menu.html`), with a fallback list in the Hugo configuration; the labels are hard-coded in the template.
- There is no project-authored GitHub Actions workflow, by standard, and none is added.
- `aibox version` prints one line. That is a frozen contract, so a binary cannot print its commit.

## Gaps this version closes

| Gap | Answer in this version |
|---|---|
| The manifest says nothing about which candidate a release is | candidate identity (commit + binary digests) in the manifest and in a `candidate.json` stamp in every archive (DM-004, DM-021) |
| Nothing ties a binary to an archive | digest match plus version output plus the same stamp (DM-006) and a published-artifact journey (J-DM-33) |
| An archive can be rewritten | immutability rule, tree digest, guard rules `archive_modified` and `archive_removed` (DM-022, DM-029, DM-062) |
| The manifest is rebuilt from a directory scan and can silently lose entries or identity | carried forward from the previous manifest, downgrade refused (DM-017, DM-019) |
| Guards are two different scripts, each checking one direction | one generic guard over areas derived from the manifest (DM-060 to DM-065) |
| The no-JavaScript menu is stale in old archives | stated in a note, and an always-current All releases page every dropdown links to (DM-046, DM-053) |
| The already published `release-menu.js` lists every entry of the live manifest | `releases[]` holds only shown entries; withdrawn and unlisted ones live in `hidden[]`, which old scripts ignore (DM-014, DM-052) |
| The guard protects files but not a line's own settings, and trusts what it is shown | settings, identity and shape are fixed; any unknown shape or internal error fails closed; the exact pushed commit is compared with the fetched head and pushed fast-forward only (DM-063, DM-066, DM-067, DM-076) |
| Product names are built into the tools | a site profile passed in (DM-093) |
| "Equivalent page or landing page" is not defined | one rule and a function with fixtures (DM-050) |
| The v0 and v1 menus could drift | one model, one fixture set, rendered output compared on both lines (DM-051) |

## How it fits together

```
release process (freeze)          docs build                          deployment
 candidate record  ----------->  Hugo build at record.commit  ---->  stage in disposable worktree
 (commit, binaries,              + candidate.json stamp               run the guard on the staged tree
  journeys, notes)               (tree digest, theme, Hugo)           one commit, one push
                                        |                                  |
                                        v                                  v
                                 archive v1.x/<version>/             releases.json (previous + this entry)
```

Reader's view: the Releases dropdown on any page lists the current v0 release and its archives, the v1 preview line and the published alpha and beta archives. An archive page says in a notice which prerelease it is and links to the current documentation; its own dropdown entry is the active one and carries the candidate identity. Without JavaScript the dropdown is the list built with the page, ending in a link to the always-current All releases page; with JavaScript it refreshes from the live manifest (shown entries only).

## Areas of the publication branch

```
/                      v0 current area           (everything not below v0.x/ or v1.x/ and not a shared file)
/v0.x/<version>/       v0 archives               immutable
/v1.x/                 v1 preview root           (everything below v1.x/ that is not an archive)
/v1.x/<version>/       v1 archives               immutable
/releases.json /.nojekyll   shared               written by every deployment
```

The areas are computed from the manifest (`currentPath`, `archivePath`), so the same guard serves any site with this shape. The fixtures include a second, differently named site.

## Owner questions

Plain-language versions with options, one self-contained batch, are in `/home/aibox/worktrees/reviews/v119-owner-questions.md`. The contract is written on the first (recommended) option of each.

| Q | Decision (as written) | Marked in |
|---|---|---|
| Q1 | channels are alpha, beta and stable; no rc | DM-001 |
| Q2 | what is immutable: archive trees byte for byte, the preview root is not | DM-029 |
| Q3 | the preview root shows the newest published prerelease, never unreleased main | DM-030 |
| Q4 | old prereleases stay published and listed | DM-014 |
| Q5 | every published v0 archive stays listed | DM-013 |
| Q6 | URL scheme as deployed | DM-012 |
| Q7 | the old v1.0.0-alpha.1 archive is withdrawn, not deleted | DM-013, DM-018 |
| Q8 | the lts/v0 line adopts the same checker and manifest | DM-074 |
| Q9 | binary and documentation are bound by digest, not by a commit printed by aibox version | DM-006 |
| Q10 | the manifest is carried forward by each deployment, not rebuilt from a directory scan | DM-017 |
| Q11 | a generated All releases page gives a complete list without JavaScript | DM-053 |
| Q12 | the candidate is bound to the source tree; docs are built before the tag | DM-004, DM-005, DM-025 |
| Q13 | stale-claim patterns apply to commands in code, with exemptions | DM-027 |
| Q14 | every new release on both lines carries a candidate record | DM-013 |
| Q15 | withdrawn archives stay crawlable | DM-029 |
| Q16 | knowledge-resource consistency with the archive is left to V1-23 | interfaces.json |

## Boundaries and unsettled points

- The reference model and fixtures define behaviour; the executable `scripts/docs-matrix` (name and commands in `interfaces.json` `checker`) is implementation work of V1-19. The language is the implementer's choice.
- Everything product-specific (names, meta names, notices, stale patterns, summary class) is in the site profile, not in the tools; a second differently named site is in the fixtures.
- The enhancement script `docs-site/static/js/release-menu.js` and the partial `version-menu.html` live in this repository on both lines (not in the theme). The published copies in 30 immutable trees are fixed; the manifest is shaped so they keep working. The theme touch points (`interfaces.json` `theme`) are pinned against `brand-theme-hugo-vanilla` v0.3.4.
- The stale-claim patterns are profile data and a starting set (Q13).
- The offline journeys that build run in the gate image as it is plus one documented prime step; `jq` and the prime step are V1-19 work (`interfaces.json` `gate`).
- Real-browser and real-remote journeys are host journeys; no offline journey claims to have exercised GitHub Pages.
- Promotion of a line to stable, signing and provenance of binaries, and knowledge-resource consistency are V1-23 (Q16).
