# Documentation in the release process

Contract: `docs/specs/docs-matrix/v1`. Tools: `scripts/docs-matrix`, `scripts/build-docs.sh`, `scripts/deploy-docs.sh`. Reference for readers: the maintainer pages of the v1 site and `docs-site/README.md`.

## Candidates

1. A release candidate has a record (version, line, `sourceTree`, binaries with digests, journeys, release-notes file and digest). The source tree contains `release-notes/<version>.md` and the changelog page `docs-site/content/changelog/release-<version with dashes>.md`.
2. `./scripts/maintain.sh release <version>` runs the `docs` step with `DOCS_CANDIDATE` (default `dist/candidate-<tag>.json`); a missing record stops the step. `docs-deploy --version` without `--candidate` exits 2.
3. Run the same command with `--dry-run` first. It prints the guard report and the changed paths and pushes nothing.
4. The real run fetches the remote head, makes one commit on it, guards that commit and pushes a fast-forward. Nothing is ever forced.

## Withdrawals

`docs-deploy --line LINE --withdraw VERSION` hides the release from the dropdown and the All releases page and keeps its files. If it was the newest preview release, pass the record of the next one with `--candidate`; with none left the preview root becomes the empty page. A faulty release is withdrawn and replaced by the next version, never edited. `--unlist VERSION` removes only the dropdown entry.

## Migration

Before the first schema version 2 publication, run `docs-deploy --line v1.x --migrate` (dry run first). The `lts/v0` line must carry the same tools first: apply `docs/dev-notes/V1-19-lts-v0-port.patch` on a branch of `lts/v0` and release from it. Until then the v0 deploy script cannot publish to a schema version 2 site.

## Recovery

Repeat from the start when the branch moved. Read the guard report when a rule refuses. Restore a bad pushed state with a revert commit on the head; never force-push `gh-pages` and never edit an archive.
