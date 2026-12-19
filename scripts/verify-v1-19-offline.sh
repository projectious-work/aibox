#!/usr/bin/env bash
# Run the whole V1-19 gate with no network: the acceptance journeys J-DM-10 to J-DM-13 need that (R-1 of
# tests/acceptance/v1-19/READINGS.md). Run it on a host with podman, from a clean worktree of the candidate.
#   CACHE_DIR=DIR scripts/verify-v1-19-offline.sh
# GATE_COMMAND replaces the command run in the gate (default scripts/verify-v1-19.sh), for example to run only the journeys.
# CACHE_DIR holds hugo/, npm/, go/ and uv/, filled once with network by tools/docs-build/prime.sh in the gate image.
set -euo pipefail
repo_root="$(git rev-parse --show-toplevel)"
cache="${CACHE_DIR:?CACHE_DIR must name the primed cache directory (hugo, npm, go)}"
image="${GATE_IMAGE:-localhost/aibox-docs-build:go1.27.0}"
digest="sha256:$(podman image inspect "$image" --format "{{.Id}}" | sed "s/^sha256://")"
evidence="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-19-offline-run.XXXXXX")"
chmod 1777 "$evidence"
# Prefer podman's own --network none. Where the host sandbox refuses it (crun cannot write ping_group_range), run on the host
# network but inside a new network namespace (unshare -rn): the process then has no interface but lo, and /sys/class/net is
# covered by a tmpfs that shows only lo, because the journeys read it to detect the gate (R-1).
common=(--rm -v "$repo_root:$repo_root" -v /workspace/.git:/workspace/.git -w "$repo_root"
  -v "$cache/hugo:/cache/hugo" -v "$cache/npm:/cache/npm" -v "$cache/go:/cache/go" -v "$cache/uv:/cache/uv" -v "$evidence:/tmp"
  -e HOME=/root -e PYTHONDONTWRITEBYTECODE=1 -e GOTOOLCHAIN=local -e GOFLAGS=-buildvcs=false
  -e DOCS_BUILD_OFFLINE=1 -e HUGO_CACHEDIR=/cache/hugo -e npm_config_cache=/cache/npm -e NPM_CONFIG_CACHE=/cache/npm -e GOMODCACHE=/cache/go -e UV_CACHE_DIR=/cache/uv -e UV_OFFLINE=1
  -e "AIBOX_GATE_IMAGE_DIGEST=$digest")
inner="git config --global --add safe.directory '*' && ${GATE_COMMAND:-scripts/verify-v1-19.sh}"
# loopback starts down in a new namespace; the tests that serve on 127.0.0.1 need it up.
lo_up="python3 -c \"import fcntl,socket,struct; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); fcntl.ioctl(s,0x8914,struct.pack('16sH14s',b'lo',0x1|0x40|0x8,b''))\""
if podman run --rm --network none "$image" true >/dev/null 2>&1; then
  exec podman run "${common[@]}" --network none "$image" bash -c "$inner"
fi
exec podman run "${common[@]}" --network host "$image" \
  unshare -rnm bash -c "mount -t tmpfs tmpfs /sys/class/net && mkdir /sys/class/net/lo && $lo_up && $inner"
