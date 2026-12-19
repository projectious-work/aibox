---
title: "Publish, withdraw, migrate and recover"
description: "The deployment options, the dry run, the withdrawal, the migration and the recovery steps."
weight: 20
---

# Publish, withdraw, migrate and recover

## applies-to

This page applies to `scripts/deploy-docs.sh` and `./scripts/maintain.sh docs-deploy`, which pass their options to `scripts/docs-matrix deploy`. Run them from a clean checkout of the candidate's tree.

## How a deployment works

The command fetches the head H of the publication branch into a disposable repository, builds the change on it as one commit whose single parent is H, runs the guard on that exact commit and pushes it as a fast-forward, never forced. If the branch moved meanwhile, the push is refused and nothing changes. The previous manifest plus the requested change decide what is built, not a scan of the branch.

## Options

| Option | Meaning |
|--------|---------|
| `--line LINE` | The line to publish (required); it must equal the profile's line. |
| `--version V --candidate RECORD` | Publish release V from its record. `--version` without `--candidate` exits 2. |
| `--candidate RECORD` | Without `--version`: rebuild the current area from the record of the newest shown release. |
| `--withdraw V` | Hide V everywhere and keep its files. |
| `--unlist V` | Remove V from the dropdown, keep it on the All releases page. |
| `--migrate` | The one-off move from schema version 1 to 2. |
| `--dry-run` | Do everything except the push. |
| `--yes` | Do not ask before the push. |

Environment: `SITE_BASE_URL` must equal the `siteBase` of the published manifest, `PAGES_BRANCH` (default `gh-pages`) and `PAGES_REMOTE` (default `origin`; a remote name, a URL or a local bare repository). Exit codes: 0 published, nothing to change or dry run passed; 1 refused, nothing published; 2 usage error.

## The dry run

`--dry-run` fetches, builds, stages, commits locally and runs the guard, prints the guard report and the changed paths and then stops. It never pushes, so the remote head is unchanged afterwards.

## Publish a release

```text
./scripts/maintain.sh docs-deploy --line v1.x --version v1.1.0-alpha.1 --candidate dist/candidate-v1.1.0-alpha.1.json --dry-run
./scripts/maintain.sh docs-deploy --line v1.x --version v1.1.0-alpha.1 --candidate dist/candidate-v1.1.0-alpha.1.json
```

The release flow (`scripts/maintain.sh release`) checks this before it creates the tag and the GitHub release: the candidate record `dist/candidate-<tag>.json` (or the file named by `DOCS_CANDIDATE`) must exist, and the dry run above must pass, so a release cannot stop half-way on the documentation step. The record is made from the release branch before the tag: its `sourceTree` is the tree of `HEAD`, its `binaries` list the digest of every target and its `releaseNotes` name the committed notes file and page.

A newer release also moves the current area of its line. A release older than the newest shown one (a backfill) adds its archive and leaves the current area alone.

## Withdraw a release

`--withdraw V` moves the entry to `hidden[]` with the status `withdrawn`. If V was the newest shown release of the preview line, pass the record of the next one with `--candidate` so the preview root is rebuilt from it; with none left the root becomes the empty preview page. A stable line cannot lose its last release.

## Migrate from schema version 1

Run `--migrate` once, from the source tree of the preview line, before the first schema version 2 publication. It reads the old manifest and the listing, records every old archive as a `legacy` entry with its digest, hides the old preview archives and replaces the preview root by the empty page. The v0.x archives are left byte-identical. The `lts/v0` line carries the same tools before its first release after the migration.

## Recover

Nothing is published unless the guard passes, so most failures need only a repeat. If a guard rule refuses, read the report: the rule names the path. If the branch moved, repeat from the start. If a published release is wrong, withdraw it and publish a fixed candidate under the next version. Never edit an archive and never force-push the branch: restore it with a revert commit on top of the head if a bad state was pushed.
