# aibox documentation site

The v1 preview is built with Hugo Extended and the pinned
[`brand-theme-hugo-vanilla`](https://github.com/projectious-work/brand-theme-hugo-vanilla)
Hugo module (`v0.3.4`), matching the v0.x documentation line. Its Node assets
are locked in `package-lock.json`; do not install a floating theme checkout or
reintroduce Docsy, Bootstrap, or Font Awesome.

## Prerequisites

- Hugo Extended `0.157.0` or newer
- Go (the Hugo module declares Go `1.22`)
- Node.js `18` or newer and npm

## Local preview and build

From the repository root, start the live v1 preview at
`http://localhost:1316/aibox/v1.x/`:

```sh
./scripts/maintain.sh docs-serve
```

To make the production build with the repository base path:

```sh
./scripts/build-docs.sh
```

`build-docs.sh` needs `hugo`, `go`, `npm`, `jq` and `python3` (the gate image
`localhost/aibox-docs-build:go1.27.0` has them). `DOCS_RELEASES_MANIFEST` names
the schema version 2 `releases.json` the dropdown is built from (checked with
`scripts/docs-matrix manifest check`). `--candidate RECORD` (or
`DOCS_CANDIDATE`) builds an archive from a candidate record: it refuses a dirty
worktree and a HEAD whose tree differs from the record's `sourceTree`, derives
the base URL, the role and the stamp, and writes `candidate.json`.
`DOCS_BUILD_OFFLINE=1` installs with `npm ci --offline` and Go with
`GOPROXY=off` for `--network none` runs; fill the caches first with
`tools/docs-build/prime.sh`. Other arguments pass through to Hugo:

```sh
./scripts/build-docs.sh --destination /tmp/aibox-v1-docs
```

## The documentation matrix

The maintainer pages in the built site (`docs/maintainers/`) are the full
reference; this is the summary. The contract is `docs/specs/docs-matrix/v1`.

- **Manifest**: `releases.json` (schema version 2) at the site root lists each
  line's shown `releases[]` and its `hidden[]` entries (withdrawn, unlisted);
  identity is `candidate` (`candidateId`, `sourceTree`, `binaries`) or `legacy`.
- **Candidate record**: the JSON file a release is published from (version,
  line, `sourceTree`, binaries with digests, journeys, release-notes file).
- **Profile**: `docs-site/docs-matrix.json` holds everything product-specific
  (line, product, meta prefix, repository URL, notices, stale-page patterns);
  `docs-site/docs-matrix-lines.json` configures the migration.
- **Stamp**: `candidate.json` at the top of each archive and preview root,
  with `treeSha256` over every file except the stamp.
- **Archive layout**: `v0.x/<version>/` and `v1.x/<version>/` are immutable
  archives; the v0.x pages at the root and `v1.x/` are the current areas;
  `releases.json`, `releases/index.html` and `.nojekyll` are shared.
- **Immutability**: a published archive is never rewritten; another candidate
  for a published version is refused.
- **Guard**: `scripts/docs-matrix preserve check` runs on the exact commit
  before the push and fails closed; `site audit` checks a whole tree.

Release notes live in `release-notes/<version>.md` and the changelog page in
`docs-site/content/changelog/release-<version with dashes>.md`; both are in the
candidate's source tree.

### The candidate record

A release is published from `dist/candidate-<tag>.json`. Write it from the clean HEAD of the release branch, after the binaries are built
and before the tag, with the checker (it only reads the repository and the files you name, and never tags, publishes or deploys):

```sh
scripts/docs-matrix candidate record --version v1.1.0-alpha.1 \
  --binary linux/amd64=dist/aibox-linux-amd64 --binary linux/arm64=dist/aibox-linux-arm64 \
  [--targets linux/amd64,linux/arm64] [--journeys FILE] [--release-notes FILE] [--notes-page PAGE] [--output FILE]
```

The record holds the version and line, the git tree id and commit of HEAD, one binary per `--binary` (target, file name, SHA-256) sorted
by target, the documented journeys (default `docs-site/candidate-journeys.json`) and the release-notes file (default
`release-notes/<version>.md`, which must be committed) with its digest. It is validated against the record schema. The command refuses a
dirty working tree, a missing binary or notes file, a target named in `--targets` without a binary, and an existing record that differs
(an identical one is kept). Then `scripts/maintain.sh release X.Y.Z` demands the record and a documentation dry run before it tags.

### Deploy

```sh
./scripts/maintain.sh docs-deploy --line v1.x --version VERSION --candidate RECORD [--dry-run] [--yes]
./scripts/maintain.sh docs-deploy --line v1.x --withdraw VERSION [--candidate NEXT_RECORD]
./scripts/maintain.sh docs-deploy --line v1.x --unlist VERSION
./scripts/maintain.sh docs-deploy --line v1.x --migrate
```

The deployment fetches the remote head H, builds one commit with H as its only
parent, runs the guard on it and pushes a fast-forward, never forced.
A dry run (`--dry-run`) builds and checks everything, then stops before the push and leaves the remote unchanged. A withdrawal
keeps the files and hides the entry. `--migrate` is the one-off schema 1 to 2
move. `PAGES_REMOTE` may be a local bare repository, which is how the tests run
(`python3 scripts/docs_matrix/tests/test_deploy.py` in the gate image).
Recovery: repeat from the start if the branch moved; withdraw a bad release and
publish a fixed candidate as the next version; restore a bad pushed state with a
revert commit, never a force push. Details: the maintainer pages.

The release flow demands the candidate record (`dist/candidate-<tag>.json` or `DOCS_CANDIDATE`) and a passing dry run
before it creates the tag and the GitHub release (`release_docs_preflight` in `scripts/maintain.sh`).

Public publication stays a reviewed release step: do not deploy for ordinary
content edits.

## Content workflow

1. Confirm the feature contract in `docs/specs/<slug>/vN/` (or, for phases without
   their own specification yet, `docs/product/v1/`) and its phase in
   `roadmap.yaml` before writing product instructions. The specification is the design source until
   an implementation phase proves the behavior.
2. Add or update audience-specific pages in `docs-site/content/` with the
   implementation. Label planned examples clearly; do not present them as
   runnable until checked against the candidate implementation.
3. Preview with `./scripts/maintain.sh docs-serve`, then run
   `./scripts/build-docs.sh` after the final content change.
4. Check page links, navigation, code examples, and the generated v1 preview
   labels. For documentation foundation changes, also build the v0 current
   site from its release-line checkout and confirm its root/current label.
5. Include changed paths, intended audience, the phase's docs deliverable,
   and build/check results in phase evidence. Publication remains part of the
   reviewed release workflow.

The stable site root remains the current v0.x documentation. The `/v1.x/`
tree is visibly a preview until a separately approved stable-v1 promotion.
Current content that describes the earlier alpha design is withheld from the
public v1 build; it is retained only as migration source while phase-specific
replacement docs are written.
