#!/usr/bin/env bash
# The digests of workspace/preview (PV-007, J-PV-02): hashes the four executables per architecture, builds the sidecar image twice with
# SOURCE_DATE_EPOCH=0, pushes it to a throwaway docker-registry on loopback and reads the digest back, then writes
#   OUT/digests.json, OUT/image-1.digest and OUT/pins.filled.json (a copy of pins.json filled with them; the tree is not touched).
# Run by scripts/verify-v1-13.sh, and by hand in the gate image to refresh pins.json:
#   scripts/preview-digests.sh BINDIR OUT   (BINDIR holds <name>-linux-<amd64|arm64> of the four executables)
#   cp OUT/pins.filled.json features/src/workspace/preview/pins.json
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
bin_dir=$(realpath "${1:?usage: preview-digests.sh BINDIR OUT}")
evidence_dir=$(realpath -m "${2:?usage: preview-digests.sh BINDIR OUT}")
mkdir -p "$evidence_dir"
python3 - "$bin_dir" <<'PY' > "$evidence_dir/digests.json"
import hashlib, json, pathlib, sys
d = pathlib.Path(sys.argv[1])
names = ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server")
print(json.dumps({"built": {n: {a: hashlib.sha256((d / f"{n}-linux-{a}").read_bytes()).hexdigest() for a in ("amd64", "arm64")} for n in names}}))
PY
image_containerfile=features/src/workspace/preview/share/image/Containerfile
for run in 1 2; do
  SOURCE_DATE_EPOCH=0 python3 scripts/preview-image.py build --containerfile "$image_containerfile" --bin-dir "$bin_dir" \
    --out "$evidence_dir/image-$run" > "$evidence_dir/image-$run.digest"
done
cmp "$evidence_dir/image-1.digest" "$evidence_dir/image-2.digest"
diff -r "$evidence_dir/image-1" "$evidence_dir/image-2"
registry_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-13-registry.XXXXXX")"
registry_port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
cat > "$registry_dir/config.yml" <<REGISTRY
version: 0.1
log: {level: error}
storage: {filesystem: {rootdirectory: $registry_dir/data}, delete: {enabled: false}}
http: {addr: "127.0.0.1:$registry_port"}
REGISTRY
docker-registry serve "$registry_dir/config.yml" > "$evidence_dir/registry.log" 2>&1 &
registry_pid=$!
trap 'kill "$registry_pid" 2>/dev/null || true; rm -rf "$registry_dir"' EXIT
for _ in $(seq 1 50); do python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$registry_port/v2/')" 2>/dev/null && break; sleep 0.2; done
pushed_digest="$(python3 scripts/preview-image.py push --layout "$evidence_dir/image-1" --registry "127.0.0.1:$registry_port" --repo aibox-preview)"
test "$pushed_digest" = "$(cat "$evidence_dir/image-1.digest")"
kill "$registry_pid"; wait "$registry_pid" 2>/dev/null || true; trap - EXIT; rm -rf "$registry_dir"
python3 - "$evidence_dir/digests.json" "${pushed_digest#sha256:}" <<'PY'
import json, sys
path, sidecar = sys.argv[1:]
doc = json.load(open(path))
doc["sidecar"] = sidecar
json.dump(doc, open(path, "w"), indent=1)
PY
python3 scripts/preview-pins.py --digests "$evidence_dir/digests.json" --out "$evidence_dir/pins.filled.json"
