#!/usr/bin/env bash
# Publish the documentation of one line to the publication branch (gh-pages): docs-matrix@v1 deployment.
#
#   scripts/deploy-docs.sh --line LINE [--version V --candidate RECORD | --withdraw V | --unlist V | --migrate]
#                          [--candidate RECORD] [--yes] [--dry-run]
#
# One script per source line (this one for the line of docs-site/docs-matrix.json; the lts/v0 copy implements the same contract).
# The logic is scripts/docs-matrix deploy; read docs/dev-notes/V1-19-docs-matrix.md and docs-site/README.md before using it.
# Environment: SITE_BASE_URL (must equal the siteBase of the published manifest), PAGES_BRANCH (default gh-pages), PAGES_REMOTE
# (default origin; a git remote name, path or URL, including a local bare repository).
# Exit: 0 published, nothing to change or dry run passed; 1 refused (nothing published); 2 usage error.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v python3 >/dev/null 2>&1 || { echo "deploy-docs: python3 is required." >&2; exit 1; }
command -v git >/dev/null 2>&1 || { echo "deploy-docs: git is required." >&2; exit 1; }
exec python3 -B "${ROOT_DIR}/scripts/docs-matrix" deploy "$@"
