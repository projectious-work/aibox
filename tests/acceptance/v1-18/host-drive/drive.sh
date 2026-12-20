#!/usr/bin/env bash
# Repeatable run of the REAL journey functions of scripts/verify-v1-18-host.py (run_j18, run_j19, run_j20) against a Podman container that holds
# the Feature workspace/review installed by its own install.sh (candidate copy: pins `verified` in a throwaway directory), the release build of
# aibox-review, the pinned delta and gh-dash and the lazygit of the build image. Closes M1 of verification round 2: the verifier is exercised
# against a correct product, not against FixtureHost and STUB_REVIEW.
#
#   tests/acceptance/v1-18/host-drive/drive.sh [--keep] [J-RV-18 J-RV-19 J-RV-20 ...]
#
# Run from any checkout; needs podman, node and python3 on the host, network for the install step only (the journeys run in a container with
# no network). GO_IMAGE (default localhost/aibox-docs-build:v118) has go, git, tmux, less and /opt/lazygit/lazygit. Stand-ins, as they must be
# without a Docker host: `aibox up`, the MCP twin, the registry snapshot, the disconnect (the container has --network none), the image scan, the
# workspace start, `gh` and `devcontainer exec` (it resolves remoteEnv of the project from the environment of the client, as the real CLI does).
# If Podman refuses to run (nested in another container, no user namespaces) the script stops with exit 3: it does not look for another way.
set -Eeuo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../../.." && pwd)
keep=0; journeys=()
for a in "$@"; do case "$a" in --keep) keep=1 ;; *) journeys+=("$a") ;; esac; done
GO_IMAGE=${GO_IMAGE:-localhost/aibox-docs-build:v118}
run=v118hd$$
work=${DRIVE_WORK:-$(mktemp -d "${TMPDIR:-/tmp}/v118-host-drive.XXXXXX")}
cleanup() { [ "$keep" = 1 ] || { podman rm -f "$run-i" "$run" >/dev/null 2>&1 || true; podman rmi -f "localhost/$run:tmp" >/dev/null 2>&1 || true; rm -rf "$work"; }; }
trap cleanup EXIT
command -v podman >/dev/null || { echo "drive.sh: podman is required" >&2; exit 3; }
podman info >/dev/null 2>&1 || { echo "drive.sh: podman does not run here (refused); nothing else is tried" >&2; exit 3; }
mkdir -p "$work/rb"
arch=$(uname -m); case "$arch" in x86_64) goarch=amd64 ;; aarch64|arm64) goarch=arm64 ;; *) echo "drive.sh: unknown architecture $arch" >&2; exit 2 ;; esac

echo "== build the release binaries (both architectures)"
mounts=(-v "$repo:$repo" -v "$work:$work")
if command -v go >/dev/null; then gorun() { (cd "$repo" && "$@"); }
else gorun() { podman run --rm --network host "${mounts[@]}" -w "$repo" -e GOFLAGS=-buildvcs=false -e GOTOOLCHAIN=local "$GO_IMAGE" "$@"; }; fi
for a in arm64 amd64; do
  gorun env CGO_ENABLED=0 GOOS=linux GOARCH=$a go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$work/rb/aibox-review-linux-$a" ./cmd/aibox-review
done

echo "== candidate copy of the Features (pins set verified in a throwaway directory) and the staged Feature"
python3 - "$repo" "$work" <<'PY'
import json, shutil, sys, pathlib
repo, work = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
dst = work / "candidate-features"
shutil.copytree(repo / "features/src", dst)
f = dst / "workspace/review/pins.json"
doc = json.loads(f.read_text())
for item in doc["items"]:
    item["status"] = "verified"
f.write_text(json.dumps(doc, indent=2) + "\n")
PY
(cd "$repo" && node scripts/v1-05-features.mjs stage --registry localhost:5000/x --out "$work/st" --feature workspace/review --features-dir "$work/candidate-features" --runtime-bin-dir "$work/rb" >/dev/null)
stage=$(find "$work/st" -maxdepth 3 -type d -name review | head -1)
[ -n "$stage" ] || { echo "drive.sh: the staged Feature was not found" >&2; exit 2; }

echo "== install the Feature with its own install.sh (network on for this step only)"
podman run -d --name "$run-i" --network host --cgroups=enabled -v "$work:/vw:ro" "$GO_IMAGE" bash -c 'trap exit TERM; sleep 900 & wait' >/dev/null || { echo "drive.sh: podman refused to start a container" >&2; exit 3; }
X() { podman exec "$run-i" "$@"; }
X sh -c 'id aibox >/dev/null 2>&1 || useradd -m -u 1000 -s /bin/bash aibox'
rel=${stage#"$work"/}
X sh -c "cp -r /vw/$rel /tmp/pk && cd /tmp/pk && ./install.sh" >"$work/install.log" 2>&1 || { tail -20 "$work/install.log"; echo "drive.sh: install.sh failed" >&2; exit 1; }
X sh -c 'cp /opt/lazygit/lazygit /usr/local/bin/lazygit; printf "#!/bin/sh\necho gh version 2.83.0\n" >/usr/local/bin/gh; chmod 755 /usr/local/bin/lazygit /usr/local/bin/gh'
podman commit -q "$run-i" "localhost/$run:tmp" >/dev/null && podman rm -f "$run-i" >/dev/null
podman run -d --name "$run" --network none --cgroups=enabled -u aibox -w /home/aibox -e HOME=/home/aibox "localhost/$run:tmp" bash -c 'trap exit TERM; sleep 3000 & wait' >/dev/null
podman exec "$run" sh -c 'delta --version; /usr/local/lib/aibox/review/gh-dash --version | tail -1; lazygit --version | head -1; aibox-review --version 2>/dev/null | head -1 || true'

echo "== the journeys of scripts/verify-v1-18-host.py against the container"
cd "$repo"
RUN_CONTAINER=$run python3 "$here/drive.py" "$work" "${journeys[@]}"
