#!/usr/bin/env bash
# One V1-09 host run on a disposable debian-13-amd64 machine with Docker:
#   tests/acceptance/v1-09/run-host.sh debian-13-amd64 [--output ABS_DIR] [--aibox ABS_PATH] --confirm-disposable [harness options]
# Pinned tools: tests/acceptance/v1-08/host-tools.lock (reused, not copied: one pin list for both phases).
# J-OI-32 and J-OI-33 need a human at the terminal (stdin must be a terminal): run it from an interactive shell.
#
# What it does, in order:
#   1. verifies the host (Linux x86_64, not root, docker answers);
#   2. installs the pinned tools of host-tools.lock into <output>/tools after a SHA-256 check, always, and never
#      uses a Node or Compose of the host: Node, Docker Compose, and the vendored, checksum-verified Dev Container
#      CLI archive of tools/vendor;
#   3. builds the linux/amd64 aibox of this checkout with the pinned Go (H-B2), unless --aibox names a binary
#      (which must then be an ELF x86-64 executable); its SHA-256 is the one the evidence records;
#   4. writes the Dev Container CLI launcher with an ABSOLUTE Node path (H-B1): aibox gives its children only
#      PATH=<runtime dir>:/usr/local/bin:/usr/bin:/bin (LC-018), so a launcher that runs a bare node command would not find it (LC-012);
#   5. writes tool-versions.txt and runs scripts/verify-v1-09-host.py.
# A human authorizes the machine by starting this script through the orchestrator; the script never confirms
# for itself, so --confirm-disposable must be passed in the harness options.
set -Eeuo pipefail
usage() { echo "usage: $0 debian-13-amd64 [--output ABS_DIR] [--aibox ABS_PATH] --confirm-disposable [harness options]" >&2; exit 2; }
[ $# -ge 1 ] || usage
target=$1; shift
[ "$target" = debian-13-amd64 ] || usage
suite=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(CDPATH= cd -- "$suite/../../.." && pwd -P)
output=""
aibox_arg=""
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --output) output=${2:?--output needs a path}; shift 2 ;;
    --output=*) output=${1#--output=}; shift ;;
    --aibox) aibox_arg=${2:?--aibox needs a path}; shift 2 ;;
    --aibox=*) aibox_arg=${1#--aibox=}; shift ;;
    *) args+=("$1"); shift ;;
  esac
done
[ -n "$output" ] || output="${HOME:?}/aibox-v1-09-evidence/$target-$(date -u +%Y%m%dT%H%M%SZ)"
case "$output" in /*) ;; *) echo "--output must be absolute" >&2; exit 2 ;; esac
[ "$(id -u)" != 0 ] || { echo "refusing to run as root" >&2; exit 2; }
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo "not linux/amd64" >&2; exit 2; }
for t in docker git python3 curl sha256sum tar xz; do command -v "$t" >/dev/null || { echo "$t is required" >&2; exit 2; }; done
mkdir -p "$output/tools"
tools="$output/tools"

lock_field() {  # name field(1=version 2=url 3=sha256) -> value from host-tools.lock
  local line
  line=$(grep -E "^$1 " "$suite/../v1-08/host-tools.lock") || { echo "host-tools.lock has no $1" >&2; exit 2; }
  read -r _ v u s <<<"$line"
  case $2 in 1) printf '%s\n' "$v" ;; 2) printf '%s\n' "$u" ;; 3) printf '%s\n' "$s" ;; esac
}

fetch_pinned() {  # name -> path of the verified download
  local name=$1 version url sha file
  version=$(lock_field "$name" 1); url=$(lock_field "$name" 2); sha=$(lock_field "$name" 3)
  [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || { echo "host-tools.lock: $name $version is not pinned (sha256 missing); pin it first" >&2; exit 2; }
  file="$tools/$name-$version.download"
  timeout 600 curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --output "$file" "$url"
  [ "$(sha256sum "$file" | cut -d' ' -f1)" = "$sha" ] || { echo "$name $version: checksum mismatch" >&2; rm -f "$file"; exit 2; }
  printf '%s\n' "$file"
}

# Node: always the pinned one, in an own directory; the host's node (any version) is never used
node_version=$(lock_field node 1)
f=$(fetch_pinned node)
mkdir -p "$tools/node" && tar -xJf "$f" -C "$tools/node" --strip-components=1
node="$tools/node/bin/node"
[ "$("$node" --version)" = "v$node_version" ] || { echo "the unpacked Node is not v$node_version" >&2; exit 2; }

# Docker Compose: always the pinned standalone binary (policy executables.compose; also installed by the harness as
# the CLI plugin of the run's fresh HOME, so that `docker compose version --short` does not find a system one)
compose_version=$(lock_field docker-compose 1)
f=$(fetch_pinned docker-compose)
install -m 0755 "$f" "$tools/docker-compose"
compose="$tools/docker-compose"
cv=$("$compose" version --short); cv=${cv#v}
[ "$cv" = "$compose_version" ] || { echo "the Compose binary is $cv, not $compose_version" >&2; exit 2; }

# Docker buildx: the pinned plugin, as in V1-08 (Compose 5 builds through buildx; the distribution's 0.13.1 predates it).
# The harness installs it as a CLI plugin of the run's own HOME; no system file changes.
buildx_version=$(lock_field docker-buildx 1)
f=$(fetch_pinned docker-buildx)
install -m 0755 "$f" "$tools/docker-buildx"
buildx="$tools/docker-buildx"
bv=$("$buildx" version | awk '{print $2}'); bv=${bv#v}
[ "$bv" = "$buildx_version" ] || { echo "the buildx binary is $bv, not $buildx_version" >&2; exit 2; }

# the vendored Dev Container CLI, verified against the pinned archive digest
pin=49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b
tgz="$repo/tools/vendor/devcontainer-cli-0.89.0.tgz"
[ "$(sha256sum "$tgz" | cut -d' ' -f1)" = "$pin" ] || { echo "vendored Dev Container CLI digest differs from the pin" >&2; exit 2; }
mkdir -p "$tools/devcontainer" && tar -xzf "$tgz" -C "$tools/devcontainer"
cli="$tools/devcontainer/package/devcontainer.js"
launcher="$tools/devcontainer-cli"
# H-B1: an absolute Node path; no PATH lookup (aibox's child PATH has no node)
printf '#!/bin/sh\nexec "%s" "%s" "$@"\n' "$node" "$cli" > "$launcher"; chmod 0755 "$launcher"
env -i PATH="/usr/local/bin:/usr/bin:/bin" HOME=/nonexistent LANG=C.UTF-8 "$launcher" --version | grep -qx 0.89.0 \
  || { echo "the launcher does not answer 0.89.0 on an environment without node on its PATH" >&2; exit 2; }

# H-B2: the linux/amd64 aibox
build_tmp=""
trap '[ -n "$build_tmp" ] && { chmod -R u+w "$build_tmp" 2>/dev/null || true; rm -rf "$build_tmp"; }' EXIT
if [ -n "$aibox_arg" ]; then
  case "$aibox_arg" in /*) ;; *) echo "--aibox must be absolute" >&2; exit 2 ;; esac
  [ -x "$aibox_arg" ] || { echo "--aibox $aibox_arg is not an executable" >&2; exit 2; }
  cp -- "$aibox_arg" "$tools/aibox"
else
  go_version=1.27.0
  go_sha256=675c26c449cbb18fc24b74650de1eabbae6e16f64326fd85a283fb3b58280685   # from the publisher's list, go.dev/dl, same pin as V1-10
  build_tmp=$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-09-build-XXXXXX")
  tarball="go${go_version}.linux-amd64.tar.gz"
  curl -fsSL --max-time 300 -o "$build_tmp/$tarball" "https://go.dev/dl/$tarball"
  echo "$go_sha256  $build_tmp/$tarball" | sha256sum -c --quiet - || { echo "checksum mismatch for $tarball" >&2; exit 2; }
  tar -C "$build_tmp" -xzf "$build_tmp/$tarball"
  (cd "$repo" && PATH="$build_tmp/go/bin:$PATH" GOFLAGS="-mod=readonly -modcacherw" GOTOOLCHAIN=local GOCACHE="$build_tmp/gocache" GOPATH="$build_tmp/gopath" \
     CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$tools/aibox" ./cmd/aibox)
fi
chmod 0755 "$tools/aibox"
[ "$(head -c 4 "$tools/aibox" | od -An -c | tr -d ' ')" = '177ELF' ] || { echo "$tools/aibox is not an ELF executable" >&2; exit 2; }
[ "$(od -An -tx1 -j18 -N2 "$tools/aibox" | tr -d ' ')" = 3e00 ] || { echo "$tools/aibox is not an x86-64 binary" >&2; exit 2; }

{
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "uname: $(uname -srm)"
  echo "docker: $(timeout 30 docker --version)"
  echo "docker server: $(timeout 30 docker version --format '{{.Server.Version}}' 2>&1)"
  echo "compose (pinned, $compose_version): $cv"
  echo "buildx (pinned, $buildx_version): $bv"
  echo "buildx (system, not used by the run): $(timeout 30 docker buildx version 2>&1 | head -1)"
  echo "node (pinned): $("$node" --version)"
  echo "devcontainer: $(timeout 60 "$launcher" --version 2>&1)"
  echo "devcontainer archive sha256: $pin"
  [ -z "${go_version:-}" ] || echo "go: $go_version sha256 $go_sha256"
  echo "aibox sha256: $(sha256sum "$tools/aibox" | cut -d' ' -f1)"
  echo "aibox build flags: -trimpath -buildvcs=false -ldflags '-s -w -buildid=' CGO_ENABLED=0 (not the gate's flags: this digest is comparable to no gate digest)"
  echo "python: $(python3 --version)"
  echo "git commit: $(git -C "$repo" rev-parse HEAD)"
} > "$output/tool-versions.txt"

extra=()
[ "$(id -u)" = 0 ] && extra+=(--allow-root)
# run Python in the background and forward INT and TERM, so that its cleanup and evidence run
python3 -I "$repo/scripts/verify-v1-09-host.py" --devcontainer "$launcher" --aibox "$tools/aibox" --compose "$compose" --buildx "$buildx" \
  --cli-archive "$tgz" --evidence "$output" --work-dir "${TMPDIR:-/tmp}" "${extra[@]}" "${args[@]}" <&0 &   # <&0: a background job would otherwise get /dev/null, and J-OI-32/33 need the terminal
child=$!
trap 'kill -TERM "$child" 2>/dev/null || true' INT TERM
status=0
wait "$child" || status=$?
if [ "$status" -ge 128 ] || kill -0 "$child" 2>/dev/null; then wait "$child" 2>/dev/null || status=$?; fi
trap - INT TERM
exit "$status"
