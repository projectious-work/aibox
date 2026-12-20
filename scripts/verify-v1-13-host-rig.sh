#!/usr/bin/env bash
# Runs the journey methods of scripts/verify-v1-13-host.py (J-PV-30 and J-PV-38) against the real product in rootless Podman containers
# (see scripts/verify-v1-13-host-rig.py). A host-side check, not part of verify-v1-13.sh: the gate runs in a container without nested Podman.
# If Podman is refused here the script stops with exit 2; it tries no other engine.
#
#   scripts/verify-v1-13-host-rig.sh [--journey J-PV-30 ...] [--variant NAME | --all-variants]
#
# The binaries are built in the gate image (AIBOX_RIG_GATE_IMAGE, default localhost/aibox-docs-build:v113) with the Go caches of
# AIBOX_RIG_CACHE; the artifacts go to AIBOX_RIG_ARTIFACTS (default $TMPDIR/aibox-v1-13-rig-artifacts).
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
image=${AIBOX_RIG_GATE_IMAGE:-localhost/aibox-docs-build:v113}
art=${AIBOX_RIG_ARTIFACTS:-${TMPDIR:-/tmp}/aibox-v1-13-rig-artifacts}
cache=${AIBOX_RIG_CACHE:-$art-cache}
command -v podman >/dev/null || { echo "verify-v1-13-host-rig: podman is not available" >&2; exit 2; }
mkdir -p "$art" "$cache/go" "$cache/mod"
podman run --rm --network host --pid=host --cgroups=enabled -v "$repo:$repo" -v "$art:$art" -v "$cache/go:/gocache" -v "$cache/mod:/gomodcache" -w "$repo" \
  -e GOTOOLCHAIN=local -e GOFLAGS=-buildvcs=false -e GOCACHE=/gocache -e GOMODCACHE=/gomodcache -e HOME=/root \
  "$image" bash -c 'git config --global --add safe.directory "*"; exec "$@"' _ scripts/host-rig-v1-13/build-binaries.sh "$art"
exec python3 -I "$repo/scripts/verify-v1-13-host-rig.py" --artifacts "$art" "$@"
