#!/usr/bin/env bash
# Fill the caches the --network none documentation builds read (docs-matrix journeys J-DM-10 and J-DM-11).
# Run once WITH network inside the gate image, against cache volumes, then run the builds with --network none:
#
#   podman run --rm -v "$PWD":/w -w /w \
#     -v aibox-hugo-cache:/cache/hugo -v aibox-npm-cache:/cache/npm -v aibox-go-cache:/cache/go \
#     localhost/aibox-docs-build:go1.27.0 tools/docs-build/prime.sh
#   podman run --rm --network none -v "$PWD":/w -w /w -v ...same three volumes... \
#     -e DOCS_BUILD_OFFLINE=1 -e HUGO_CACHEDIR=/cache/hugo -e npm_config_cache=/cache/npm -e GOMODCACHE=/cache/go \
#     localhost/aibox-docs-build:go1.27.0 scripts/build-docs.sh ...
#
# Directories can be overridden with HUGO_CACHEDIR, npm_config_cache, GOMODCACHE and UV_CACHE_DIR (offline runs set UV_OFFLINE=1).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SITE="${ROOT_DIR}/docs-site"
export HUGO_CACHEDIR="${HUGO_CACHEDIR:-/cache/hugo}"
export npm_config_cache="${npm_config_cache:-/cache/npm}"
export GOMODCACHE="${GOMODCACHE:-/cache/go}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-/cache/uv}"
export GOFLAGS="${GOFLAGS:--mod=mod}"
mkdir -p "${UV_CACHE_DIR}" "${HUGO_CACHEDIR}" "${npm_config_cache}" "${GOMODCACHE}"

echo "prime: npm ci (fills ${npm_config_cache})" >&2
(cd "${SITE}" && npm ci --no-audit --no-fund)
echo "prime: verifying the offline install works" >&2
(cd "${SITE}" && rm -rf node_modules && npm ci --offline --no-audit --no-fund)

echo "prime: Go modules of the theme (fills ${GOMODCACHE})" >&2
(cd "${SITE}" && go mod download)

echo "prime: the Python dependencies of the contract checker (fills ${UV_CACHE_DIR})" >&2
(cd "${ROOT_DIR}" && uv run --script scripts/spec/check-docs-matrix-fixtures.py >/dev/null)

echo "prime: one Hugo build fills ${HUGO_CACHEDIR}" >&2
out="$(mktemp -d)"
trap 'rm -rf "${out}"' EXIT
(cd "${SITE}" && hugo --minify --destination "${out}" >/dev/null)
echo "prime: done" >&2
