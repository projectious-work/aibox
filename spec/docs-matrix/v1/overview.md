# Documentation matrix: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is **frozen** (2026-12-12) for roadmap phase V1-19, "Qualify the alpha and beta documentation matrix". It is written on the owner's decisions Q1 to Q16 (see Owner decisions below) and is not yet frozen.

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
| The manifest says nothing about which candidate a release is | candidate identity (source tree + binary digests) in the manifest and in a `candidate.json` stamp in every archive (DM-004, DM-021) |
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
 candidate record  ----------->  Hugo build at record.sourceTree  ---->  stage in disposable worktree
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

## Owner decisions

The owner answered all sixteen questions on 2026-12-12 and chose option A for each. The contract is written on these answers; the `(Qn)` markers in `requirements.md` are kept for traceability. "Reader" means someone using the Releases dropdown at https://projectious-work.github.io/aibox/. Facts that matter for several questions: archives are immutable, and 30 already published archive pages carry a script that lists every entry of the live list.

| Q | Decision | Marked in |
|---|---|---|
| Q1 | channels are alpha, beta and stable; no rc | interfaces.json |
| Q2 | what is immutable: archive trees byte for byte, the preview root is not | interfaces.json |
| Q3 | the preview root shows the newest published prerelease, never unreleased main | interfaces.json |
| Q4 | old prereleases stay published and listed | interfaces.json |
| Q5 | every published v0 archive stays listed | interfaces.json |
| Q6 | URL scheme as deployed | interfaces.json |
| Q7 | the old v1.0.0-alpha.1 archive is withdrawn, not deleted | interfaces.json |
| Q8 | the lts/v0 line adopts the same checker and manifest | interfaces.json |
| Q9 | binary and documentation are bound by digest, not by a commit printed by aibox version | interfaces.json |
| Q10 | the manifest is carried forward by each deployment, not rebuilt from a directory scan | interfaces.json |
| Q11 | a generated All releases page gives a complete list without JavaScript | interfaces.json |
| Q12 | the candidate is bound to the source tree; docs are built before the tag | interfaces.json |
| Q13 | stale-claim patterns apply to commands in code, with exemptions | interfaces.json |
| Q14 | every new release on both lines carries a candidate record | interfaces.json |
| Q15 | withdrawn archives stay crawlable | interfaces.json |
| Q16 | knowledge-resource consistency with the archive is left to V1-23 | interfaces.json |

### Q1. Which release kinds does the site know?
Today the deploy script accepts any suffix, so `v1.1.0-rc.1` or `-nightly.3` would be published without anyone deciding so. The company release standard orders `alpha < beta < rc < final` and uses `rc` in its examples; this contract differs from it.
- **A: alpha, beta and stable only.** Anything else is refused when publishing. Chapter 15 names exactly these, and a closed list gives clear badges. The reader sees `alpha` or `beta` badges and nothing unexpected.
- B: also allow `-rc.N`: a third badge, one more kind to document and test; choose it if you plan a release-candidate step.
- C: any suffix: arbitrary labels, cannot be tested exhaustively.

**Owner answer (2026-12-12): A.**

### Q2. What may never change after a version is published?
Each archive page holds the Releases list as it was when built. The 30 published archive pages already render the live list with a script, so an old archive can never be fixed in place; a broken one can only be withdrawn (as v0.34.5 was).
- **A: an archive never changes, byte for byte.** The reader of an old archive sees a note that its list was complete when built, and a link "All releases" that is always current (Q11). This is what makes "this documentation belongs to exactly this binary" provable forever.
- B: the dropdown part of every archive is rewritten on each publication. Full lists everywhere, but archives change after publication and cannot be proven unchanged.
- C: archives may be corrected in place: the latest fixes everywhere, no proof of what an old archive said.

**Owner answer (2026-12-12): A.**

### Q3. What does the v1 preview home page show?
https://projectious-work.github.io/aibox/v1.x/ today shows a build of the abandoned design (Docsy, old commands). After the migration no new prerelease exists yet.
- **A: the documentation of the newest published alpha or beta,** rebuilt only when a prerelease is published or withdrawn, from that release's commit, naming its candidate. Until the first one, the page says "No prerelease has been published yet." The reader finds only what the newest download can do.
- B: it follows `main`, rebuilt on every change: unreleased features described, can mislead.
- C: a landing page that only links to the newest archive: always correct, one more click.

**Owner answer (2026-12-12): A.**

### Q4. What happens to old alphas and betas?
- **A: they stay published and listed.** They are immutable and cheap, and a user of an old alpha must find its documentation. The menu grows by one entry per prerelease; the newest is marked.
- B: the menu lists the newest few; older ones are reachable by URL or the All releases page only.
- C: old prereleases are deleted: smaller site, "not found" for users of old alphas.

**Owner answer (2026-12-12): A.**

### Q5. Which v0 versions does the dropdown list?
The site holds 35 v0 archives; the live list shows all 35 (an earlier decision, DEC-20260819_1858-CrispLake, said "current plus those in the change log").
- **A: all 35 stay listed.** The reader sees what they see today; a long scrollable menu, nobody loses access. An entry can later be unlisted (moved to the hidden list) without deleting any page.
- B: newest eight listed, the rest by URL and on the All releases page only.
- C: only versions in the change log (the earlier decision).

**Owner answer (2026-12-12): A.**

### Q6. Where do the pages live (URLs)?
- **A: keep what is deployed:** `/aibox/`, `/aibox/v0.x/<v>/`, `/aibox/v1.x/`, `/aibox/v1.x/<v>/`. Chapter 15 states them, existing links and search results keep working.
- B: one common `/aibox/archive/<v>/`: simpler to explain, breaks every existing archive link and needs redirects.

**Owner answer (2026-12-12): A.**

### Q7. What happens to the old `v1.0.0-alpha.1` archive?
It documents an abandoned design. Its pages cannot be changed (no banner, no `noindex`), the 30 published pages still list whatever the live list says, and search engines keep indexing the pages whichever option is chosen (see Q15).
- **A: keep the files, mark it withdrawn.** It disappears from every dropdown, old and new, because the withdrawn entry is moved to a hidden list that the old script does not read; its direct link still works.
- B: keep it listed as "legacy": a reader can pick it and read outdated content.
- C: delete it: a clean site, but the first exception to "published archives are never deleted", and old links break.

**Owner answer (2026-12-12): A.**

### Q8. Does the v0 line change too?
The copy of the deploy script on `lts/v0` accepts only the old list format and refuses everything else.
- **A: yes.** `lts/v0` is ported (same format and safety check) before or together with the first new-format publication; the 35 archives stay as "legacy" entries. The reader sees no change.
- B: no, `lts/v0` keeps its script. Then v0 cannot publish at all after the first new-format publication (its script refuses the new list), so v0 releases would be blocked until it is ported anyway; nothing is erased, but the line is stuck.

**Owner answer (2026-12-12): A.**

### Q9. How does a downloaded binary identify its documentation?
The frozen `aibox version` prints only the version number.
- **A: by fingerprint.** The SHA-256 of the file is compared with the one recorded for the release, plus the printed version; archive and dropdown carry the same candidate identity. The reader can verify a download against the published fingerprint.
- B: print the source commit from the binary (a new `aibox version` form): more direct, but changes a frozen interface and needs a new operator-interface version first.

**Owner answer (2026-12-12): A.**

### Q10. Where does the list of releases come from when something is published?
- **A: the previous published list plus the new entry,** refusing to publish if folders and list disagree. A list that remembers each candidate cannot be rebuilt from folder names; entries never vanish by accident.
- B: rebuilt from the folders each time (today): simple, but forgets what each release was and a missing folder silently removes an entry.

**Owner answer (2026-12-12): A.**

### Q11. How does a reader get a complete list without JavaScript?
A published archive cannot list releases made after it, and a deployment of one line must not touch the other line's pages.
- **A: every deployment writes one shared "All releases" page from the list, and every dropdown ends with a link to it.** The reader of any page, old or new, one click from the complete current list.
- B: current roots also show "may be out of date" and lag until their own line is deployed again.
- C: a deployment re-renders the other line's dropdown: complete everywhere, but breaks "one line never harms the other".

**Owner answer (2026-12-12): A.**

### Q12. Which commit is a release candidate, and when is its documentation built?
Releases are squash-merged and tagged on the squash commit, so the release-branch commit is not the tagged one.
- **A: the candidate is the source tree; the documentation is built from the release branch before the tag.** The same tree is on the squash commit, so identity survives. Edit links in the archive point to the tag, so the reader lands on the exact source.
- B: build after tagging from the squash commit: simpler links, but the documentation cannot be part of the frozen release evidence.

**Owner answer (2026-12-12): A.**

### Q13. Which phrases count as stale v0 claims in v1 pages?
A check refuses v1 pages that present old commands as current (for example `aibox sync`), looking only at command text in code blocks.
- **A: a starting set kept in the site profile, applied to code only, with exempt pages (migration guide, changelog, release notes) and an exempt marker for deliberate history.** Prose such as "there is no `aibox sync`" passes. You may extend the list before the freeze; whether `aibox init` may return is yours to say.
- B: no automatic check: a stale command can reach readers.
- C: also check prose: more false alarms on migration pages.

**Owner answer (2026-12-12): A.**

### Q14. Do new v0 releases carry a candidate record?
- **A: yes, from now on,** like v1 (the 35 existing ones stay legacy). Every new archive on both lines then names its binaries and can be verified.
- B: new v0 releases may stay legacy (no fingerprint, no stamp).

**Owner answer (2026-12-12): A.**

### Q15. Do withdrawn archives stay visible to search engines?
Archives cannot change, so no `noindex` can be added to a withdrawn one.
- **A: leave them reachable and crawlable;** they just vanish from every menu and the All releases page.
- B: write a `robots.txt` in the shared area that excludes withdrawn paths: asks crawlers to stop, does not remove existing results.
- C: replace the withdrawn archive by a stub page: stops the confusion but breaks immutability.

**Owner answer (2026-12-12): A.**

### Q16. Do the binary's knowledge resources have to match the archive now?
Chapter 15 says the read-only product resources should describe the same candidate.
- **A: leave that check to V1-23** (the final published-artifact check); V1-19 checks the CLI and MCP demo results match instead.
- B: V1-19 also checks that the resources carry the archive's version: needs a resource-version contract that does not exist yet.

**Owner answer (2026-12-12): A.**

## Boundaries and unsettled points

- The reference model and fixtures define behaviour; the executable `scripts/docs-matrix` (name and commands in `interfaces.json` `checker`) is implementation work of V1-19. The language is the implementer's choice.
- Everything product-specific (names, meta names, notices, stale patterns, summary class) is in the site profile, not in the tools; a second differently named site is in the fixtures.
- The enhancement script `docs-site/static/js/release-menu.js` and the partial `version-menu.html` live in this repository on both lines (not in the theme). The published copies in 30 immutable trees are fixed; the manifest is shaped so they keep working. The theme touch points (`interfaces.json` `theme`) are pinned against `brand-theme-hugo-vanilla` v0.3.4.
- The stale-claim patterns are profile data and a starting set (Q13).
- The offline journeys that build run in the gate image as it is plus one documented prime step; `jq` and the prime step are V1-19 work (`interfaces.json` `gate`).
- Real-browser and real-remote journeys are host journeys; no offline journey claims to have exercised GitHub Pages.
- Promotion of a line to stable, signing and provenance of binaries, and knowledge-resource consistency are V1-23 (Q16).

## Approval

- Frozen 2026-12-12 for V1-19 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `86fccc92`. Owner answers of 2026-12-12 are recorded in SPEC.toml `decisions`. Owner answers Q1–Q16 of 2026-12-12: all option A.
