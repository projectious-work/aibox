#!/usr/bin/env bash
# Verify V1-13's offline gate (workspace-preview@v1): the frozen contract is unchanged, Go format/vet/tests (also -race
# and the pvtest seam tests), the dependency families of the four executables (no network package in aibox-preview,
# aibox-tex and aibox-copy), the reproducible static builds for amd64 and arm64, no test seam in the shipped
# executables, the specification and fixture checks, the Feature workspace/preview (static checks, component tests with a
# TEST pins file, the staged package and its SHA256SUMS), the roadmap demo (aibox refresh on examples/preview outside a
# container), the documentation and the v1 Hugo build, then the V1-12 gate (which chains V1-10, V1-06 and V1-07).
# It runs in localhost/aibox-docs-build:go1.27.0 (with vim and lua5.4, feature.gateImage) as the gate user.
#
# The pins file (PV-007): the gate builds the four executables twice and the sidecar image twice (SOURCE_DATE_EPOCH=0),
# pushes the image to a throwaway registry on loopback, and requires the committed pins.json to hold exactly those digests,
# all items verified except preview-sidecar-image-release. Nothing is published to a real registry.
# The V1-13 acceptance suite (tests/acceptance/v1-13) runs when it exists; the host journeys J-PV-30 to J-PV-38 run
# separately on a disposable host.
set -euo pipefail

acceptance_summary=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --acceptance-summary)
      [[ -n "${2:-}" ]] || { printf 'usage: --acceptance-summary <summary.json>\n' >&2; exit 2; }
      acceptance_summary="$(realpath "$2")"
      shift 2
      ;;
    --require-verified-pins) shift ;;  # kept for old callers: the pins check is always strict now
    *) printf 'usage: %s [--acceptance-summary <summary.json>]\n' "$0" >&2; exit 2 ;;
  esac
done

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-13 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-13-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# The frozen contract is unchanged: its checksum list and its freeze tag.
(cd spec/workspace-preview/v1 && sha256sum --quiet -c FREEZE.sha256)
if [[ -n "$(git diff --name-only spec/workspace-preview/v1 HEAD -- spec/workspace-preview/v1)" ]]; then
  printf 'spec/workspace-preview/v1 differs from its tag.\n' >&2
  exit 1
fi
contract_commit="$(git rev-parse "spec/workspace-preview/v1^{commit}")"

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go test ./...
go test -race ./...
go test -tags pvtest ./internal/preview/... ./internal/tex/... ./internal/pdfserver/... ./internal/previewcopy/... ./cmd/aibox-preview/... ./cmd/aibox-copy/...
go mod verify

# PV-009: no network package in aibox-preview, aibox-tex and aibox-copy; no runtime, container or MCP code in any of the four.
for helper in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
  go list -deps "./cmd/$helper" > "$evidence_dir/$helper-deps.txt"
  if grep -E 'modelcontextprotocol|internal/mcpserver|internal/lifecycle|docker|podman|containerd' "$evidence_dir/$helper-deps.txt"; then
    printf '%s depends on a forbidden package family.\n' "$helper" >&2
    exit 1
  fi
done
for helper in aibox-preview aibox-tex aibox-copy; do
  if grep -E '^(net|net/.*|crypto/tls|crypto/x509)$' "$evidence_dir/$helper-deps.txt"; then
    printf '%s depends on a network package.\n' "$helper" >&2
    exit 1
  fi
done

# aibox-pdf-server only accepts connections: no HTTP library, no TLS.
if grep -E '^(net/http|crypto/tls|crypto/x509)$' "$evidence_dir/aibox-pdf-server-deps.txt"; then
  printf 'aibox-pdf-server depends on an HTTP or TLS package.\n' >&2
  exit 1
fi

# The Feature binaries: the build command of feature.build.aibox, twice per architecture and executable.
for arch in amd64 arm64; do
  for name in aibox aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
    for run in 1 2; do
      CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" \
        -o "$evidence_dir/$name-linux-$arch.$run" "./cmd/$name"
    done
    cmp "$evidence_dir/$name-linux-$arch.1" "$evidence_dir/$name-linux-$arch.2"
    mv "$evidence_dir/$name-linux-$arch.1" "$evidence_dir/$name-linux-$arch"
    rm -f "${evidence_dir:?}/${name:?}-linux-${arch:?}.2"
  done
done
native_arch="$(go env GOARCH)"
for name in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
  case "$("$evidence_dir/$name-linux-$native_arch" --version)" in
    *1.0.0*) ;;
    *) printf '%s --version does not print the feature version 1.0.0.\n' "$name" >&2; exit 1 ;;
  esac
  # The shipped executables hold no test seam: the seams are behind the build tag pvtest.
  if grep -a -q -e 'PV_TEST_' "$evidence_dir/$name-linux-$native_arch"; then
    printf 'The shipped %s holds a test seam.\n' "$name" >&2
    exit 1
  fi
done

# Contracts, schemas and fixtures.
node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
uv run --script scripts/spec/validate-contracts.py
uv run --script scripts/spec/check-preview-fixtures.py
python3 scripts/gen-preview-data.py check
python3 scripts/gen-preview-assets.py check
python3 scripts/gen-preview-docs.py check
python3 scripts/preview-pins.py check
node scripts/spec/render-devcontainer-examples.mjs --check

# Features: sources match the catalog, the component tests (the publish test builds the binaries), the staged package
# with the digests of the reproducible build.
node scripts/v1-05-features.mjs check
node --test features/test/*.test.mjs > "$evidence_dir/feature-tests.txt"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage" \
  --feature workspace/preview --runtime-bin-dir "$evidence_dir" > /dev/null
preview_package="$evidence_dir/stage/namespace-1/preview"
for name in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
  for arch in amd64 arm64; do
    grep -q "^$(sha256sum "$evidence_dir/$name-linux-$arch" | cut -d ' ' -f 1)  bin/$name-linux-$arch\$" "$preview_package/SHA256SUMS"
  done
done
(cd "$preview_package" && sha256sum --quiet -c SHA256SUMS)
# PV-007, J-PV-02: the pins file. Nothing in the committed pins.json may claim `verified` unless this run has checked it:
#  - the four executables: the SHA-256 of the two builds above, both architectures;
#  - preview-sidecar-image: the image index is built twice with SOURCE_DATE_EPOCH=0 (scripts/preview-image.py: the gate
#    image holds no container engine, so it builds from the Containerfile itself), pushed to a throwaway registry on
#    loopback, and the digest that the registry reports is the one that is compared;
#  - yazi-assets and vim: scripts/preview-pins.py check (digest of the shipped files) and the vim package of the gate image.
# The digests are written into a copy of pins.json (never into the tree); the committed file must equal that copy, and the
# acceptance suite checks J-PV-02 against the copy.
python3 - "$evidence_dir" <<'PY' > "$evidence_dir/digests.json"
import hashlib, json, pathlib, sys
d = pathlib.Path(sys.argv[1])
names = ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server")
print(json.dumps({"built": {n: {a: hashlib.sha256((d / f"{n}-linux-{a}").read_bytes()).hexdigest() for a in ("amd64", "arm64")} for n in names}}))
PY
image_containerfile=features/src/workspace/preview/share/image/Containerfile
for run in 1 2; do
  SOURCE_DATE_EPOCH=0 python3 scripts/preview-image.py build --containerfile "$image_containerfile" --bin-dir "$evidence_dir" \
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
python3 scripts/preview-pins.py check
test "$(dpkg-query -W -f='${Version}' vim)" = "$(python3 -c "import json; print(next(i['version'] for i in json.load(open('features/src/workspace/preview/pins.json'))['items'] if i['name'] == 'vim'))")"
if ! cmp -s "$evidence_dir/pins.filled.json" features/src/workspace/preview/pins.json; then
  diff -u features/src/workspace/preview/pins.json "$evidence_dir/pins.filled.json" >&2 || true
  printf 'The committed pins.json differs from the digests that this run built and pushed (above). Refresh it with scripts/preview-pins.py --digests <digests.json> and commit it.\n' >&2
  exit 1
fi
export AIBOX_V113_PINS_FILE="$evidence_dir/pins.filled.json"
python3 - features/src/workspace/preview/pins.json <<'PY' | tee "$evidence_dir/preview-pins.txt"
import json, sys
pins = json.load(open(sys.argv[1]))
open_items = [i["name"] for i in pins["items"] if i["status"] != "verified"]
print("preview pins: %d item(s), unverified: %s" % (len(pins["items"]), ", ".join(open_items) or "none"))
blocking = [n for n in open_items if n != "preview-sidecar-image-release"]
if blocking:
    sys.exit("the preview pins are not verified: " + ", ".join(blocking))
PY

# Roadmap demo (V1-13): aibox refresh on examples/preview. Outside a container the marker of the Feature is absent, so
# the refresh is refused and changes no file; the result is the documented one. The running workspace is shown by the
# host journey J-PV-38.
demo_home="$(mktemp -d)"
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
set +e
env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox" refresh --project examples/preview --format json \
  > "$evidence_dir/refresh-preview.json" 2> "$evidence_dir/refresh-preview.stderr"
demo_exit=$?
set -e
if [[ "$demo_exit" -ne 4 ]]; then
  printf 'aibox refresh outside a container exited %s, want 4.\n' "$demo_exit" >&2
  exit 1
fi
if [[ -n "$(find "$demo_home" -mindepth 1 -print -quit)" ]]; then
  printf 'aibox refresh outside a container created files under HOME.\n' >&2
  exit 1
fi
python3 - "$evidence_dir/refresh-preview.json" <<'PY'
import json, sys
document = json.load(open(sys.argv[1]))
assert document["operation"] == "refresh_workspace" and document["outcome"] == "refused", document
assert document["error"]["code"] == "unsupported_definition", document
PY

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 scripts/spec/check-preview-docs.py "$evidence_dir/hugo"
git diff --check

# The V1-13 acceptance suite: the products under test are built with the build tag pvtest, whose seams are the
# environment names PV_TEST_*; the build without the tag is the release build, which must ignore them.
acceptance_status=absent
if [[ -x tests/acceptance/v1-13/run.sh ]]; then
  acceptance_status=ran
  seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-13-bin.XXXXXX")"
  chmod 755 "$seam_dir"
  for name in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
    CGO_ENABLED=0 go build -trimpath -tags pvtest -o "$seam_dir/$name" "./cmd/$name"
  done
  # J-PV-23 starts the workspace products: they carry the test seams of terminal-workspace and themes (tags twtest thtest).
  mkdir "$seam_dir/tw"
  CGO_ENABLED=0 go build -tags "twtest thtest" -o "$seam_dir/tw" ./cmd/...
  chmod -R a+rX "$seam_dir"
  # --aibox-release is not an option of the runner: the shipped executables are checked for seams above (no PV_TEST_ string).
  tests/acceptance/v1-13/run.sh --aibox "$seam_dir/tw/aibox" --aibox-tmux "$seam_dir/tw/aibox-tmux" --aibox-agent-signal "$seam_dir/tw/aibox-agent-signal" \
    --aibox-status "$seam_dir/tw/aibox-status" --aibox-harness "$seam_dir/tw/aibox-harness" \
    --aibox-preview "$seam_dir/aibox-preview" --aibox-tex "$seam_dir/aibox-tex" --aibox-copy "$seam_dir/aibox-copy" --aibox-pdf-server "$seam_dir/aibox-pdf-server" \
    --repo "$repo_root" --evidence "$evidence_dir/acceptance" \
    > "$evidence_dir/acceptance.txt"
  rm -rf "$seam_dir"
fi

# The earlier phases still pass: V1-12 chains V1-10, V1-06 and V1-07.
./scripts/verify-v1-12.sh > "$evidence_dir/verify-v1-12.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-13 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$contract_commit" "$acceptance_status" "$acceptance_summary" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, contractCommit, acceptanceStatus, acceptancePath] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const text = name => readFileSync(join(directory, name), 'utf8');
const pages = Number((text('hugo-build.txt').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const demo = JSON.parse(text('refresh-preview.json'));
const names = ['aibox-preview', 'aibox-tex', 'aibox-copy', 'aibox-pdf-server'];
const evidence = {
  phase: 'V1-13', verification: 'offline', specs: ['workspace-preview@v1'], contractCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  executables: Object.fromEntries(names.map(name => [name, {reproducible: true, builds: 2, amd64Digest: digest(`${name}-linux-amd64`), arm64Digest: digest(`${name}-linux-arm64`)}])),
  feature: {id: 'workspace/preview', componentTests: 'features/test/preview.test.mjs', componentTestsUseTestPins: true, packageSums: 'verified', pins: text('preview-pins.txt').trim(),
    sidecarImage: {index: text('image-1.digest').trim(), builds: 2, sourceDateEpoch: 0, registry: 'throwaway docker-registry on loopback, read back', published: false},
    digestsFile: 'digests.json', note: 'the committed pins.json equals the digests this run built (executables, both architectures) and pushed (sidecar image); nothing is published to a real registry'},
  demo: {command: 'aibox refresh --project examples/preview --format json', outsideContainer: true, outcome: demo.outcome, error: demo.error.code, result: 'refresh-preview.json', resultDigest: digest('refresh-preview.json')},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-preview-docs.py'},
  acceptance: {runner: 'tests/acceptance/v1-13/run.sh', status: acceptanceStatus, summary: acceptancePath || null},
  checks: ['FREEZE.sha256 and no change to spec/workspace-preview/v1 since its tag', 'gofmt -l', 'go vet ./...', 'go test ./...', 'go test -race ./...', 'go test -tags pvtest', 'go mod verify',
    'dependency families and network packages of the four executables', 'reproducible builds for amd64 and arm64', 'no test seam in the shipped executables',
    'specification, fixture, generated-data and documentation checks', 'Feature sources, component tests with a test pins file, SHA256SUMS of workspace/preview', 'sidecar image built twice (SOURCE_DATE_EPOCH=0), pushed to a loopback registry, committed pins.json equals the run digests',
    'roadmap demo outside a container', 'v1 Hugo build and preview documentation check', 'V1-12 gate (with V1-10, V1-06 and V1-07)', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-PV-30 to J-PV-38 (real terminal, browser, Docker; run separately on a disposable host)'],
  failed: [], skipped: [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'stage'].includes(name)),
};
if (!(pages > 0) || demo.outcome !== 'refused') throw new Error('V1-13 offline evidence is incomplete: ' + JSON.stringify(evidence.demo));
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-13 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
