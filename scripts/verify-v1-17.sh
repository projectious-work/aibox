#!/usr/bin/env bash
# Verify V1-17 (harness-sidebar@v2), offline gate: the contract checks of the frozen specification, the frozen-contract tag
# comparison, gofmt/vet/tests (also -tags sbtest and -race), the dependency families and the reproducible build of
# ./cmd/aibox-sidebar (two builds, one SHA-256 per architecture, no test seam in the release binary), the Feature
# workspace/sidebar (static checks, component tests, staged package and SHA256SUMS; the pins stay unverified until the host
# journey J-SB-19), the example and its documentation checks, the v1 Hugo build (J-SB-11), the offline and offline-tmux
# journeys through tests/acceptance/v1-17/run.sh when it exists (this script never reads that suite), and the chained V1-12 gate
# (which chains V1-10, V1-07 and V1-06). The host journeys J-SB-18 to J-SB-20 run separately on a disposable host.
#
#   verify-v1-17.sh [--no-chain] [--acceptance-summary <summary.json>]
#
# --no-chain skips the chained V1-12 gate. The candidate worktree must be clean. When the gate image has no tmux 3.5a the
# gate runs every other check, prints `BLOCKED: tmux 3.5a missing in gate image` and exits 3.
set -euo pipefail

chain=1
acceptance_summary=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-chain) chain=0; shift ;;
    --acceptance-summary)
      [[ -n "${2:-}" ]] || { printf 'usage: --acceptance-summary <summary.json>\n' >&2; exit 2; }
      acceptance_summary="$(realpath "$2")"
      shift 2
      ;;
    *) printf 'usage: %s [--no-chain] [--acceptance-summary <summary.json>]\n' "$0" >&2; exit 2 ;;
  esac
done

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-17 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-17-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/frozen-spec.sh"
spec=docs/specs/harness-sidebar/v2

# The frozen contracts: their checksum lists, and (this version, its predecessor and the ones it builds on) no change since their tags.
for dir in docs/specs/harness-sidebar/v1 docs/specs/harness-sidebar/v2 docs/specs/terminal-workspace/v3 docs/specs/harness-state/v2 docs/specs/workspace-customization/v1 docs/specs/operator-interface/v4 docs/specs/workspace-theme/v1 docs/specs/guidance/v1 docs/specs/guidance/v2 docs/specs/doctor/v1 docs/specs/doctor/v2; do
  (cd "$dir" && sha256sum --quiet -c FREEZE.sha256)
done
for tag in harness-sidebar/v1 harness-sidebar/v2 terminal-workspace/v3 workspace-theme/v1; do
  if git rev-parse -q --verify "refs/tags/spec/$tag" >/dev/null; then
    frozen_spec_unchanged "spec/$tag" "$tag" || exit 1
  else
    printf 'tag spec/%s is missing.\n' "$tag" >&2
    exit 1
  fi
done
contract_commit="$(git rev-parse "spec/harness-sidebar/v2^{commit}")"  # standards-v3-paths: keep (a tag name)

# J-SB-01: the checker of this contract (schemas, fixtures, goldens, traceability, v0 blobs, frozen agreement).
uv run --script scripts/spec/check-sidebar-fixtures.py

python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -q "docs/specs/harness-sidebar/" <<<"$specs_out"; then
  printf 'check-specs reports errors under docs/specs/harness-sidebar/:\n%s\n' "$(grep "docs/specs/harness-sidebar/" <<<"$specs_out")" >&2
  exit 1
fi
node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
uv run --script scripts/spec/validate-contracts.py
node scripts/spec/render-devcontainer-examples.mjs --check
git diff --check

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go vet -tags sbtest ./cmd/aibox-sidebar ./internal/sidebar/...
go test ./...
go test -tags sbtest ./cmd/aibox-sidebar ./internal/sidebar/...
go test -race ./cmd/aibox-sidebar ./internal/sidebar/...
go test -race -tags sbtest ./cmd/aibox-sidebar ./internal/sidebar/...
go mod verify

# SB-003, SB-004: the helper opens no network connection, loads no plugin and has no runtime, container or MCP code.
go list -deps ./cmd/aibox-sidebar > "$evidence_dir/aibox-sidebar-deps.txt"
if grep -E '^(net|net/.*|crypto/tls|crypto/x509|plugin)$|modelcontextprotocol|internal/mcpserver|internal/lifecycle|docker|podman|containerd' "$evidence_dir/aibox-sidebar-deps.txt"; then
  printf 'aibox-sidebar depends on a forbidden package family.\n' >&2
  exit 1
fi

# The Feature binary: the build command of delivery.feature.build, twice per architecture; one digest each.
for arch in amd64 arm64; do
  for run in 1 2; do
    CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" \
      -o "$evidence_dir/aibox-sidebar-linux-$arch.$run" ./cmd/aibox-sidebar
  done
  cmp "$evidence_dir/aibox-sidebar-linux-$arch.1" "$evidence_dir/aibox-sidebar-linux-$arch.2"
  mv "$evidence_dir/aibox-sidebar-linux-$arch.1" "$evidence_dir/aibox-sidebar-linux-$arch"
  rm -f "${evidence_dir:?}/aibox-sidebar-linux-${arch:?}.2"
done
native_arch="$(go env GOARCH)"
cp "$evidence_dir/aibox-sidebar-linux-$native_arch" "$evidence_dir/aibox-sidebar.native"
case "$("$evidence_dir/aibox-sidebar.native" --version)" in
  *1.0.0*) ;;
  *) printf 'aibox-sidebar --version does not print the Feature version 1.0.0.\n' >&2; exit 1 ;;
esac
# The shipped helper holds no test seam: the seams are behind the build tag sbtest.
if grep -a -q 'AIBOX_TEST_SB_' "$evidence_dir/aibox-sidebar-linux-$native_arch"; then
  printf 'The shipped aibox-sidebar holds a test seam.\n' >&2
  exit 1
fi

# The Feature workspace/sidebar: sources match the catalog, the component tests (the publish test builds the binaries),
# the staged package and its SHA256SUMS; the pins stay unverified until J-SB-19 and are listed.
node scripts/v1-05-features.mjs check
node --test features/test/*.test.mjs > "$evidence_dir/feature-tests.txt"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage" \
  --feature workspace/sidebar --runtime-bin-dir "$evidence_dir" > /dev/null
sidebar_package="$evidence_dir/stage/namespace-1/sidebar"
for arch in amd64 arm64; do
  grep -q "^$(sha256sum "$evidence_dir/aibox-sidebar-linux-$arch" | cut -d ' ' -f 1)  bin/aibox-sidebar-linux-$arch\$" "$sidebar_package/SHA256SUMS"
done
(cd "$sidebar_package" && sha256sum --quiet -c SHA256SUMS)
python3 - features/src/workspace/sidebar/pins.json <<'PY' | tee "$evidence_dir/sidebar-pins.txt"
import json, sys
pins = json.load(open(sys.argv[1]))
for source in pins["sources"]:
    print("sidebar pins: %s verifiedVersion=%s unverified: %s" % (source["name"], source["verifiedVersion"],
          ", ".join(m for m, v in source["metrics"].items() if v != "verified") or "none"))
PY

# tmux 3.5a: the offline-tmux journeys run in this image or the phase is blocked.
tmux_blocked=0
if [[ "$(tmux -V 2>/dev/null || true)" != "tmux 3.5a" ]]; then
  tmux_blocked=1
  printf 'BLOCKED: tmux 3.5a missing in gate image (found: %s)\n' "$(tmux -V 2>/dev/null || echo none)" >&2
fi

# J-SB-11: the v1 Hugo build and the documentation check.
./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 scripts/spec/check-sidebar-docs.py "$evidence_dir/hugo"
git diff --check

# The V1-17 acceptance suite (tests/acceptance/v1-17), when it exists: the product is built with the build tag sbtest,
# whose seams are the environment names AIBOX_TEST_SB_*; --aibox-sidebar-release is the build without the tag.
acceptance_status=absent
unset SB17_SELFTEST_NO_GATE SB17_SELFTEST_NO_GENERATION  # switches of the self-test of the suite: they never reach a real run
if [[ -n "${V117_NESTED_GATE:-}" ]]; then
  # Started by J-SB-01 of the suite itself (SB-113): the suite is already running, so it is not started again.
  acceptance_status=nested
  chain=0
elif [[ -x tests/acceptance/v1-17/run.sh ]]; then
  acceptance_status=ran
  seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-17-bin.XXXXXX")"
  chmod 755 "$seam_dir"
  CGO_ENABLED=0 go build -trimpath -tags sbtest -o "$seam_dir/aibox-sidebar" ./cmd/aibox-sidebar
  # The offline-tmux journeys J-SB-12 to J-SB-17 run the real aibox-tmux session and aibox-agent-signal of V1-12 (build tag twtest,
  # whose seams are AIBOX_TEST_TW_*) and the real aibox; the sidebar has its own tag sbtest.
  for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
    CGO_ENABLED=0 go build -trimpath -tags twtest -o "$seam_dir/$name" "./cmd/$name"
  done
  tests/acceptance/v1-17/run.sh --aibox-sidebar "$seam_dir/aibox-sidebar" --aibox-sidebar-release "$evidence_dir/aibox-sidebar.native" \
    --aibox "$seam_dir/aibox" --aibox-tmux "$seam_dir/aibox-tmux" --aibox-agent-signal "$seam_dir/aibox-agent-signal" --aibox-status "$seam_dir/aibox-status" \
    --evidence "$evidence_dir/acceptance" --repo "$repo_root" > "$evidence_dir/acceptance.txt" \
    || { cat "$evidence_dir/acceptance.txt" >&2; printf 'acceptance failed; evidence: %s/acceptance\n' "$evidence_dir" >&2; exit 1; }
  : "${acceptance_summary:=$evidence_dir/acceptance/summary.json}"
  rm -rf "$seam_dir"
fi

# The earlier phases still pass: V1-12 chains V1-10, which chains V1-06 and V1-07.
chain_status=skipped
if [[ $chain -eq 1 ]]; then
  chain_status=passed
  ./scripts/verify-v1-12.sh > "$evidence_dir/verify-v1-12.txt"
fi

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-17 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

node - "$evidence_dir" "$candidate_sha" "$contract_commit" "$tmux_blocked" "$acceptance_status" "$acceptance_summary" "$chain_status" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const [directory, sourceCommit, contractCommit, tmuxBlocked, acceptanceStatus, acceptancePath, chainStatus] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const pages = Number((readFileSync(join(directory, 'hugo-build.txt'), 'utf8').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const evidence = {
  phase: 'V1-17', verification: 'offline', specs: ['harness-sidebar@v2'], contractCommit, sourceCommit,
  finishedAt: new Date().toISOString(), actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  executable: {name: 'aibox-sidebar', reproducible: true, builds: 2, amd64Digest: digest('aibox-sidebar-linux-amd64'), arm64Digest: digest('aibox-sidebar-linux-arm64')},
  feature: {id: 'workspace/sidebar', packageSums: 'verified', pins: readFileSync(join(directory, 'sidebar-pins.txt'), 'utf8').trim().split('\n')},
  tmux: {required: '3.5a', status: tmuxBlocked === '1' ? 'blocked' : 'present'},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-sidebar-docs.py'},
  acceptance: {suite: 'tests/acceptance/v1-17/run.sh', status: acceptanceStatus, summary: acceptancePath || null},
  chainedGate: {script: 'scripts/verify-v1-12.sh', status: chainStatus},
  notRun: ['host journeys J-SB-18 to J-SB-20 (a real harness, the pinned Claude Code status line and the key snippet on a disposable host)',
    ...(tmuxBlocked === '1' ? ['offline-tmux journeys (tmux 3.5a is missing in the gate image)'] : [])],
  failed: [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'stage'].includes(name)),
};
if (!(pages > 0)) throw new Error('V1-17 offline evidence is incomplete');
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-17 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
if [[ $tmux_blocked -eq 1 ]]; then
  printf 'BLOCKED: tmux 3.5a missing in gate image; the offline-tmux journeys were not run.\n' >&2
  exit 3
fi
printf 'V1-17 offline gate passed at %s\n' "$candidate_sha"
