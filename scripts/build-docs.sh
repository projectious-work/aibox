#!/usr/bin/env bash
# Build the documentation site with Hugo Extended, the pinned brand theme module and the locked Node assets.
#
#   scripts/build-docs.sh [--candidate RECORD] [hugo arguments...]
#
# Environment:
#   DOCS_BASE_URL            base URL of the build (default: the v0 current root)
#   DOCS_RELEASES_MANIFEST   release manifest (schema version 2) that the Releases dropdown is rendered from. Without
#                            it a local build uses the hand-written menu of the Hugo configuration; HUGO_DOCS_DEPLOYMENT=1
#                            (set by the deployment) makes that a build failure.
#   DOCS_BUILD_OFFLINE       set for the offline gate: npm ci --offline and no Go module proxy
#
# With --candidate (or DOCS_CANDIDATE) the build is the documentation of one candidate (docs-matrix@v1, DM-005): it refuses a
# dirty worktree and a HEAD whose tree is not the sourceTree of the record, writes the page metadata, the archive notice and
# the tag edit links, and stamps the output with candidate.json when the base URL is an archive or a preview root.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOCS_ROOT="${PROJECT_ROOT}/docs-site"
DOCS_MATRIX="${PROJECT_ROOT}/scripts/docs-matrix"
PROFILE="${DOCS_ROOT}/docs-matrix.json"
DOCS_BASE_URL="${DOCS_BASE_URL:-https://projectious-work.github.io/aibox/}"
BUILD_DIR="${DOCS_ROOT}/public"
CANDIDATE="${DOCS_CANDIDATE:-}"

die() { echo "build-docs: $*" >&2; exit 1; }

BUILD_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --candidate) [[ $# -ge 2 ]] || die "--candidate requires a value."; CANDIDATE="$2"; shift 2 ;;
    --candidate=*) CANDIDATE="${1#--candidate=}"; shift ;;
    --destination) [[ $# -ge 2 ]] || die "--destination requires a value."; BUILD_DIR="$2"; BUILD_ARGS+=("$1" "$2"); shift 2 ;;
    --destination=*) BUILD_DIR="${1#--destination=}"; BUILD_ARGS+=("$1"); shift ;;
    *) BUILD_ARGS+=("$1"); shift ;;
  esac
done
[[ "${BUILD_DIR}" == /* ]] || BUILD_DIR="${DOCS_ROOT}/${BUILD_DIR}"

for tool in hugo go npm; do
  command -v "${tool}" >/dev/null 2>&1 || die "${tool} is required (Hugo Extended, Go for the pinned module, Node with npm for the theme assets)."
done

WORK_DIR="$(mktemp -d)"
trap 'rm -rf -- "${WORK_DIR}"' EXIT
HUGO_ENV_ARGS=()
HUGO_CONFIG="hugo.yaml"
DATA_DIR="${WORK_DIR}/data"
mkdir -p "${DATA_DIR}"
cp -- "${PROFILE}" "${DATA_DIR}/docsmatrix.json"

ROLE=""
if [[ -n "${DOCS_RELEASES_MANIFEST:-}" ]]; then
  command -v python3 >/dev/null 2>&1 || die "python3 is required for the release manifest checker."
  [[ -f "${DOCS_RELEASES_MANIFEST}" && -r "${DOCS_RELEASES_MANIFEST}" ]] \
    || die "DOCS_RELEASES_MANIFEST must name a readable JSON file: ${DOCS_RELEASES_MANIFEST}"
  "${DOCS_MATRIX}" manifest check "${DOCS_RELEASES_MANIFEST}" >/dev/null \
    || die "DOCS_RELEASES_MANIFEST is not a valid schema version 2 releases.json (run: scripts/docs-matrix manifest check)."
  cp -- "${DOCS_RELEASES_MANIFEST}" "${DATA_DIR}/releases.json"
  record_args=()
  if [[ -n "${CANDIDATE}" ]]; then
    [[ -f "${CANDIDATE}" ]] || die "The candidate record does not exist: ${CANDIDATE}"
    record_args=(--record "${CANDIDATE}")
  fi
  ROLE="$("${DOCS_MATRIX}" build config --manifest "${DOCS_RELEASES_MANIFEST}" --profile "${PROFILE}" --base-url "${DOCS_BASE_URL}" \
    ${record_args[@]+"${record_args[@]}"} --out "${WORK_DIR}/matrix.json")" || die "The build configuration of the candidate could not be derived."
  HUGO_CONFIG="hugo.yaml,${WORK_DIR}/matrix.json"
elif [[ -n "${CANDIDATE}" ]]; then
  die "--candidate needs DOCS_RELEASES_MANIFEST: the dropdown of a candidate is rendered from the manifest."
fi

if [[ -n "${CANDIDATE}" ]]; then
  command -v jq >/dev/null 2>&1 || die "jq is required to read the candidate record (rebuild the gate image: tools/docs-build/Containerfile)."
  # DM-005: the candidate is the source tree. The build never runs on a dirty worktree or on another tree.
  [[ -z "$(git -C "${PROJECT_ROOT}" status --porcelain --untracked-files=all)" ]] \
    || die "The source worktree is not clean; a candidate is built only from its committed tree."
  want_tree="$(jq -er '.sourceTree' "${CANDIDATE}")"
  have_tree="$(git -C "${PROJECT_ROOT}" rev-parse 'HEAD^{tree}')"
  [[ "${want_tree}" == "${have_tree}" ]] \
    || die "The tree of HEAD (${have_tree}) is not the sourceTree of the candidate record (${want_tree})."
fi

if [[ -n "${DOCS_BUILD_OFFLINE:-}" ]]; then
  NPM_CI_ARGS=(--offline)
  export GOFLAGS="${GOFLAGS:+${GOFLAGS} }-mod=mod" GOPROXY=off
else
  NPM_CI_ARGS=()
fi
if [[ ! -d "${DOCS_ROOT}/node_modules/@tabler/icons/icons/outline" || ! -x "${DOCS_ROOT}/node_modules/.bin/tailwindcss" ]]; then
  npm --prefix "${DOCS_ROOT}" ci ${NPM_CI_ARGS[@]+"${NPM_CI_ARGS[@]}"}
fi

node "${PROJECT_ROOT}/scripts/generate-theme-catalog.mjs"
# The generated theme catalog is authored Hugo data: keep it next to the manifest and profile of this build.
cp -a "${DOCS_ROOT}/data/." "${DATA_DIR}/" 2>/dev/null || true
cp -- "${PROFILE}" "${DATA_DIR}/docsmatrix.json"
[[ -z "${DOCS_RELEASES_MANIFEST:-}" ]] || cp -- "${DOCS_RELEASES_MANIFEST}" "${DATA_DIR}/releases.json"

HUGO_DATADIR="${DATA_DIR}" hugo --source "${DOCS_ROOT}" --gc --minify --cleanDestinationDir \
  --baseURL "${DOCS_BASE_URL}" --config "${HUGO_CONFIG}" ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"}

if [[ -n "${DOCS_RELEASES_MANIFEST:-}" ]]; then
  # The reserved paths of the shared files are written by the deployment, never by a build.
  "${DOCS_MATRIX}" build check "${BUILD_DIR}" --manifest "${DOCS_RELEASES_MANIFEST}" --base-url "${DOCS_BASE_URL}" >/dev/null \
    || die "The Hugo output contains a path the site reserves (releases/index.html)."
  if [[ -n "${CANDIDATE}" && ( "${ROLE}" == "archive" || "${ROLE}" == "preview-root" ) ]]; then
    "${DOCS_MATRIX}" stamp write "${BUILD_DIR}" --manifest "${DOCS_RELEASES_MANIFEST}" --profile "${PROFILE}" \
      --base-url "${DOCS_BASE_URL}" --record "${CANDIDATE}" --role "${ROLE}"
  fi
fi
