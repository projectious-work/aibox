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

# The lts/v0 current site (the port patch applied to the recorded lts/v0 commit) has its own npm lock file (J-DM-11).
v0_base="$(sed -n 's/^v0_base=\([0-9a-f]*\).*/\1/p' "${ROOT_DIR}/scripts/verify-v1-19.sh")"
if [[ -n "${v0_base}" ]] && git -C "${ROOT_DIR}" cat-file -e "${v0_base}^{commit}" 2>/dev/null; then
  echo "prime: npm of the lts/v0 site at ${v0_base} with the port patch (fills ${npm_config_cache})" >&2
  v0_dir="$(mktemp -d)"
  trap 'rm -rf "${v0_dir:-}" "${out:-}"' EXIT
  git clone -q --no-hardlinks "${ROOT_DIR}" "${v0_dir}/v0"
  git -C "${v0_dir}/v0" checkout -q "${v0_base}"
  git -C "${v0_dir}/v0" apply "${ROOT_DIR}/docs/dev-notes/V1-19-lts-v0-port.patch"
  (cd "${v0_dir}/v0/docs-site" && npm ci --no-audit --no-fund >/dev/null)
fi

echo "prime: Go modules of the product (the chained gates build it; fills ${GOMODCACHE})" >&2
(cd "${ROOT_DIR}" && GOFLAGS=-mod=readonly go mod download)

echo "prime: the Python dependencies of the contract checker (fills ${UV_CACHE_DIR})" >&2
(cd "${ROOT_DIR}" && uv run --script scripts/spec/check-docs-matrix-fixtures.py >/dev/null)

echo "prime: one Hugo build fills ${HUGO_CACHEDIR}" >&2
out="$(mktemp -d)"
trap 'rm -rf "${v0_dir:-}" "${out:-}"' EXIT
(cd "${SITE}" && hugo --minify --destination "${out}" >/dev/null)
# Since theme v0.4.0 this build stores nothing in the Hugo cache: the theme comes from the Go module cache. The gate treats an
# empty directory as "never primed" (tests/acceptance/v1-19/dm19/core.py), so record that this script ran to its end.
hugo version > "${HUGO_CACHEDIR}/primed-by-docs-build.txt"
echo "prime: done" >&2
