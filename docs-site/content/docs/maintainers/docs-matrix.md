---
title: "The documentation matrix"
description: "The release manifest, candidate record, site profile, stamp, archive layout, immutability rule and preservation guard."
weight: 10
---

# The documentation matrix

## applies-to

This page applies to the publication branch `gh-pages` and to the tools in `scripts/`. One site serves two lines: the stable v0.x line at the site root and the v1.x preview line below `v1.x/`. Each published release keeps its own archive tree.

Only `scripts/maintain.sh docs-deploy` changes `gh-pages` (see [Deploying the documentation](deploy.md)); every rule below is checked by that command before it pushes.

## The manifest

`releases.json` at the site root (schema version 2) lists every line and every release. A line holds `releases[]`, the entries shown in the dropdown, and `hidden[]`, the withdrawn or unlisted entries. Each entry has an identity: `candidate` with a `candidateId`, a `sourceTree` and the `binaries`, or `legacy` for archives published before the matrix existed. The `candidateId` is the SHA-256 of the canonical JSON of the version, the source tree and the binaries, so it survives the squash merge and the tag. The file is written in canonical form: two-space indent, sorted keys and a trailing newline. Check it with `scripts/docs-matrix manifest check releases.json`.

## The candidate record

A release is published only from its candidate record: a JSON file with the version, the line, the 40-hex `sourceTree`, the informative `sourceCommit`, one binary per target (`target`, `file`, `sha256`), the documented `journeys` and the `releaseNotes` file with its digest. The build refuses a dirty worktree and a HEAD whose tree differs from `sourceTree`. Compare an archive with the binary you have with `scripts/docs-matrix match`, which never runs the binary.

## The site profile

`docs-site/docs-matrix.json` is the profile of the line a source tree publishes: the `line`, the product name, the meta prefix, the repository URL, the menu class, the notice texts and the stale-page patterns. The tools are generic and read everything product-specific from this file. A source tree publishes only its own line: `--line` must equal the profile's.

## The stamp

Every archive, and every preview root, carries `candidate.json` at its top. It names the role (`archive` or `preview-root`), the version, the `candidateId`, the generator versions and `treeSha256`, the digest over the lines `<sha256>  <path>` of every file except the stamp (and, for a preview root, except the archive directories below it). `scripts/docs-matrix tree-digest DIR` prints it and `scripts/docs-matrix stamp write` writes it.

## The archive layout

| Path | Owner |
|------|-------|
| `index.html`, the v0.x pages | the v0.x line (current area) |
| `v0.x/<version>/` | an immutable v0.x archive |
| `v1.x/` | the v1.x preview root (current area) |
| `v1.x/<version>/` | an immutable v1.x archive |
| `releases.json`, `releases/index.html`, `.nojekyll` | shared files |

Ownership comes from the manifest, never from a directory scan. A file that no area owns is refused. Each archive is built with its own canonical base URL, so its links, canonical link, sitemap and dropdown stay inside the archive.

## The immutability rule

Once published, an archive is never rewritten: a repeat of the same candidate changes nothing, and another candidate for the same version is refused as `manifest_identity_changed`. A withdrawal moves the entry to `hidden[]` and leaves every file of the archive in place.

## The guard

The guard compares the commit that would be pushed with the remote head it builds on. It checks the manifest change, that every other line and every archive are byte-identical, that no file is a symbolic link or a submodule, that `.github/workflows/` is untouched and that the All releases page equals the page rendered from the manifest. It fails closed: any error while checking is a failed report with the rule `manifest_invalid`. Run it by hand with `scripts/docs-matrix preserve check` and audit a whole site with `scripts/docs-matrix site audit`.
