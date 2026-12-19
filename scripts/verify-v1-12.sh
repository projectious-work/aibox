#!/usr/bin/env bash
# Verify V1-12's offline gate (workspace-theme@v1, terminal-workspace@v3 and operator-interface@v3): the frozen contracts
# are unchanged, Go format/vet/tests (also -race), the dependency families of the helpers, the
# reproducible static builds of the five executables, the specification and fixture checks, the
# Features workspace/terminal and workspace/theme (static checks, component tests with a TEST pins file, the staged
# packages and their SHA256SUMS), the roadmap demo (aibox refresh on examples/customized outside a
# container), the documentation and the v1 Hugo build, then the V1-10 gate (which chains V1-06 and
# V1-07). It runs in localhost/aibox-docs-build:go1.27.0 as the gate user.
#
# TW-202, TH-120: the journeys of the kind offline-tmux (J-TW-13 to J-TW-15, J-TH-21 to J-TH-23) need tmux 3.5a and J-TH-08 needs the pinned Starship. When the
# gate image has no tmux 3.5a the gate runs every other check, prints
#   BLOCKED: tmux 3.5a missing in gate image
# and exits 3: a gate that skips those journeys does not pass the phase.
# The third-party pins of the Feature are verified at the Feature build, not offline (TW-022): the
# offline gate builds with a test pins file and lists the unverified entries of pins.json in the
# evidence; --require-verified-pins (the release gate) fails on any of them.
# The V1-12 acceptance suite (tests/acceptance/v1-12) runs when it exists; the host journeys
# J-TW-24 to J-TW-26 (scripts/verify-v1-11-host.py) and J-TH-30 to J-TH-36 (scripts/verify-v1-12-host.py) run separately on a disposable host.
set -euo pipefail

acceptance_summary=""
require_verified_pins=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --acceptance-summary)
      [[ -n "${2:-}" ]] || { printf 'usage: --acceptance-summary <summary.json>\n' >&2; exit 2; }
      acceptance_summary="$(realpath "$2")"
      shift 2
      ;;
    --require-verified-pins) require_verified_pins=1; shift ;;
    *) printf 'usage: %s [--acceptance-summary <summary.json>] [--require-verified-pins]\n' "$0" >&2; exit 2 ;;
  esac
done

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-12 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-12-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# The frozen contracts are unchanged: their checksum lists and their freeze tags.
for contract in workspace-theme/v1 terminal-workspace/v3 operator-interface/v3; do
  (cd "spec/$contract" && sha256sum --quiet -c FREEZE.sha256)
  if [[ -n "$(git diff --name-only "spec/$contract" HEAD -- "spec/$contract")" ]]; then
    printf 'spec/%s differs from its tag.\n' "$contract" >&2
    exit 1
  fi
done
# settings-and-logging@v2 (CFG-045, registered by V1-12) has no tag: the commit that last changed it is its contract commit.
(cd spec/settings-and-logging/v2 && sha256sum --quiet -c FREEZE.sha256)
if [[ -n "$(git diff --name-only 9b052b60a9ec7a79266f9fcc20b3ba944dd3c5c5 HEAD -- spec/settings-and-logging/v2)" ]]; then
  printf 'spec/settings-and-logging/v2 differs from its contract commit.\n' >&2
  exit 1
fi
contract_commit="$(git rev-parse "spec/terminal-workspace/v3^{commit}")"
theme_commit="$(git rev-parse "spec/workspace-theme/v1^{commit}")"
oi_commit="$(git rev-parse "spec/operator-interface/v3^{commit}")"

python3 scripts/check-starship-pin.py
unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go test ./...
go test -race ./...
go mod verify

# TW-003, TW-114, TW-270: the helpers have no MCP, runtime or container code; aibox-tmux and
# aibox-agent-signal open no network connection; aibox-status runs no external program.
for helper in aibox-tmux aibox-agent-signal aibox-status; do
  go list -deps "./cmd/$helper" > "$evidence_dir/$helper-deps.txt"
  if grep -E 'modelcontextprotocol|internal/mcpserver|internal/lifecycle|docker|podman|containerd' "$evidence_dir/$helper-deps.txt"; then
    printf '%s depends on a forbidden package family.\n' "$helper" >&2
    exit 1
  fi
done
for helper in aibox-tmux aibox-agent-signal; do
  if grep -E '^(net|net/.*|crypto/tls|crypto/x509)$' "$evidence_dir/$helper-deps.txt"; then
    printf '%s depends on a network package.\n' "$helper" >&2
    exit 1
  fi
done
# `aibox-status list` reads tmux options through the session runner (dev-note reading F4 R5, spec
# defect D1: TW-095 against TW-114), so only the collector sources must run no external program.
if grep -l '"os/exec"' internal/terminal/status/*.go cmd/aibox-status/*.go 2>/dev/null | grep -v _test.go; then
  printf 'the aibox-status collectors import os/exec (TW-114).\n' >&2
  exit 1
fi

# -trimpath, no VCS stamp: the binary digest does not depend on the checkout path.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
GOOS=darwin GOARCH=arm64 go build -trimpath -o "$evidence_dir/aibox-darwin-arm64" ./cmd/aibox

# The Feature binaries: the build command of delivery.feature.build, twice per architecture and executable.
for arch in amd64 arm64; do
  for name in aibox aibox-tmux aibox-agent-signal aibox-status aibox-harness aibox-theme; do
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
for name in aibox aibox-tmux aibox-agent-signal aibox-status aibox-theme; do
  cp "$evidence_dir/$name-linux-$native_arch" "$evidence_dir/$name.native"
  want=1.1.0
  [[ "$name" == aibox-theme ]] && want=1.0.0
  case "$("$evidence_dir/$name.native" --version)" in
    *"$want"*) ;;
    *) printf '%s --version does not print the feature version %s.\n' "$name" "$want" >&2; exit 1 ;;
  esac
done
# The shipped helpers hold no test seam: the seams are behind the build tag twtest.
for name in aibox-tmux aibox-agent-signal aibox-status aibox-theme; do
  if grep -a -q -e 'AIBOX_TEST_TW_' -e 'AIBOX_TEST_TH_' "$evidence_dir/$name-linux-$native_arch"; then
    printf 'The shipped %s holds a test seam.\n' "$name" >&2
    exit 1
  fi
done

# Contracts, schemas and fixtures: the terminal-workspace and operator-interface checks run inside validate-contracts.py.
node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
node scripts/spec/validate-credential-recipes.mjs
uv run --script scripts/spec/validate-contracts.py
uv run --script scripts/spec/check-theme-fixtures.py
python3 scripts/spec/build-theme-docs.py --check
node scripts/spec/render-devcontainer-examples.mjs --check

# The acceptance harnesses and the host gates test themselves before they judge a product (minor 8 of the V1-12 verification):
# the unit tests of both suites and the --selftest of both host scripts (no Docker: fake engine, a correct and a broken stand-in).
(cd tests/acceptance/v1-11 && python3 -I -m unittest discover -s unit -t .) > "$evidence_dir/harness-unit-v1-11.txt" 2>&1 || { cat "$evidence_dir/harness-unit-v1-11.txt" >&2; exit 1; }
(cd tests/acceptance/v1-12 && python3 -I -m unittest discover -s unit -t .) > "$evidence_dir/harness-unit-v1-12.txt" 2>&1 || { cat "$evidence_dir/harness-unit-v1-12.txt" >&2; exit 1; }
python3 -I scripts/verify-v1-11-host.py --selftest > "$evidence_dir/host-selftest-v1-11.txt" 2>&1 || { cat "$evidence_dir/host-selftest-v1-11.txt" >&2; exit 1; }
python3 -I scripts/verify-v1-12-host.py --selftest > "$evidence_dir/host-selftest-v1-12.txt" 2>&1 || { cat "$evidence_dir/host-selftest-v1-12.txt" >&2; exit 1; }

# Features: sources match the catalog, the component tests (the publish test builds the binaries), the
# static checks of workspace/terminal and its staged package with the digests of the reproducible build.
node scripts/v1-05-features.mjs check
node --test features/test/*.test.mjs > "$evidence_dir/feature-tests.txt"
if [[ $require_verified_pins -eq 1 ]]; then
  uv run --script scripts/spec/check-terminal-feature.py --require-verified > "$evidence_dir/terminal-feature-check.txt"
else
  uv run --script scripts/spec/check-terminal-feature.py > "$evidence_dir/terminal-feature-check.txt"
fi
cat "$evidence_dir/terminal-feature-check.txt"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage" \
  --feature workspace/terminal --runtime-bin-dir "$evidence_dir" > /dev/null
terminal_package="$evidence_dir/stage/namespace-1/terminal"
for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
  for arch in amd64 arm64; do
    grep -q "^$(sha256sum "$evidence_dir/$name-linux-$arch" | cut -d ' ' -f 1)  bin/$name-linux-$arch\$" "$terminal_package/SHA256SUMS"
  done
done
(cd "$terminal_package" && sha256sum --quiet -c SHA256SUMS)
# The Feature workspace/theme: the pinned Starship must be verified (TH-102); its package equals the builds.
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage-theme" \
  --feature workspace/theme --runtime-bin-dir "$evidence_dir" > /dev/null
theme_package="$evidence_dir/stage-theme/namespace-1/theme"
for arch in amd64 arm64; do
  grep -q "^$(sha256sum "$evidence_dir/aibox-theme-linux-$arch" | cut -d ' ' -f 1)  bin/aibox-theme-linux-$arch\$" "$theme_package/SHA256SUMS"
done
(cd "$theme_package" && sha256sum --quiet -c SHA256SUMS)
python3 - features/src/workspace/theme/pins.json "$require_verified_pins" <<'PY'
import json, sys
pins = json.load(open(sys.argv[1]))
open_items = [i["name"] for i in pins["items"] if i["status"] != "verified"]
print("theme pins: %d item(s), unverified: %s" % (len(pins["items"]), ", ".join(open_items) or "none"))
if open_items and sys.argv[2] == "1":
    sys.exit("the theme pins are not verified: " + ", ".join(open_items))
PY

# Roadmap demo (V1-12): aibox refresh on examples/customized. Outside a container the marker of the
# Feature is absent, so the refresh is refused and changes no file (TW-019); the result is the
# documented one. The running workspace is shown by the host journey J-TW-25.
demo_home="$(mktemp -d)"
set +e
env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox" refresh --project examples/customized --format json \
  > "$evidence_dir/refresh-customized.json" 2> "$evidence_dir/refresh-customized.stderr"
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
python3 - "$evidence_dir/refresh-customized.json" "$PWD" <<'PY'
import json, sys
path, root = sys.argv[1:3]
with open(path) as handle:
    document = json.load(handle)
assert document["operation"] == "refresh_workspace" and document["outcome"] == "refused", document
assert document["error"]["code"] == "unsupported_definition", document
target = document.get("target")
if target and target["workspaceRoot"].startswith(root + "/"):
    target["workspaceRoot"] = target["workspaceRoot"][len(root) + 1:]
with open(path, "w") as handle:
    json.dump(document, handle, separators=(",", ":"))
    handle.write("\n")
PY

# tmux 3.5a (TW-202, Q13): the offline-tmux journeys run in this image or the phase is blocked.
tmux_blocked=0
if [[ "$(tmux -V 2>/dev/null || true)" != "tmux 3.5a" ]]; then
  tmux_blocked=1
  printf 'BLOCKED: tmux 3.5a missing in gate image (found: %s)\n' "$(tmux -V 2>/dev/null || echo none)" >&2
fi

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 scripts/spec/check-terminal-docs.py "$evidence_dir/hugo"
python3 scripts/spec/check-theme-docs.py "$evidence_dir/hugo"
git diff --check

# The V1-12 acceptance suite (tests/acceptance/v1-12/README.md): the products under test are built with
# the build tag twtest, whose seams are the environment names AIBOX_TEST_TW_* (dev note, reading S-SEAMS);
# the build without the tag is --aibox-release, which must ignore them (TW-004). The offline-tmux
# journeys run on the tmux 3.5a of this image.
acceptance_status=absent
if [[ -x tests/acceptance/v1-12/run.sh ]]; then
  acceptance_status=ran
  # World-readable directory: the journeys that run the products as uid 65534 (an unwritable store) need to execute them.
  seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-12-bin.XXXXXX")"
  chmod 755 "$seam_dir"
  for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
    CGO_ENABLED=0 go build -trimpath -tags twtest -o "$seam_dir/$name" "./cmd/$name"
  done
  CGO_ENABLED=0 go build -trimpath -tags thtest -o "$seam_dir/aibox-theme" ./cmd/aibox-theme
  CGO_ENABLED=0 go build -trimpath -o "$seam_dir/aibox-harness" ./cmd/aibox-harness
  # Both suites of this gate (V1-12: J-TH-*, V1-11: J-TW-*) run journey by journey, ACCEPTANCE_JOBS at a time (default 4 of the
  # shared cores), each journey with a limit of ACCEPTANCE_JOURNEY_TIMEOUT seconds of monotonic time (default 900) that fails
  # with the journey's name. The aggregate is $evidence_dir/acceptance/summary.json.
  python3 -I scripts/run-acceptance-parallel.py --evidence "$evidence_dir/acceptance" \
    --suite tests/acceptance/v1-11 --suite tests/acceptance/v1-12 -- \
    --aibox "$seam_dir/aibox" --aibox-tmux "$seam_dir/aibox-tmux" \
    --aibox-agent-signal "$seam_dir/aibox-agent-signal" --aibox-status "$seam_dir/aibox-status" \
    --aibox-harness "$seam_dir/aibox-harness" --aibox-theme "$seam_dir/aibox-theme" --aibox-release "$evidence_dir/aibox" \
    --repo "$repo_root" > "$evidence_dir/acceptance.txt" || { cat "$evidence_dir/acceptance.txt" >&2; printf 'acceptance failed; evidence: %s/acceptance\n' "$evidence_dir" >&2; exit 1; }
  : "${acceptance_summary:=$evidence_dir/acceptance/summary.json}"
  rm -rf "$seam_dir"
fi

# The earlier phases still pass: V1-10 chains V1-06 and V1-07.
./scripts/verify-v1-10.sh > "$evidence_dir/verify-v1-10.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-12 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$contract_commit" "$oi_commit" "$theme_commit" "$tmux_blocked" "$acceptance_status" "$acceptance_summary" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, contractCommit, oiCommit, themeCommit, tmuxBlocked, acceptanceStatus, acceptancePath] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const text = name => readFileSync(join(directory, name), 'utf8');
const pages = Number((text('hugo-build.txt').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const demo = JSON.parse(text('refresh-customized.json'));
const unverified = (text('terminal-feature-check.txt').match(/\((\d+) unverified: ([^)]*)\)/) || []);
const evidence = {
  phase: 'V1-12', verification: 'offline', specs: ['workspace-theme@v1', 'terminal-workspace@v3', 'operator-interface@v3', 'settings-and-logging@v2'], contractCommit, workspaceThemeCommit: themeCommit, operatorInterfaceCommit: oiCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  go: {binary: 'aibox', static: true, binaryDigest: digest('aibox'), darwinArm64Digest: digest('aibox-darwin-arm64')},
  executables: Object.fromEntries(['aibox', 'aibox-tmux', 'aibox-agent-signal', 'aibox-status', 'aibox-theme'].map(name =>
    [name, {reproducible: true, builds: 2, amd64Digest: digest(`${name}-linux-amd64`), arm64Digest: digest(`${name}-linux-arm64`)}])),
  feature: {id: 'workspace/terminal', componentTests: 'features/test/terminal.test.mjs', testPinsFile: true, packageSums: 'verified',
    themeFeature: {id: 'workspace/theme', componentTests: 'features/test/theme.test.mjs', packageSums: 'verified'},
    unverifiedPins: unverified[2] ? unverified[2].split(', ') : [],
    note: 'third-party pins are verified at the Feature build (TW-022); the offline gate builds with a test pins file'},
  demo: {command: 'aibox refresh --project examples/customized --format json', outsideContainer: true, outcome: demo.outcome, error: demo.error.code,
    result: 'refresh-customized.json', resultDigest: digest('refresh-customized.json')},
  tmux: {required: '3.5a', status: tmuxBlocked === '1' ? 'blocked' : 'present'},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-terminal-docs.py, scripts/spec/check-theme-docs.py'},
  acceptance: {runner: 'scripts/run-acceptance-parallel.py (tests/acceptance/v1-11 and tests/acceptance/v1-12 run.sh)', status: acceptanceStatus, summary: acceptancePath || null},
  checks: ['FREEZE.sha256 and no change to spec/terminal-workspace/v3 and spec/operator-interface/v3 since their tags, and to spec/settings-and-logging/v2 since its contract commit', 'gofmt -l', 'go vet ./...',
    'go test ./...', 'go test -race ./...', 'go mod verify', 'dependency families of the helpers', 'static Linux build and macOS arm64 cross build',
    'reproducible builds of the five executables for amd64 and arm64', 'no test seam in the shipped helpers',
    'specification, example and contract checks', 'Feature sources, component tests with a test pins file, SHA256SUMS of workspace/terminal',
    'roadmap demo outside a container', 'harness unit tests of the V1-11 and V1-12 suites and the --selftest of both host scripts', 'v1 Hugo build and terminal documentation check', 'V1-10 gate (with V1-06 and V1-07)', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-TW-24 to J-TW-26 (Ghostty, a generic terminal, a real harness; scripts/verify-v1-11-host.py)',
    'host journeys J-TH-30 to J-TH-36 (Docker, real terminals, a human; scripts/verify-v1-12-host.py)',
    ...(tmuxBlocked === '1' ? ['offline-tmux journeys J-TW-13 to J-TW-15 and J-TH-21 to J-TH-23 (tmux 3.5a is missing in the gate image)'] : [])],
  failed: [], skipped: tmuxBlocked === '1' ? ['J-TW-13', 'J-TW-14', 'J-TW-15', 'J-TH-21', 'J-TH-22', 'J-TH-23'] : [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'stage'].includes(name)),
};
if (!(pages > 0) || demo.outcome !== 'refused') throw new Error('V1-12 offline evidence is incomplete: ' + JSON.stringify(evidence.demo));
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-12 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
if [[ $tmux_blocked -eq 1 ]]; then
  printf 'BLOCKED: tmux 3.5a missing in gate image; the offline-tmux journeys J-TW-13 to J-TW-15 and J-TH-21 to J-TH-23 were not run.\n' >&2
  exit 3
fi
