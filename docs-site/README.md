# aibox Documentation Site

This directory contains the public aibox documentation site. It uses
[Hugo](https://gohugo.io/) with the
[projectious.work brand theme](https://github.com/projectious-work/brand-theme-hugo-vanilla)
at v0.3.4.

## Installation

The site requires Hugo Extended, Go for Hugo Modules, and Node.js for the
theme's Tailwind build.

```bash
npm --prefix docs-site ci
hugo mod get github.com/projectious-work/brand-theme-hugo-vanilla@v0.3.4
hugo mod tidy
```

## Local Development

```bash
./scripts/maintain.sh docs-serve
```

This command starts a local development server on port 1316. Most changes are reflected live without having to restart the server.

## Build

```bash
./scripts/build-docs.sh
```

This command refreshes `data/theme_catalog.json` from the CLI's audited theme
source, then generates static content into `docs-site/public/`.

The releases menu always links to the current v0.x root and the v1.x preview.
When `DOCS_RELEASES_MANIFEST` points to a valid shared `releases.json`, the
build renders both release lines and their archives directly in the menu. The
manifest must have schema version 2 (`scripts/docs-matrix manifest check`).
Without it, the menu uses the standalone release list in `hugo.yaml`.
The manifest build keeps the generated theme catalog available to Hugo.

## Deployment

The repository release script deploys the docs of a release from its candidate
record. The same deployment by hand, from a clean checkout of the candidate's
tree:

```bash
./scripts/maintain.sh docs-deploy --line v0.x --version vX.Y.Z \
  --candidate dist/candidate-vX.Y.Z.json --dry-run
```

Without `--dry-run` the command adds one fast-forward commit to the `gh-pages`
branch; it never force-pushes and never changes a published archive.
`--version` without `--candidate` exits 2. The tools need the site manifest
`releases.json` in schema version 2 and refuse version 1; the one-off
migration (`--migrate`) runs from the v1 line on `main`.

### The candidate record

Write the record from the clean release commit, after the Linux archives are
built and before the tag:

```bash
./scripts/maintain.sh release X.Y.Z --steps phase0,checks,build
scripts/docs-matrix candidate record --version vX.Y.Z \
  --binary linux/amd64=dist/aibox-vX.Y.Z-x86_64-unknown-linux-gnu.tar.gz \
  --binary linux/arm64=dist/aibox-vX.Y.Z-aarch64-unknown-linux-gnu.tar.gz \
  --release-notes dist/RELEASE-NOTES.md
./scripts/maintain.sh release X.Y.Z --steps publish,docs,prompt
```

The record names the tree of HEAD, the archives with their SHA-256 and the
committed release notes. The release demands `dist/candidate-vX.Y.Z.json` (or
the file in `DOCS_CANDIDATE`) and a passing documentation dry run before it
creates the tag. An unattended release passes `--yes`.

The project does not use GitHub Actions for documentation
deployment. Do not use the generic `npm run deploy` path for this repository.
