# V1-01 and V1-02: item-level conformance review

- Date: 2026-12-23. Reviewer: sage (independent; not an author of either phase).
- Reviewed: `origin/main` at `a3797162a`, worktree `found-review`, read-only. v0 side: `origin/lts/v0` at `a46343b13` (v0.35.9).
- Rules used: `docs/product/v1/14-verification-and-release.md` "Roadmap state and publication", `docs/product/v1/06-delivery.md`, AC-DOCS in chapter 5, chapter 15. Chapter 21 says V1-01 to V1-04 are not re-gated, so its cycle and review records are not demanded here.

## Verdicts

| Phase | Verdict | `implementationCommit` |
|---|---|---|
| V1-01 | **Can be `done`** with the status change below. No open item. | `1904e9574cd44a87c9a85535690eff8b82897c7b` (#464) |
| V1-02 | **Not yet.** One substantive item (B7, theme version), one owner decision (B10), one small text correction (B8). | `1904e9574cd44a87c9a85535690eff8b82897c7b` (#464); v0 half `36a9f4496b5383c231187b030855213d5da6f943` (#465) |

Both commits are ancestors of `a3797162a` (`git merge-base --is-ancestor`, exit 0). #465 is also an ancestor of `lts/v0`. The field takes one commit; #464 is right for both phases because it added the V1-01 baseline fixture, `baseline.mjs`, `validate-examples.mjs` and examples, and the V1-02 Hugo module, layouts and build script. The ledgers themselves came with #463 (`23e98e7ba`), the parent of #464. #466 only renumbered the phases and corrected text. I checked an export of #464 directly: all six V1-01 commands exit 0 (8 schemas, 98 fixtures), and its site builds with 31 pages and 142 static files, exactly the numbers in the evidence.

## V1-01: Establish the implementation baseline

Commands ran on `a3797162a` and exited 0 unless stated.

| # | Item (source) | Result | Proof |
|---|---|---|---|
| A1 | Baseline fixtures (summary) | Met | `node scripts/spec/baseline.mjs`: fixture `evidence/v1/fixtures/baseline/v0.35.0.json` equals the source at `9061bf76d` (265 configuration fields, 41 recipes, 98 tools, 66 actions, 74 arguments, 105 assets, 52 pages, 83 environment IDs). The fixture is byte-identical to the one in #464. |
| A2 | v0 parity inventory (summary; README "Detailed v0 evidence") | Met | Same command checks links, hashes and row sets against the source; `inventory.mjs --check` regenerates without a difference. |
| A3 | Schema checks (summary; chapter 18) | Met, extended by later phases | `contracts.mjs --check`: 15 operations. `uv run --script scripts/spec/validate-contracts.py`: 29 schemas, 1196 contract fixtures. |
| A4 | Native configuration examples (summary; chapters 2, 8) | Met; the static examples were replaced by V1-04 starters | `validate-examples.mjs`: 5 rendered starters pass. `render-devcontainer-examples.mjs --check` passes. |
| A5 | aibox customization schema (chapters 2, 19; `workspace-customization@v1`) | Met; now frozen | `docs/specs/workspace-customization/v1`, status `frozen`, tag exists, its `SPEC.toml` names V1-01. |
| A6 | Reproducible specification validation (summary) | Met | `validate.mjs`: 34 requirements, 24 acceptance groups, 23 phases. The commands are in `docs/product/v1/README.md`. |
| A7 | R-PRODUCT, R-BOUNDARY share (chapter 6) | Met for the baseline share | Boundary and trace are validated text (A6). The running proof belongs to V1-04, V1-21 and V1-23 in the same rows. |
| A8 | G08: compare deserializers, validators and assets with the generated rows (chapter 6, V1-01 and V1-20) | Met: V1-01 source comparison, V1-20 effective values | `baseline.mjs` for the rows. For V1-20 I compared the sets: all 265 `CFG` IDs of the ledger are in `v0-mapping.json`, none missing or extra; 98 `ADDON` rows. The V1-20 fixture check runs inside `validate-contracts.py`. The evidence sentence "G08 remains open" was right in September and is superseded by V1-20 (`a6e5da5b5`). |
| A9 | Docs: baseline fixtures and validation commands | Met | `docs/product/v1/README.md`, dev note, `evidence/v1/baseline-evidence.md`. The evidence uses the old `spec/v1/...` paths; `docs/engineering/spec-layout-migration.md` maps them. Do not rewrite the evidence. |
| A10 | Docs: record the existing local docs build (also AC-DOCS) | Met | Recorded in the evidence: Docsy build, 161 pages, 139 static files. Not reproducible on main by design: V1-02 replaced Docsy. |
| A11 | `done` fields: note, evidence, commit | Note and evidence exist; the commit is missing in the roadmap | See "Smallest set of changes". |

Not a gap of V1-01: the ledger describes v0.35.0 and v0 is at v0.35.9. `cli/src/config.rs` is unchanged since the baseline; one runtime asset is new (`images/base-debian/config/bin/aibox-git-safe.sh`) and addon defaults changed. The product README asks for the extension "before replacing a later v0 release", so this belongs to V1-23.

## V1-02: Establish the shared v1 documentation build

Builds ran in the gate image (Hugo 0.167.0 extended, Go 1.27.0, Node 26.13.0) on exports outside the worktree.

| # | Item (source) | Result | Proof |
|---|---|---|---|
| B1 | v1 builds locally with the Hugo brand-theme module (summary; R-DOCS) | Met | `scripts/build-docs.sh`: exit 0, 232 pages, 143 static files. My link check: 106 HTML files, 0 broken internal links. |
| B2 | v0 builds by the same route (docs: "build both lines") | Met | Full `lts/v0` export: exit 0, 203 pages, 192 static files. |
| B3 | v0's current root unchanged (summary; chapter 15) | Met | v0 base URL is the site root and its menu says "Current: v0.x". Published `releases.json`: v0.x current is v0.35.9 at the root, v1.x is `preview` at `/v1.x/`. |
| B4 | Docsy kept only as excluded history (summary) | Met | `docs-site/legacy-docsy-*` is outside `content/`; no `.gitmodules`; 0 of 106 built v1 pages mention Docsy, Bootstrap or Font Awesome. |
| B5 | v0/v1 navigation baseline (docs) | Met; extended by V1-19 | The Releases menu is on all 106 v1 pages and names both lines. V1-19 replaced it with the manifest-driven menu (`docs-matrix@v1`). |
| B6 | Shared release manifest, archives, preservation in both directions (chapter 15, G10) | Met by V1-19 for the code; not owed by V1-02 | `evidence/v1/V1-19-ed039ff3/`. Its host journeys and the port to `lts/v0` are V1-19 follow-ups. |
| B7 | Theme version pinned **and coordinated across both lines** (summary "the pinned v0 module"; R-DOCS MUST; DM-031) | **Open** | See below. |
| B8 | Docs: local build, theme pin, contributor workflow | Met except for stale statements | `docs-site/README.md` covers build, pin and workflow. Wrong today: line 5 says v0.3.4 is "matching the v0.x documentation line"; `AGENTS.md:208` calls the site "Hugo/Docsy"; `CONTRIBUTING.md:139` says "Hugo/Docsy build". |
| B9 | Build and publication run locally, no GitHub Actions (chapter 14) | Met | No workflow file; `build-docs.sh`, `deploy-docs.sh`. |
| B10 | `specs` entry (`RMP-017`) | **Open: owner decision** | `docs/engineering/standards-applicability.md:110` leaves to the owner whether `docs-matrix@v1` is right for V1-02 or it needs its own specification. |
| B11 | `done` fields: note, evidence, commit | Note and evidence exist; the commit is missing in the roadmap | See "Smallest set of changes". |

### B7 in detail

- #464 and #465 both pinned `brand-theme-hugo-vanilla` v0.3.4, so the item was met when the phase merged.
- #579 (`7c663dfb3`, 2026-12-20, "update all tools") moved `lts/v0` to v0.4.0. `main` still has v0.3.4. I found no decision or ticket text in the repository that allows the difference (GitHub issues could not be searched: API rate limit).
- The V1-19 gate does not see it: `scripts/verify-v1-19.sh` builds v0 from the fixed commit `7d5b9310d` (v0.35.6), which still has v0.3.4.
- Raising the version alone breaks v1. In a copy with v0.4.0 the build exits 1 in `changelog/list.html`: `timeline.html:7:15 ... can't evaluate field href`. Cause: the theme's `timeline.html` uses `.items | default .`, and v1's changelog has no release page yet, so the empty list falls back to the whole dictionary. With one release page added to the copy, the build exits 0 with 0 broken internal links.

## Smallest set of changes

### V1-01 (one `chore/` pull request, no code)

1. `roadmap.yaml`: `status: done`, `implementationCommit: 1904e9574cd44a87c9a85535690eff8b82897c7b`.
2. Commit this acceptance as evidence below `evidence/v1/` and add it to `evidence`; the present evidence file records no item-level acceptance.
3. `docs/dev-notes/V1-01-implementation-baseline.md`: a new dated entry (do not rewrite the old one): accepted on this date, G08 closed by V1-20, "release acceptance before `shipped`" superseded by the `done` rule of chapter 14.
4. `docs/product/v1/phase-id-crosswalk.md`, lines 6 to 10: remove the V1-01 statement and the old "V1-04 is the next planned" sentence. Update the row in `docs/dev-notes/README.md`.

### V1-02

1. B7, either:
   - (a, recommended) raise `main` to v0.4.0 (`go.mod`, `go.sum`, `docs-site/README.md`), handle the empty changelog (local layout override or a theme fix), and repeat J-DM-11 and J-DM-12 with a v0 commit that has v0.4.0. `docs-matrix@v1` `interfaces.json` also asks for J-DM-30 (browser, host) after a bump; it can join the combined host run if the owner accepts that; or
   - (b) an owner decision, recorded in the repository, that the lines may differ until a named phase, with that phase carrying the work.
2. B10: the owner confirms `docs-matrix@v1` (recommended: DM-031 and DM-033 restate the V1-02 obligations); then close the row in `standards-applicability.md`.
3. B8: correct the three stale statements.
4. Then the same status change as for V1-01: `done`, `implementationCommit` `1904e9574cd44a87c9a85535690eff8b82897c7b`, evidence with this acceptance and the B7 result, a dated dev-note entry that names #465 for the v0 half, and the crosswalk sentence.

## Recommended, not blocking

- `baseline.mjs` is the only check of the V1-01 fixture, and no verify script runs it. `docs/product/v1/README.md` does not list it or `validate-examples.mjs` among the commands. Add both there, and `baseline.mjs` to a gate.
- Current v0 site, outside V1-02: my link check found 6 broken internal links (for example `/aibox//aibox/themes/chooser/` on the themes page).
- V1-19 follow-up: `docs/dev-notes/V1-19-lts-v0-port.patch` no longer applies to `lts/v0` (`git apply --check` on an export of `a46343b13`: `render-image.html: already exists`; #579 added that file). Regenerate it before the port, together with B7.

## Limits of this review

- Not run: phase gates, J-DM journeys, browser checks, host journeys. V1-19 and V1-20 evidence was read, not repeated.
- The link check covers `href` and `src` to files inside each built tree, not anchors or other sites.
- Pull request state was taken from Git history, not from GitHub (API rate limit).
