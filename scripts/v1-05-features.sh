#!/usr/bin/env bash
# V1-05 aibox tool Features: generate sources, check them, run component
# tests, and publish them for acceptance tests.
#
#   scripts/v1-05-features.sh publish --registry <host>/<prefix> [--feature <id>]...
#       Publishes every aibox-owned Feature (or only the named ones) to
#       <host>/<prefix>/<catalog-id> with the tags <featureVersion>, <major>
#       and <major>.<minor>, rewriting aibox dependsOn and installsAfter
#       references to <host>/<prefix>. Upstream references are unchanged.
#       Runs from the repository root and uses the node and devcontainer
#       (pinned Dev Container CLI 0.89.0) executables found on PATH.
#   scripts/v1-05-features.sh generate
#       Regenerates devcontainer-feature.json, lib/aibox-feature.sh and
#       lib/catalog.sh for every Feature directory with an install.sh.
#   scripts/v1-05-features.sh docs
#       Regenerates the user reference docs-site/content/docs/tool-catalog.md.
#   scripts/v1-05-features.sh check [--complete]
#       Fails when generated files or the tool catalog page drift from the
#       catalog or the library.
#   scripts/v1-05-features.sh test
#       Runs the component tests in features/test.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cli_version=0.89.0

fail() {
  printf 'v1-05-features: %s\n' "$*" >&2
  exit 1
}

usage() {
  sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

command -v node >/dev/null 2>&1 || fail 'Node.js is required (node not found on PATH)'

publish() {
  local registry="" features_dir="" runtime_bin_dir="" args=()
  while (($#)); do
    case "$1" in
      --registry) (($# >= 2)) || fail '--registry needs <host>/<prefix>'; registry=$2; shift 2 ;;
      --feature) (($# >= 2)) || fail '--feature needs a catalog ID'; args+=(--feature "$2"); shift 2 ;;
      --features-dir) (($# >= 2)) || fail '--features-dir needs a directory'; features_dir=$2; shift 2 ;;
      --runtime-bin-dir) (($# >= 2)) || fail '--runtime-bin-dir needs a directory'; runtime_bin_dir=$2; shift 2 ;;
      *) fail "unknown publish argument: $1" ;;
    esac
  done
  [[ -n "$registry" ]] || fail 'publish needs --registry <host>/<prefix>'
  [[ -z "$features_dir" ]] || args+=(--features-dir "$features_dir")
  # with --features-dir the binaries are not built here: the caller names a directory that holds them (J-TW-25 (d))
  [[ -z "$runtime_bin_dir" ]] || args+=(--runtime-bin-dir "$runtime_bin_dir")

  work="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-05-publish.XXXXXX")"
  trap 'rm -rf "${work:-}"' EXIT

  command -v devcontainer >/dev/null 2>&1 \
    || fail "the Dev Container CLI $cli_version is required (devcontainer not found on PATH)"
  local cli=(devcontainer)
  local version
  version="$("${cli[@]}" --version 2>/dev/null)" || fail 'the Dev Container CLI does not run'
  [[ "$version" == "$cli_version" ]] || fail "Dev Container CLI $cli_version is required, found ${version:-nothing}"

  # workspace/runtime ships aibox-harness, audio/diagnostics ships aibox-audio and workspace/terminal
  # ships aibox, aibox-tmux, aibox-agent-signal and aibox-status, each built from this commit
  # (harness-state@v2, audio-bridge@v1, terminal-workspace@v3, workspace-theme@v1, harness-sidebar@v2, workspace-review@v2): one reproducible static binary per
  # architecture, with a SHA256SUMS file.
  local selects_binaries=1 arg
  if ((${#args[@]})); then
    selects_binaries=0
    for arg in "${args[@]}"; do
      [[ "$arg" == workspace/runtime || "$arg" == audio/diagnostics || "$arg" == workspace/terminal || "$arg" == workspace/theme || "$arg" == workspace/sidebar || "$arg" == workspace/review || "$arg" == workspace/preview ]] && selects_binaries=1
    done
  fi
  if ((selects_binaries)) && [[ -z "$features_dir" ]]; then
    command -v go >/dev/null 2>&1 || fail 'the Go toolchain is required to build workspace/runtime, audio/diagnostics, workspace/terminal, workspace/theme, workspace/sidebar, workspace/review and workspace/preview (go not found on PATH)'
    local arch binary
    mkdir -p "$work/runtime-bin"
    for arch in amd64 arm64; do
      for binary in aibox-harness aibox-audio aibox aibox-tmux aibox-agent-signal aibox-status aibox-theme aibox-sidebar aibox-review aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
        (cd "$repo_root" && CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false \
          -ldflags "-s -w -buildid=" -o "$work/runtime-bin/$binary-linux-$arch" "./cmd/$binary") \
          || fail "building $binary for linux/$arch failed"
      done
    done
    args+=(--runtime-bin-dir "$work/runtime-bin")
  fi

  local staged
  staged="$(node "$repo_root/scripts/v1-05-features.mjs" stage --registry "$registry" --out "$work/stage" "${args[@]}")" \
    || fail 'Feature sources are not ready to publish'

  local host namespace dir count=0
  while IFS=$'\t' read -r host namespace dir; do
    [[ -n "$dir" ]] || continue
    printf 'Publishing %s/%s (%s)\n' "$host" "$namespace" "$(cd "$dir" && ls | tr '\n' ' ')"
    "${cli[@]}" features publish --registry "$host" --namespace "$namespace" --log-level info "$dir" \
      || fail "publishing $host/$namespace failed"
    count=$((count + 1))
  done <<<"$staged"
  ((count > 0)) || fail 'nothing was published'
  printf 'Published aibox Features to %s\n' "$registry"
}

(($#)) || usage
command=$1
shift
case "$command" in
  publish) publish "$@" ;;
  generate|docs|check) exec node "$repo_root/scripts/v1-05-features.mjs" "$command" "$@" ;;
  test) exec node --test "$repo_root"/features/test/*.test.mjs ;;
  -h|--help|help) usage ;;
  *) fail "unknown command: $command" ;;
esac
