#!/usr/bin/env bash
# V1-15 host run (journeys J-PK-06 and J-PK-07) on a disposable linux/amd64 Docker host:
#   tests/acceptance/v1-15/run-host.sh debian-13-amd64 --output ABS_DIR [verify-v1-15-host.py options]
# Called by tests/acceptance/run-orbstack-amd64.sh V1-15 inside its disposable machine.
# Needs docker, git, python3 and curl on the host; installs Go 1.27.0 (SHA-256 pinned here,
# verified) into a temporary directory to build the host aibox from this checkout.
# Writes ABS_DIR/host-run.json (the host-evidence schema), ABS_DIR/tool-versions.txt and
# ABS_DIR/summary.txt. The Dev Container CLI 0.89.0 and Node.js are installed by
# scripts/verify-v1-15-host.py from the vendored, checksum-verified archive and a
# checksum-verified download.
set -Eeuo pipefail
usage() { echo "usage: $0 debian-13-amd64 --output ABS_DIR [verify-v1-15-host.py options]" >&2; exit 2; }
[ $# -ge 1 ] || usage
target=$1; shift
[ "$target" = debian-13-amd64 ] || { echo "run-host.sh: V1-15 host journeys run on debian-13-amd64 only (linux/amd64 + Docker)" >&2; exit 2; }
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
for t in docker git python3 curl sha256sum; do command -v "$t" >/dev/null || { echo "run-host.sh: $t is required" >&2; exit 2; }; done
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(CDPATH= cd -- "$suite_dir/../../.." && pwd -P)
go_version=1.27.0
work=$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-15-host-XXXXXX")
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
# the verifier proves itself against a fake engine first (no Docker is touched): a defect stops the run here, not hours later
python3 -I "$repo/scripts/verify-v1-15-host.py" --selftest --selftest-case clean >/dev/null || { echo "run-host.sh: the selftest of scripts/verify-v1-15-host.py failed; nothing was started" >&2; exit 2; }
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
python3 -I "$repo/scripts/verify-v1-15-host.py" --confirm-disposable "${extra[@]}" --aibox "$work/aibox" --output "$output" "${rest[@]}" &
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
lines = [f"V1-15 host run, exit {status}"] + [f"{j['id']} {'pass' if j['passed'] else 'fail'} ({sum(c['passed'] for c in j['checks'])}/{len(j['checks'])} checks)" for j in d["journeys"]]
(out / "summary.txt").write_text("\n".join(lines) + "\n")
PY
else
  rm -f "$output.tool-versions.tmp"
fi
exit "$status"
