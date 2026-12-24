#!/usr/bin/env bash
# V1-18 host run (journeys J-RV-18 to J-RV-20) on a disposable linux/amd64 Docker host:
#   tests/acceptance/v1-18/run-host.sh debian-13-amd64 --output ABS_DIR [verify-v1-18-host.py options]
# The owner runs it on a disposable host (V1-12 pattern; tests/acceptance/run-orbstack-amd64.sh may name this script for V1-18 once it lists the phase).
# Needs docker, git, python3, curl and script(1) on the host; installs Go 1.27.0 (SHA-256 pinned here,
# verified) into a temporary directory to build the host aibox from this checkout.
# Writes ABS_DIR/host-run.json (journey results and counts), ABS_DIR/J-RV-18.json to
# J-RV-20.json (the host-evidence schema of workspace-review@v3), ABS_DIR/tool-versions.txt and ABS_DIR/summary.txt.
# The Dev Container CLI 0.89.0 and Node.js are installed by scripts/verify-v1-18-host.py from the
# vendored, checksum-verified archive and a checksum-verified download.
# The run is a gate pass only when J-RV-18, J-RV-19 and J-RV-20 all ran and passed; the container is disconnected from every network before any tool
# runs, no real forge is contacted, and GH_TOKEN holds a canary that no output may contain.
set -Eeuo pipefail
usage() { echo "usage: $0 debian-13-amd64 --output ABS_DIR [verify-v1-18-host.py options]" >&2; exit 2; }
[ $# -ge 1 ] || usage
target=$1; shift
[ "$target" = debian-13-amd64 ] || { echo "run-host.sh: V1-18 host journeys run on debian-13-amd64 only (linux/amd64 + Docker)" >&2; exit 2; }
output=""
rest=()
while [ $# -gt 0 ]; do
  case "$1" in
    --output) output=${2:?--output needs a directory}; shift 2 ;;
    --output=*) output=${1#--output=}; shift ;;
    *) rest+=("$1"); shift ;;
  esac
done
case "$output" in /*) ;; *) usage ;; esac
[ ! -e "$output" ] || { echo "run-host.sh: $output exists; --output must be new" >&2; exit 2; }
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo "run-host.sh: this host is not linux/amd64" >&2; exit 2; }
for t in docker git python3 curl sha256sum script; do command -v "$t" >/dev/null || { echo "run-host.sh: $t is required" >&2; exit 2; }; done
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(CDPATH= cd -- "$suite_dir/../../.." && pwd -P)
go_version=1.27.0
work=$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-18-host-XXXXXX")
# HN-8: the Go module cache is read-only unless -modcacherw; make it writable before the removal either way
trap 'chmod -R u+w "$work" 2>/dev/null || true; rm -rf "$work"' EXIT
tarball="go${go_version}.linux-amd64.tar.gz"
# HN-6: the digest is pinned in this repository, not fetched from the origin of the tarball
go_sha256=675c26c449cbb18fc24b74650de1eabbae6e16f64326fd85a283fb3b58280685
curl -fsSL --max-time 300 -o "$work/$tarball" "https://go.dev/dl/$tarball"
echo "$go_sha256  $work/$tarball" | sha256sum -c --quiet - || { echo "run-host.sh: checksum mismatch for $tarball" >&2; exit 2; }
tar -C "$work" -xzf "$work/$tarball"
# HN-7: -mod=readonly; go.mod and go.sum are never rewritten
export PATH="$work/go/bin:$PATH" GOFLAGS="-mod=readonly -modcacherw" GOTOOLCHAIN=local GOCACHE="$work/gocache" GOPATH="$work/gopath"
(cd "$repo" && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$work/aibox" ./cmd/aibox)
mkdir -p "$output"
chmod 700 "$output"
{
  echo "go $(go version | cut -d' ' -f3) sha256 $go_sha256"
  echo "docker $(timeout 30 docker version --format '{{.Server.Version}}')"   # HN-11
  echo "git $(git --version | cut -d' ' -f3)"
  echo "python3 $(python3 --version | cut -d' ' -f2)"
  echo "aibox sha256 $(sha256sum "$work/aibox" | cut -d' ' -f1)"
  echo "commit $(git -C "$repo" rev-parse HEAD)"
} > "$output.tool-versions.tmp"
rmdir "$output"
extra=()
[ "$(id -u)" = 0 ] && extra+=(--allow-root)
# HN-9: run Python in the background and forward INT and TERM, so that its cleanup and evidence run
python3 -I "$repo/scripts/verify-v1-18-host.py" --confirm-disposable "${extra[@]}" --aibox "$work/aibox" --output "$output" "${rest[@]}" &
child=$!
trap 'kill -TERM "$child" 2>/dev/null || true' INT TERM
status=0
wait "$child" || status=$?
if [ "$status" -ge 128 ] || kill -0 "$child" 2>/dev/null; then wait "$child" 2>/dev/null || status=$?; fi
trap - INT TERM
if [ -d "$output" ]; then
  mv "$output.tool-versions.tmp" "$output/tool-versions.txt"
  # HN-10: a missing or unreadable host-run.json must not replace the verifier's exit status
  python3 -I - "$output" "$status" <<'PY' || echo "run-host.sh: no summary (host-run.json missing or unreadable)" >&2
import json, sys, pathlib
out, status = pathlib.Path(sys.argv[1]), sys.argv[2]
d = json.loads((out / "host-run.json").read_text())
lines = [f"V1-18 host run, exit {status}"] + [f"{j['id']} {j['result']} ({sum(c['ok'] for c in j['checks'])}/{len(j['checks'])} checks)" for j in d["journeys"]] + [f"missing input: {m}" for m in d.get("missingInputs", [])]
(out / "summary.txt").write_text("\n".join(lines) + "\n")
PY
else
  rm -f "$output.tool-versions.tmp"
fi
exit "$status"
