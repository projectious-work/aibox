#!/usr/bin/env bash
# Runs the journey methods of scripts/verify-v1-12-host.py (J-TH-30, 31, 32, 35, 36) against the real product in a rootless Podman
# container (see scripts/verify-v1-12-host-rig.py). It is a host-side check, not part of verify-v1-12.sh: the gate runs in a container
# that has no nested Podman. If nested or rootless Podman is refused here, the script stops with exit 2; it tries no other engine.
#
#   scripts/verify-v1-12-host-rig.sh [--journey J-TH-31 ...] [--variant NAME | --all-variants]
#
# The binaries are built in the gate image (AIBOX_RIG_GATE_IMAGE, default localhost/aibox-docs-build:go1.27.0) with the Go caches of
# AIBOX_RIG_CACHE (default a directory next to the artifacts); the artifacts go to AIBOX_RIG_ARTIFACTS (default $TMPDIR/aibox-v1-12-rig-artifacts).
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
image=${AIBOX_RIG_GATE_IMAGE:-localhost/aibox-docs-build:go1.27.0}
art=${AIBOX_RIG_ARTIFACTS:-${TMPDIR:-/tmp}/aibox-v1-12-rig-artifacts}
cache=${AIBOX_RIG_CACHE:-$art-cache}
command -v podman >/dev/null || { echo "verify-v1-12-host-rig: podman is not available" >&2; exit 2; }
mkdir -p "$art" "$cache/go" "$cache/mod"
podman run --rm --network host -v "$repo:$repo" -v "$art:$art" -v "$cache/go:/gocache" -v "$cache/mod:/gomodcache" -w "$repo" \
  -e GOTOOLCHAIN=local -e GOFLAGS=-buildvcs=false -e GOCACHE=/gocache -e GOMODCACHE=/gomodcache -e HOME=/root \
  "$image" bash -c 'git config --global --add safe.directory "*"; exec "$@"' _ scripts/host-rig-v1-12/build-binaries.sh "$art"
exec python3 -I "$repo/scripts/verify-v1-12-host-rig.py" --artifacts "$art" "$@"
