# Documentation matrix: acceptance journeys

Normative. `interfaces.json` and the schemas prevail over this file. Journeys come in two kinds:

- **Offline** journeys (J-DM-01 to J-DM-13) run in the gate image (`localhost/aibox-docs-build:go1.27.0`, Go, Hugo Extended, Node, `jq`, `git`, module and npm caches primed) from a clean checkout. They need no network, no container engine and no browser. They build and validate from the fixtures of `fixtures/` (release manifests, site listings, small Hugo output trees, stand-in executables) and from local Hugo builds of the repository; a bare local git repository stands for the publication remote. J-DM-01 to J-DM-09 need no Hugo.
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
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/spec/docs-matrix/v1/schemas/<name>`. Every fixture of `fixtures/INDEX.json` validates against its schema with format checks and every `invalid` fixture is rejected. Every golden (versions, semantic errors, migration, menu models and HTML, navigation, preservation reports, archive reports, candidate matches) equals what `scripts/spec/docs_matrix_reference.py` computes. Every code of `interfaces.json` (`manifest.semanticErrors`, `archive.violationRules`, `preservation.rules`, `candidate.matching.rules`) occurs in at least one fixture and every code in a fixture is listed. Requirements and journeys cite each other with equal sets and every `ownerQuestions` entry is cited by `(Qn)`. `check-specs` reports no error for a path under `spec/docs-matrix/` (the 91 errors of environment-lifecycle@v2 and harness-state@v2 are upstream defects). Tracked files equal files on disk with nothing ignored.

### J-DM-02: Versions, channels and order

- **Kind:** offline.
- **Covers:** DM-001, DM-002.
- **Steps:** Feed every case of `fixtures/versions/cases.json` to the version parser of the checker (`manifest check` on a manifest holding the version, or the library function the implementation exposes to its unit tests), then sort the `ordering.input` list.
- **Expected:** Valid versions give the listed `line` and `channel`; invalid ones (`rc`, `+build`, leading zeros, no `v`, `alpha.0`, missing number) are rejected; the sorted list equals `ordering.descending`.

### J-DM-03: Manifest validation, migration and genericity

- **Kind:** offline.
- **Covers:** DM-003, DM-010, DM-011, DM-012, DM-013, DM-014, DM-015, DM-016, DM-018, DM-030, DM-091, DM-093.
- **Steps:** (a) Run `manifest check` on every valid fixture of `fixtures/manifests/` and every case of `semantic-cases.json`; (b) run it on `fixtures/manifests/invalid/*`; (c) run `manifest migrate fixtures/manifests/legacy-v1-shape.json --lines fixtures/manifests/legacy-line-config.json` and compare bytes with `legacy-v1-shape.migrated.json`; (d) run the checks on `m05-generic.json`; (e) re-serialize every valid fixture with the writer of the implementation and compare bytes.
- **Expected:** (a) valid manifests give `valid` true and each semantic case gives exactly its listed codes (the `not_canonical` case is checked on the file text); (b) every invalid fixture gives `errors` `["schema"]` and exit 1; (c) the migration equals the golden, keeps all three v0 entries and the old v1 alpha as a withdrawn unlisted legacy entry; (d) the generic site (other base URL, lines `v2.x` and `v3.x`, other paths) passes with no aibox constant needed; (e) bytes equal the canonical form. No manifest has a v1 entry with channel `stable`, a `Current` label on the preview line, or a published legacy entry on the preview line.

### J-DM-04: Candidate identity and tree digest

- **Kind:** offline.
- **Covers:** DM-004, DM-021, DM-022.
- **Steps:** (a) From `fixtures/candidates/alpha-1.record.json` and `beta-1.record.json` compute `candidateId` and compare with the `candidate.candidateId` of the manifest entries of `m03-matrix.json`; change in turn the commit, one binary digest and the version in a copy and recompute; (b) compute `tree-digest` of `fixtures/archives/alpha-1`, `beta-1` and (with `--root-of-line`) `preview-root`, and compare with the stamps and the manifest `docsTreeSha256`; (c) change one byte of a page and one byte of `candidate.json` in copies and recompute.
- **Expected:** (a) identities equal the manifest's, each change gives another identity; (b) digests equal the stamps, the digest of the preview root ignores the nested archive directory; (c) a changed page changes the digest, a changed `candidate.json` does not.

### J-DM-05: Binary, archive and manifest are one candidate

- **Kind:** offline.
- **Covers:** DM-006, DM-007.
- **Steps:** Run `match` for every case of `fixtures/candidates/cases.json` with the stand-in executables of `fixtures/candidates/bin/` (small shell scripts that answer `version` and `inspect` with canned output); then run the demo command `bin/<file> inspect --context local --project examples/minimal --format json` for the passing cases from a copy of the repository.
- **Expected:** Each case gives its expected verdict and rules (a binary of another candidate or target gives `binary_digest_mismatch`, a wrong version output `binary_version_mismatch`, the archive of another candidate `stamp_manifest_mismatch`). The demo command exits 0 and prints one JSON object. Nothing needs the network.

### J-DM-06: Releases dropdown model and HTML

- **Kind:** offline.
- **Covers:** DM-003, DM-014, DM-015, DM-040, DM-041, DM-042, DM-043, DM-044, DM-045, DM-046, DM-091.
- **Steps:** For every case of `fixtures/menus/cases.json` render the model and the HTML with the checker (`menu render`), extract the model back from the golden HTML with an independent HTML parser following `menu.structure`, and validate the models against `schemas/menu-model.schema.json`.
- **Expected:** Rendered model equals `model`, rendered HTML equals `html`, the extracted model equals the model. In the cases: v0 root and archives show `Current: v0.x` and every published listed v0 entry; the preview line is labelled `v1.x preview` and never `Current`; withdrawn and unlisted entries are absent; the newest prerelease is `latest` with its own accessible name and has a badge; exactly one item has `aria-current` where the base URL matches an entry and none in the local-build case; archive items carry `data-candidate-id`; the stale notice appears only when the active item is an archive; the generic site renders with its own line names.

### J-DM-07: Archive and preview-root trees

- **Kind:** offline.
- **Covers:** DM-007, DM-020, DM-021, DM-022, DM-023, DM-024, DM-025, DM-026, DM-027, DM-028, DM-030, DM-045.
- **Steps:** Run `archive check` for each case of `fixtures/archives/cases.json` (trees under `fixtures/archives/`, manifest and base URL as in the case).
- **Expected:** The valid trees (`alpha-1`, `beta-1`, `preview-root`, the legacy `v0-legacy`) report no violation; each `bad-*` tree reports exactly the listed violations (tampered page, wrong canonical URL, missing stamp, wrong candidate metadata, missing prerelease notice, URL of another archive in `llms.txt`, missing asset, root-relative reference, Docsy asset, stale v0 claim, undocumented journey, missing active menu item, edit link to a branch, missing required file, inconsistent stamp, missing dropdown, missing release-notes page, stale preview root).

### J-DM-08: Cross-line preservation

- **Kind:** offline.
- **Covers:** DM-008, DM-014, DM-017, DM-019, DM-029, DM-060, DM-061, DM-062, DM-063, DM-064, DM-065, DM-074, DM-093.
- **Steps:** For every case of `fixtures/preservation/cases.json` (and its `generic` member) apply `ops` to the base listing, then run `preserve check` with the base manifest and `manifestAfter` (the base manifest where null) for the `deploy` descriptor.
- **Expected:** Each report equals `expected`. A v1 deployment of a new alpha and a v0 deployment of a new release pass and leave the other line's files and entries equal; withdrawing a prerelease passes. A change to the other line's current area, an edit or removal in an existing archive (own or foreign line), a stray path, a manifest that drops entries or edits the other line, a downgrade to schema version 1, an identity change, an unexpected entry, an entry without archive and an archive without entry each give exactly their listed violations. Exit code is 1 exactly when the verdict is fail.

### J-DM-09: Cross-version navigation

- **Kind:** offline.
- **Covers:** DM-050.
- **Steps:** For every case of `fixtures/navigation/cases.json` run `nav resolve` with its arguments.
- **Expected:** Each result equals `expected`: the equivalent page where it exists and JavaScript is on, otherwise the target's home page, with the explanation only when a page path existed.

### J-DM-10: Deployment against a local remote

- **Kind:** offline.
- **Covers:** DM-008, DM-010, DM-017, DM-018, DM-029, DM-064, DM-065, DM-070, DM-071, DM-072, DM-073, DM-074, DM-090.
- **Steps:** Create a bare git repository as the publication remote (`PAGES_REMOTE`) holding a copy of the base site of `fixtures/preservation/base.listing.json` expanded into files and the manifest `m03-matrix.json` (and a second remote with the schema version 1 manifest). From a clean copy of the repository run `scripts/deploy-docs.sh --line v1.x --version v1.1.0-alpha.2 --candidate <record>` (Hugo build in the gate image), then `--dry-run` variants, a repeat, a repeat with another candidate for the same version, `--line v0.x` from the v1 source tree, a run with a dirty worktree, a run with a failing build, and a run that is killed after staging. Repeat from a source tree of `lts/v0` for `--line v0.x`.
- **Expected:** The first run pushes exactly one commit that adds the archive, changes the v1 preview root and the manifest and nothing else. `--dry-run` prints the report and leaves the remote's head unchanged. The repeat changes nothing (exit 0). Another candidate for the same version exits 1 with `manifest_identity_changed`. `--line v0.x` from the v1 source exits 2. A dirty worktree, a failing build, a failing guard and a killed run leave the remote head unchanged. The schema version 1 remote is migrated and keeps every old entry as `legacy`. The v0 run keeps every v1 file and entry. No file under `.github/workflows/` exists in the repository or is written to the remote.

### J-DM-11: Build matrix

- **Kind:** offline.
- **Covers:** DM-005, DM-020, DM-026, DM-028, DM-031, DM-032, DM-080.
- **Steps:** In the gate image (module and npm caches primed, no network) build with `scripts/build-docs.sh` from clean checkouts: the v0 current site (from `lts/v0`), the v1 preview root, an alpha archive and a beta archive of a test candidate record created from the checkout, with the stamp writer; build the alpha archive twice; run `archive check` on every tree against the manifest.
- **Expected:** All four builds succeed with one Hugo version and one theme module version recorded in the stamps; the builds refuse a dirty worktree and a HEAD that is not the record's commit; the archive checks report nothing; the two alpha builds have equal `treeSha256`; links and relative assets resolve; no Docsy asset is present; the release-notes page exists.

### J-DM-12: Rendered dropdown on both lines

- **Kind:** offline.
- **Covers:** DM-010, DM-025, DM-040, DM-047, DM-051, DM-080.
- **Steps:** On the trees of J-DM-11 extract the dropdown model of the home page and of a nested page of each site with an independent HTML parser, with scripts removed, and compare with `menu render` of the manifest used by the build.
- **Expected:** Entries, order, labels, accessible names and badges equal the model on all four sites; the active entry differs per site; both lines show the same entries; the HTML needs no script to hold the whole list; sitemap, `llms.txt` and the search index of the archives name only their own URLs.

### J-DM-13: Documentation and obligations

- **Kind:** offline.
- **Covers:** DM-073, DM-074, DM-090, DM-092.
- **Steps:** Read `docs-site/README.md`, `CONTRIBUTING.md`, the maintainer pages of the v1 site built in J-DM-11, `.github/` and the release process script or checklist.
- **Expected:** The documents describe the manifest, record, stamp, archive layout, immutability, guard, deploy options, dry run and recovery, each command named exists; the release process refuses to publish an alpha or beta without its matching built and checked archive; no `.github/workflows/` directory exists; the `lts/v0` deploy script is the same contract (checked on that branch with `git show`).

### J-DM-30: Browser matrix on a local static server

- **Kind:** host.
- **Covers:** DM-044, DM-045, DM-047, DM-048, DM-049, DM-050, DM-081, DM-082.
- **Steps:** On a disposable `linux/amd64` host a human confirms, serve the built matrix of J-DM-11 as one site (v0 root, v0 archives, v1 preview, alpha and beta archives, `releases.json`) with a local static server under the `/aibox/` path, and drive a real browser (JavaScript enabled and disabled, keyboard only): open the dropdown on each of the four sites, check the active entry, follow every entry with and without an equivalent page, use in-page search, load assets, and make the manifest request fail.
- **Expected:** The evidence validates under `schemas/host-evidence.schema.json` with every fact true: the dropdown lists the whole manifest without JavaScript; Enter, Space, Escape and Tab behave as `menu.keyboard`; exactly one item is current with `aria-current` and on an archive its `data-candidate-id` equals the page metadata; a missing equivalent page lands on the target's home page with the explanation; search and assets work; a failing manifest request leaves the list and shows no error.

### J-DM-31: Dry run against the real publication branch

- **Kind:** host.
- **Covers:** DM-071.
- **Steps:** A human with read access runs `scripts/deploy-docs.sh --line v1.x --version <version> --candidate <record> --dry-run` and the same for `--line v0.x` from `lts/v0`, against the real remote (`git fetch` needs the network).
- **Expected:** Both runs print a passing guard report against the real published manifest (schema version 1 migrated in staging), list only expected paths, and push nothing; the remote head is unchanged afterwards.

### J-DM-32: Deployment on a disposable Pages fork

- **Kind:** host.
- **Covers:** DM-064, DM-075, DM-082.
- **Steps:** A human creates a disposable fork whose Pages source is `gh-pages`, seeds it with a copy of the real publication branch, and runs in order: a v1 alpha deployment, a v0 release deployment, a v1 beta deployment, then a repeat of the alpha deployment. After each, run the guard against the previous and the new state and probe the canonical URLs.
- **Expected:** Each deployment passes the guard in both directions; v0 files and entries are equal after the v1 deployments and v1 files and entries after the v0 one; the repeat changes nothing; the home page, the manifest and the new archive answer 200 and the served manifest equals the pushed one; the evidence validates and names the candidate.

### J-DM-33: Published artifact and published documentation

- **Kind:** host.
- **Covers:** DM-005, DM-006, DM-007, DM-082, DM-083.
- **Steps:** A human with network access downloads the published alpha or beta binary for `linux/amd64`, the published `releases.json` and the archive of the same version from the published site, and runs `match` and the demo journey `aibox inspect --context local --project examples/minimal --format json`.
- **Expected:** The binary digest equals the manifest's, `aibox version` equals the version, the stamp and the manifest entry agree, the demo journey exits 0 with one JSON object, the documented command is on the archive's page, and the active dropdown entry of that archive carries the candidate's `candidateId`; evidence validates.
