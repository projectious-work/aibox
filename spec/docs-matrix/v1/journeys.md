# Documentation matrix: acceptance journeys

Normative. `interfaces.json` and the schemas prevail over this file. Journeys come in two kinds:

- **Offline** journeys (J-DM-01 to J-DM-14) run in the gate image (`localhost/aibox-docs-build:go1.27.0`) as `interfaces.json` `gate` states: `--network none`, named volumes for the Hugo, npm and Go module caches filled by one documented online prime step, `npm ci --offline`, `jq` installed in the image, the `lts/v0` commit pinned and recorded. They need no network at run time, no container engine inside and no browser. They build and validate from the fixtures of `fixtures/` (release manifests, site listings, small Hugo output trees, stand-in executables, the two published scripts) and from local Hugo builds of the repository; a bare local git repository stands for the publication remote. J-DM-01 to J-DM-09 and J-DM-14 need no Hugo (J-DM-14 needs node).
- **Host** journeys (J-DM-30 to J-DM-33) need a real browser (J-DM-30, still no network), the real remote or a disposable GitHub Pages fork (J-DM-31, J-DM-32) or the published release (J-DM-33), and a human who confirms a disposable `linux/amd64` host and approves every network write. Evidence follows `schemas/host-evidence.schema.json`. Nothing in a host journey publishes to the real `gh-pages` branch; the real publication is the release process's own step, verified afterwards by J-DM-33.

## Common setup (offline)

- Every run uses a temporary directory and a temporary home; no developer settings, credentials or network are used. Fixture paths are relative to `spec/docs-matrix/v1/`.
- "The checker" is the executable of `interfaces.json` `checker`; a test may call the same logic through a library of the implementation when the journey says so, but a journey passes only for an implementation of that executable's commands.
- Reports and models are compared as canonical JSON; manifests as bytes.

## Journeys

### J-DM-01: Contract coherence

- **Kind:** offline.
- **Covers:** DM-094.
- **Steps:** Run `uv run --script scripts/spec/check-docs-matrix-fixtures.py` and `python3 .standards/standards.py check-specs --base origin/main`.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/spec/docs-matrix/v1/schemas/<name>`. Every fixture of `fixtures/INDEX.json` validates against its schema with format checks and every `invalid` fixture is rejected. Every golden (versions, semantic errors, migration, menu models and HTML, the All releases page, navigation, preservation reports, audit reports, archive reports, candidate matches) equals what `scripts/spec/docs_matrix_reference.py` computes. The two published `release-menu.js` blobs (`4bf9b8ef`, `e709a3fd`), run by node against the fixture manifests, render the entries and labels of `fixtures/legacy-client/cases.json`. Every preservation case names its `targetRule`, which the report must contain, and every rule of `preservation.rules` is the target of at least one case. Every code of `interfaces.json` (`manifest.semanticErrors`, `archive.violationRules`, `preservation.rules`, `candidate.matching.rules`) occurs in at least one fixture and every code in a fixture is listed. Requirements and journeys cite each other with equal sets and every `ownerQuestions` entry is cited by `(Qn)`. `check-specs` reports no error for a path under `spec/docs-matrix/` (the 91 errors of environment-lifecycle@v2 and harness-state@v2 are upstream defects). Tracked files equal files on disk with nothing ignored.

### J-DM-02: Versions, channels and order

- **Kind:** offline.
- **Covers:** DM-001, DM-002.
- **Steps:** Feed every case of `fixtures/versions/cases.json` to the version parser of the checker (`manifest check` on a manifest holding the version, or the library function the implementation exposes to its unit tests), then sort the `ordering.input` list.
- **Expected:** Valid versions give the listed `line` and `channel`; invalid ones (`rc`, `+build`, leading zeros, no `v`, `alpha.0`, missing number) are rejected; the sorted list equals `ordering.descending`.

### J-DM-03: Manifest validation, migration and genericity

- **Kind:** offline.
- **Covers:** DM-003, DM-010, DM-011, DM-012, DM-013, DM-014, DM-015, DM-016, DM-018, DM-030, DM-091, DM-093.
- **Steps:** (a) Run `manifest check` on every valid fixture of `fixtures/manifests/` and every case of `semantic-cases.json`; (b) run it on `fixtures/manifests/invalid/*`; (c) run `manifest migrate fixtures/manifests/legacy-v1-shape.json --lines fixtures/manifests/legacy-line-config.json --listing fixtures/preservation/legacy.listing.json` and compare bytes with `legacy-v1-shape.migrated.json`; (d) run the checks on `m05-generic.json`; (e) re-serialize every valid fixture with the writer of the implementation and compare bytes.
- **Expected:** (a) valid manifests give `valid` true and each semantic case gives exactly its listed codes (the `not_canonical` case is checked on the file text); (b) every invalid fixture gives `errors` `["schema"]` and exit 1, including the legacy shape, a stray `listed` member and a missing `docsTreeSha256`; (c) the migration equals the golden: the three v0 entries stay shown with their tree digests and the old v1 alpha becomes a hidden, withdrawn legacy entry; (d) the generic site (other base URL, lines `v2.x` and `v3.x`, other paths) passes with no aibox constant needed; (e) bytes equal the canonical form. No manifest has a v1 entry with channel `stable`, a `Current` label on the preview line, or a shown legacy entry on the preview line.

### J-DM-04: Candidate identity and tree digest

- **Kind:** offline.
- **Covers:** DM-004, DM-021, DM-022.
- **Steps:** (a) From `fixtures/candidates/alpha-1.record.json` and `beta-1.record.json` compute `candidateId` and compare with the `candidate.candidateId` of the manifest entries of `m03-matrix.json`; change in turn the source tree, one binary digest, the version and the informational `sourceCommit` in a copy and recompute; (b) compute `tree-digest` of `fixtures/archives/alpha-1`, `beta-1` and (with `--root-of-line`) `preview-root`, and compare with the stamps and the manifest `docsTreeSha256`; (c) change one byte of a page and one byte of `candidate.json` in copies and recompute.
- **Expected:** (a) identities equal the manifest's, each change of source tree, binary or version gives another identity and a change of `sourceCommit` gives the same one; (b) digests equal the stamps, the digest of the preview root ignores the nested archive directory; (c) a changed page changes the digest, a changed `candidate.json` does not.

### J-DM-05: Binary, archive, manifest and MCP are one candidate

- **Kind:** offline.
- **Covers:** DM-006, DM-007, DM-084.
- **Steps:** (a) Run `match` for every case of `fixtures/candidates/cases.json` with the stand-in executables of `fixtures/candidates/bin/` (small shell scripts that answer `version` and `inspect`), passing `--version-output` as the case says; (b) run the demo command with the passing stand-ins from a copy of the repository; (c) build `aibox` from the checkout, run the demo command on `examples/minimal` and the same `inspect_workspace` request through `aibox mcp serve --context local` with a real MCP client (the client of the operator-interface@v2 parity journeys), and compare by `parity.compare`.
- **Expected:** (a) Each case gives its expected verdict, rules and unchecked list (a binary of another candidate or target gives `binary_digest_mismatch`, a wrong version output `binary_version_mismatch`, the archive of another candidate `stamp_manifest_mismatch`, no supplied output `binary_version_unchecked` with verdict pass); `match` never starts a process. (b) The demo command exits 0 and prints one JSON object. (c) The CLI and MCP results are equal in every member of `parity.compare` after removing `parity.ignored`. Nothing needs the network.

### J-DM-06: Releases dropdown model and HTML

- **Kind:** offline.
- **Covers:** DM-003, DM-014, DM-015, DM-040, DM-041, DM-042, DM-043, DM-044, DM-045, DM-046, DM-091.
- **Steps:** For every case of `fixtures/menus/cases.json` render the model and the HTML with the checker (`menu render`, with the case's profile), extract the model back from the golden HTML with an independent HTML parser following `menu.structure`, and validate the models against `schemas/menu-model.schema.json`.
- **Expected:** Rendered model equals `model`, rendered HTML equals `html`, the extracted model equals the model. In the cases: v0 root and archives show `Current: v0.x` and every shown v0 entry; the preview line is labelled `v1.x preview` and never `Current`; hidden entries (withdrawn and unlisted) are absent; the newest shown prerelease is `latest` with its own accessible name and a badge; exactly one item has `aria-current` where the base URL matches an entry and none in the local-build case; archive items carry `data-candidate-id`; every dropdown ends with the All releases link and its note says the list is a snapshot; the generic site renders with its own line names and summary class.

### J-DM-07: Archive and preview-root trees

- **Kind:** offline.
- **Covers:** DM-007, DM-020, DM-021, DM-022, DM-023, DM-024, DM-025, DM-026, DM-027, DM-028, DM-030, DM-045, DM-093.
- **Steps:** Run `archive check` for each case of `fixtures/archives/cases.json` (trees under `fixtures/archives/`, manifest, profile, base URL and repository as in the case).
- **Expected:** The valid trees (`alpha-1`, `beta-1`, `preview-root`, the legacy `v0-legacy`, the empty preview root, the stable archive `v0-new`, the generic archive) report no violation, including a prose disclaimer that names a v0 file, relative, root-relative and absolute references, Markdown and RSS files. Each `bad-*` tree reports exactly the listed violations (tampered page, wrong canonical URL, missing stamp, wrong candidate metadata, missing prerelease notice, URL of another archive in `llms.txt`, in a Markdown file and in the RSS file, missing asset, root-relative and `../` escapes, Docsy asset, v0 command in code, undocumented journey, missing active menu item, missing All releases item, edit link to a branch, missing required file, inconsistent stamp, missing dropdown, missing release-notes page, wrong release-notes digest, stale preview root, empty root while a release exists, missing archived notice on a stable archive).

### J-DM-08: Cross-line preservation, migration and audit

- **Kind:** offline.
- **Covers:** DM-008, DM-013, DM-014, DM-017, DM-018, DM-019, DM-029, DM-060, DM-061, DM-062, DM-063, DM-064, DM-065, DM-066, DM-067, DM-068, DM-074, DM-078, DM-091, DM-093.
- **Steps:** For every case of `fixtures/preservation/cases.json` (members `cases`, `generic`, `migration`, `audit`) apply `ops` to the listing, then run `preserve check` (or `site audit` for the audit member) with the base manifest and `manifestAfter` (the base manifest where null) for the `deploy` descriptor.
- **Expected:** Each report equals `expected`. For both directions on the aibox site and for both lines of the generic site: a deployment of a new release, a withdrawal and an unlisting pass and leave the other line's files and entries equal. A change to the other line's current area, an edit or removal in an existing archive (own or other line), a stray path, dropped entries, an edited label of the other line, a downgrade to schema version 1, a changed setting (channels, role, label, site base, an added or removed line), an identity change, an edited channel, an unexpected or legacy new entry, an entry without archive, an archive without entry, a wrong tree digest, a symbolic link and an invalid manifest each give exactly their listed violations. The migration case passes and the lossy, v0-touching and unmigrated cases fail as listed. `site audit` reports the tampered, missing, extra and symlink cases. Exit code is 1 exactly when the verdict is fail; an internal error is a fail report.

### J-DM-09: Cross-version navigation

- **Kind:** offline.
- **Covers:** DM-050.
- **Steps:** For every case of `fixtures/navigation/cases.json` run `nav resolve` with its arguments.
- **Expected:** Each result equals `expected`: the equivalent page where it exists and JavaScript is on, otherwise the target's home page, with the explanation only when a page path existed.

### J-DM-10: Deployment against a local remote

- **Kind:** offline.
- **Covers:** DM-008, DM-010, DM-017, DM-018, DM-053, DM-029, DM-030, DM-064, DM-065, DM-067, DM-070, DM-071, DM-072, DM-073, DM-074, DM-076, DM-077, DM-078, DM-085, DM-090.
- **Steps:** In the gate image (as `gate.run` states) create a bare git repository as the publication remote (`PAGES_REMOTE`) holding the base site expanded from `fixtures/preservation/base.listing.json` with `m03-matrix.json`, and a second remote with the schema version 1 site of `legacy.listing.json`. From a clean copy of the repository (and, for v0, of the recorded `lts/v0` commit) run `scripts/maintain.sh docs-deploy --line v1.x --version <V> --candidate <record>` and: `--dry-run`; a repeat; a repeat with another candidate for the same version; `--line v0.x` from the v1 source tree; a missing `--candidate`; a dirty worktree; a HEAD whose tree is not the record's; a failing build; a killed run after staging; a `SITE_BASE_URL` that differs from the manifest; `--withdraw` of the newest release with and without a remaining release; the preview line without `--version`; `--migrate` on the second remote; `--line v0.x` from the v1 source tree with its profile (exit 2, profile `line` differs); a dry run by a reader without push rights (`authorizationChecked` false); `--unlist`; a backfill of an older version; and a run in which another process advances the remote branch between the guard and the push, and one in which a symbolic link is injected into the staged tree. Repeat the main run for `--line v0.x` from `lts/v0`.
- **Expected:** The first run pushes exactly one fast-forward commit that adds the archive, the All releases page, the new manifest and the rebuilt preview root and nothing else, with the trailers of `deploy.commit`. `--dry-run` prints the report and leaves the remote head unchanged. The repeat changes nothing (exit 0). Another candidate for the same version exits 1 with `manifest_identity_changed`. `--line v0.x` from the v1 source and a missing `--candidate` exit 2 before any build. A dirty worktree, a wrong tree, a failing build, a failing guard, a killed run, a differing base URL, the race and the symlink leave the remote head unchanged (exit 1) and never force-push. The withdrawal changes no archive file and rebuilds or empties the preview root. The preview line without `--version` rebuilds only from a record of the newest release and otherwise exits 2. The migration keeps every old archive byte for byte, keeps every old entry as `legacy`, hides the old v1 alpha and replaces the old preview root by the empty state. The v0 run keeps every v1 file and entry. No file under `.github/workflows/` exists in the repository or is written to the remote.

### J-DM-11: Build matrix

- **Kind:** offline.
- **Covers:** DM-005, DM-020, DM-026, DM-027, DM-028, DM-031, DM-032, DM-033, DM-080, DM-085.
- **Steps:** In the gate image (as `gate.run` states, after the documented prime step) build with `scripts/build-docs.sh` from clean checkouts: the v0 current site (from the recorded `lts/v0` commit), the v1 preview root, an alpha archive and a beta archive of test candidate records created from the checkout, each with its stamp; build the alpha archive twice; run `archive check` on every tree against the manifest, with the profile of its source tree and `--repo` at the checkout; run the stale-claim check on the real content of the v1 pages.
- **Expected:** All four builds succeed with one Hugo version and one theme module version recorded in the stamps; the builds refuse a dirty worktree and a HEAD whose tree is not the record's; the archive checks report nothing; relative and root-relative references emitted by the theme (`relURL`) stay inside the tree; the two alpha builds have equal `treeSha256`; no Docsy asset is present; the release-notes page exists and its digest matches; edit links point to the tag; the dropdown partial and `release-menu.js` are the repository's own and the script is loaded when the build has release data.

### J-DM-12: Rendered dropdown on both lines

- **Kind:** offline.
- **Covers:** DM-010, DM-025, DM-033, DM-040, DM-047, DM-051, DM-080.
- **Steps:** On the trees of J-DM-11 extract the dropdown model of the home page and of a nested page of each site with an independent HTML parser, with scripts removed, and compare with `menu render` of the manifest used by the build.
- **Expected:** Entries, order, labels, accessible names, badges and the All releases item equal the model on all four sites; the active entry differs per site; both lines show the same entries; the HTML needs no script to hold the whole build-time list; sitemap, `llms.txt`, Markdown projections and the search index of the archives name only their own URLs.

### J-DM-13: Documentation and obligations

- **Kind:** offline.
- **Covers:** DM-073, DM-074, DM-085, DM-090, DM-092.
- **Steps:** Read `docs-site/README.md`, `CONTRIBUTING.md`, the maintainer pages of the v1 site built in J-DM-11, `.github/`, `scripts/maintain.sh` and `tools/docs-build/` at the checkout, and the `lts/v0` deploy script, `release-menu.js` and profile at the recorded commit (`git show`).
- **Expected:** The documents describe the manifest, record, profile, stamp, archive layout, immutability, guard, deploy options, dry run, withdrawal, migration and recovery, and every command named exists; `scripts/maintain.sh docs-deploy` passes `--candidate` through and refuses an alpha or beta without it; the Containerfile installs `jq` and `tools/docs-build/prime.sh` exists; no `.github/workflows/` directory exists; the `lts/v0` deploy script implements the same contract and was ported before or with the first schema version 2 publication.

### J-DM-14: Published scripts and the All releases page

- **Kind:** offline.
- **Covers:** DM-052, DM-053, DM-046, DM-048.
- **Steps:** (a) With node, run both published `release-menu.js` blobs of `fixtures/legacy-client/` (`release-menu.docsy.js` = `4bf9b8ef`, `release-menu.lts-v0.js` = `e709a3fd`) through `harness.mjs` against the manifests of `fixtures/legacy-client/cases.json`; (b) run the script of the checkout against a manifest of an unknown `schemaVersion`, an invalid manifest and a failing fetch; (c) run `site releases-page` for the cases of `fixtures/releases/cases.json`.
- **Expected:** (a) Each blob renders exactly the expected entries and labels: only `releases[]` entries, never a hidden (withdrawn or unlisted) one, the active item as the page URL says, and no label of the form `Current (` followed by a prerelease or null (a preview line reads `Current (preview)` in the docsy blob and `v1.x preview` in the other); (b) the Hugo-rendered list is left untouched and nothing visible is raised; (c) the page equals the golden: every line's current link and every published entry of `releases[]` and `hidden[]`, withdrawn entries omitted, newest first.

### J-DM-30: Browser matrix on a local static server

- **Kind:** host.
- **Covers:** DM-052, DM-044, DM-045, DM-047, DM-048, DM-049, DM-050, DM-081, DM-082.
- **Steps:** On a disposable `linux/amd64` host a human confirms, build the matrix of J-DM-11 with `SITE_BASE_URL=http://127.0.0.1:<port>/aibox/` and serve it as one site (v0 root, v0 archives, v1 preview, alpha and beta archives, `releases.json`, the All releases page) with a local static server under `/aibox/`, and drive a real browser (JavaScript enabled and disabled, keyboard only): open the dropdown on each of the four sites and on a legacy v0 archive page of each published `release-menu.js` blob (a v0.28 to v0.33 archive, and a v0.35 archive), check the active entry, follow every entry with and without an equivalent page, use in-page search, load assets, and make the manifest request fail.
- **Expected:** The evidence validates under `schemas/host-evidence.schema.json` with every fact true: the dropdown lists the whole build-time list without JavaScript; Enter, Space, Escape and Tab behave as `menu.keyboard`; exactly one item is current with `aria-current` and on an archive its `data-candidate-id` equals the page metadata; a missing equivalent page lands on the target's home page with the explanation; search and assets work; a failing manifest request leaves the list and shows no error; on both legacy v0 pages, with JavaScript on, the list shows no withdrawn or unlisted entry and no item reads `Current (` followed by a prerelease or null; the All releases page is current.

### J-DM-31: Dry run against the real publication branch

- **Kind:** host.
- **Covers:** DM-068, DM-071.
- **Steps:** A human with read access runs `scripts/maintain.sh docs-deploy --line v1.x --version <version> --candidate <record> --dry-run` and the same for `--line v0.x` from the recorded `lts/v0` commit, against the real remote (`git fetch` needs the network), then `site audit` on the fetched head.
- **Expected:** Both runs print a passing guard report against the real published manifest (schema version 1 migrated in staging, or version 2), list only expected paths, and push nothing; the remote head is unchanged afterwards; `site audit` reports every legacy archive's digest as recorded by the migration.

### J-DM-32: Deployment on a disposable Pages fork

- **Kind:** host.
- **Covers:** DM-064, DM-068, DM-075, DM-077, DM-082.
- **Steps:** A human creates a disposable fork whose Pages source is `gh-pages` and whose base URL is `https://<account>.github.io/aibox/`, seeds it with a site generated under that base: the four sites of J-DM-11 rebuilt with `SITE_BASE_URL` set to the fork, plus legacy-shaped archives generated from `fixtures/preservation/legacy.listing.json` under the fork base (the 35 real v0 archives cannot be rebuilt, and a copy of the real branch is not used), and runs in order: the migration, a v1 alpha deployment, a v0 release deployment, a v1 beta deployment, then a repeat of the alpha deployment. After each, run the guard and `site audit` against the previous and the new state and probe the canonical URLs.
- **Expected:** Each deployment passes the guard in both directions; v0 files and entries are equal after the v1 deployments and v1 files and entries after the v0 one; the repeat changes nothing; the home page, the manifest, the All releases page and the new archive answer 200 and the served manifest equals the pushed one; the evidence validates and names the candidate.

### J-DM-33: Published artifact and published documentation

- **Kind:** host.
- **Covers:** DM-005, DM-006, DM-007, DM-082, DM-083, DM-084.
- **Steps:** A human with network access downloads the published alpha or beta binary for `linux/amd64`, the published `releases.json` and the archive of the same version from the published site, runs the binary's `version` on the disposable host, and runs `match` (with that output) and the demo journey `aibox inspect --context local --project examples/minimal --format json`, then the same request through `aibox mcp serve` with a real MCP client.
- **Expected:** The binary digest equals the manifest's, `aibox version` equals the version, the stamp and the manifest entry agree, the demo journey exits 0 with one JSON object and the MCP result equals it by `parity.compare`, the documented command is on the archive's page, and the active dropdown entry of that archive carries the candidate's `candidateId`; evidence validates.
