#!/usr/bin/env bash
# One V1-08 host run on a disposable debian-13-amd64 machine with Docker:
#   tests/acceptance/v1-08/run-host.sh debian-13-amd64 [--output ABS_DIR] [harness options]
# (run-orbstack-amd64.sh V1-08 calls it with --output.)
# Verifies the host, installs the pinned tools of host-tools.lock into the output directory after a
# SHA-256 check (Node, Docker Compose; the Dev Container CLI is the vendored, checksum-verified
# archive of tools/vendor), writes tool-versions.txt, then runs
# scripts/verify-v1-08-host.py --confirm-disposable. A human authorizes the machine by starting this
# script through the orchestrator; the script never confirms for itself, so --confirm-disposable must
# be passed in the harness options.
set -Eeuo pipefail
usage() { echo "usage: $0 debian-13-amd64 [--output ABS_DIR] [--aibox PATH] [harness options]" >&2; exit 2; }
[ $# -ge 1 ] || usage
target=$1; shift
[ "$target" = debian-13-amd64 ] || usage
suite=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(CDPATH= cd -- "$suite/../../.." && pwd -P)
output=""
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --output) output=${2:?--output needs a path}; shift 2 ;;
    --output=*) output=${1#--output=}; shift ;;
    *) args+=("$1"); shift ;;
  esac
done
[ -n "$output" ] || output="${HOME:?}/aibox-v1-08-evidence/$target-$(date -u +%Y%m%dT%H%M%SZ)"
case "$output" in /*) ;; *) echo "--output must be absolute" >&2; exit 2 ;; esac
[ "$(id -u)" != 0 ] || { echo "refusing to run as root" >&2; exit 2; }
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo "not linux/amd64" >&2; exit 2; }
command -v docker >/dev/null || { echo "docker is not installed" >&2; exit 2; }
mkdir -p "$output/tools"
tools="$output/tools"

fetch_pinned() {  # name -> path of the verified download
  local name=$1 line version url sha file
  line=$(grep -E "^$name " "$suite/host-tools.lock") || { echo "host-tools.lock has no $name" >&2; exit 2; }
  read -r _ version url sha <<<"$line"
  [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || { echo "host-tools.lock: $name $version is not pinned (sha256 missing); pin it first" >&2; exit 2; }
  file="$tools/$name-$version.download"
  timeout 600 curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --output "$file" "$url"
  [ "$(sha256sum "$file" | cut -d' ' -f1)" = "$sha" ] || { echo "$name $version: checksum mismatch" >&2; rm -f "$file"; exit 2; }
  printf '%s\n' "$file"
}

if ! command -v node >/dev/null; then
  f=$(fetch_pinned node)
  mkdir -p "$tools/node" && tar -xJf "$f" -C "$tools/node" --strip-components=1
  export PATH="$tools/node/bin:$PATH"
fi
if ! docker compose version >/dev/null 2>&1 && ! command -v docker-compose >/dev/null; then
  f=$(fetch_pinned docker-compose)
  install -m 0755 "$f" "$tools/docker-compose"
  export PATH="$tools:$PATH"
fi

# the vendored Dev Container CLI, verified against the pinned archive digest
pin=49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b
tgz="$repo/tools/vendor/devcontainer-cli-0.89.0.tgz"
[ "$(sha256sum "$tgz" | cut -d' ' -f1)" = "$pin" ] || { echo "vendored Dev Container CLI digest differs from the pin" >&2; exit 2; }
mkdir -p "$tools/devcontainer" && tar -xzf "$tgz" -C "$tools/devcontainer"
cli="$tools/devcontainer/package/devcontainer.js"
launcher="$tools/devcontainer-cli"
printf '#!/bin/sh\nexec node %s "$@"\n' "$cli" > "$launcher"; chmod 0755 "$launcher"

{
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "uname: $(uname -srm)"
  echo "docker: $(timeout 30 docker --version)"
  echo "docker server: $(timeout 30 docker version --format '{{.Server.Version}}' 2>&1)"
  echo "compose: $( (timeout 30 docker compose version || timeout 30 docker-compose version) 2>&1 | head -1)"
  echo "buildx: $(timeout 30 docker buildx version 2>&1 | head -1)"
  echo "node: $(timeout 30 node --version)"
  echo "devcontainer: $(timeout 60 "$launcher" --version 2>&1)"
  echo "devcontainer archive sha256: $pin"
  echo "python: $(python3 --version)"
  echo "git commit: $(git -C "$repo" rev-parse HEAD)"
} > "$output/tool-versions.txt"

exec python3 -I "$repo/scripts/verify-v1-08-host.py" --devcontainer "$launcher" --evidence "$output" --work-dir "${TMPDIR:-/tmp}" "${args[@]}"
