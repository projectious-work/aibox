#!/usr/bin/env bash
# V1-10 host run (journeys J-HS-10 to J-HS-17) on a disposable linux/amd64 Docker host:
#   tests/acceptance/v1-10/run-host.sh debian-13-amd64 --output ABS_DIR [verify-v1-10-host.py options]
# Called by tests/acceptance/run-orbstack-amd64.sh V1-10 inside its disposable machine.
# Needs docker, git, python3 and curl on the host; installs Go 1.27.0 (checksum from go.dev,
# verified) into a temporary directory to build the host aibox from this checkout.
# Writes ABS_DIR/host-run.json (the host-evidence schema), ABS_DIR/tool-versions.txt and
# ABS_DIR/summary.txt. The Dev Container CLI 0.89.0 and Node.js are installed by
# scripts/verify-v1-10-host.py from the vendored, checksum-verified archive and a
# checksum-verified download.
set -Eeuo pipefail
usage() { echo "usage: $0 debian-13-amd64 --output ABS_DIR [verify-v1-10-host.py options]" >&2; exit 2; }
[ $# -ge 1 ] || usage
target=$1; shift
[ "$target" = debian-13-amd64 ] || { echo "run-host.sh: V1-10 host journeys run on debian-13-amd64 only (linux/amd64 + Docker)" >&2; exit 2; }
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
work=$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-10-host-XXXXXX")
trap 'rm -rf "$work"' EXIT
tarball="go${go_version}.linux-amd64.tar.gz"
curl -fsSL --max-time 300 -o "$work/$tarball" "https://go.dev/dl/$tarball"
want=$(curl -fsSL --max-time 60 "https://go.dev/dl/?mode=json&include=all" | python3 -c '
import json,sys
v, f = sys.argv[1], "go%s.linux-amd64.tar.gz" % sys.argv[1]
for r in json.load(sys.stdin):
    if r["version"] == "go" + v:
        for x in r["files"]:
            if x["filename"] == f: print(x["sha256"])
' "$go_version")
[ -n "$want" ] || { echo "run-host.sh: no published checksum for $tarball" >&2; exit 2; }
echo "$want  $work/$tarball" | sha256sum -c --quiet - || { echo "run-host.sh: checksum mismatch for $tarball" >&2; exit 2; }
tar -C "$work" -xzf "$work/$tarball"
export PATH="$work/go/bin:$PATH" GOFLAGS=-mod=mod GOTOOLCHAIN=local GOCACHE="$work/gocache" GOPATH="$work/gopath"
(cd "$repo" && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$work/aibox" ./cmd/aibox)
mkdir -p "$output"
chmod 700 "$output"
{
  echo "go $(go version | cut -d' ' -f3) sha256 $want"
  echo "docker $(docker version --format '{{.Server.Version}}')"
  echo "git $(git --version | cut -d' ' -f3)"
  echo "python3 $(python3 --version | cut -d' ' -f2)"
  echo "aibox sha256 $(sha256sum "$work/aibox" | cut -d' ' -f1)"
  echo "commit $(git -C "$repo" rev-parse HEAD)"
} > "$output.tool-versions.tmp"
rmdir "$output"
extra=()
[ "$(id -u)" = 0 ] && extra+=(--allow-root)
status=0
python3 -I "$repo/scripts/verify-v1-10-host.py" --confirm-disposable "${extra[@]}" --aibox "$work/aibox" --output "$output" "${rest[@]}" || status=$?
if [ -d "$output" ]; then
  mv "$output.tool-versions.tmp" "$output/tool-versions.txt"
  python3 -I - "$output" "$status" <<'PY'
import json, sys, pathlib
out, status = pathlib.Path(sys.argv[1]), sys.argv[2]
d = json.loads((out / "host-run.json").read_text())
lines = [f"V1-10 host run, exit {status}"] + [f"{j['id']} {j['result']} ({sum(c['ok'] for c in j['checks'])}/{len(j['checks'])} checks)" for j in d["journeys"]]
(out / "summary.txt").write_text("\n".join(lines) + "\n")
PY
else
  rm -f "$output.tool-versions.tmp"
fi
exit "$status"
