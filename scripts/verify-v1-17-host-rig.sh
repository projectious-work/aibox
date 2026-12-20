#!/usr/bin/env bash
# Runs the journey functions of scripts/verify-v1-17-host.py (J-SB-18, J-SB-20) against the real release binaries in rootless Podman
# containers (see scripts/verify-v1-17-host-rig.py). A host-side check, not part of verify-v1-17.sh: the gate runs in a container that has
# no nested Podman. If Podman is refused the script stops with exit 2 and tries no other engine.
#
#   scripts/verify-v1-17-host-rig.sh [--journey J-SB-18 ...] [--variant NAME | --all-variants]
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
image=${AIBOX_RIG_GATE_IMAGE:-localhost/aibox-docs-build:v112}
art=${AIBOX_RIG_ARTIFACTS:-${TMPDIR:-/tmp}/aibox-v1-17-rig-artifacts}
cache=${AIBOX_RIG_CACHE:-$art-cache}
command -v podman >/dev/null || { echo "verify-v1-17-host-rig: podman is not available" >&2; exit 2; }
mkdir -p "$art" "$cache/go" "$cache/mod"
podman run --rm --network host -v "$repo:$repo" -v "$art:$art" -v "$cache/go:/gocache" -v "$cache/mod:/gomodcache" -w "$repo" \
  -e GOTOOLCHAIN=local -e GOFLAGS=-buildvcs=false -e GOCACHE=/gocache -e GOMODCACHE=/gomodcache -e HOME=/root \
  "$image" bash -c 'git config --global --add safe.directory "*"; exec "$@"' _ scripts/host-rig-v1-17/build-binaries.sh "$art"
exec python3 -I "$repo/scripts/verify-v1-17-host-rig.py" --artifacts "$art" --image "$image" "$@"
