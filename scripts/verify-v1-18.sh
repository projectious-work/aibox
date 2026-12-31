#!/usr/bin/env bash
# Verify V1-18's offline gate (workspace-review@v3): the frozen contract is unchanged, Go format/vet/tests (also -race and
# the test build with the tag rvtest), the dependency families of aibox-review, the reproducible static builds of the
# executable, the specification and fixture checks, the Feature workspace/review (static checks, component tests with a TEST
# pins file, the staged packages and their SHA256SUMS, the packaged pins, which must be verified), the
# documentation (generated parts, the check against fixtures/docs/required.json, the Hugo build), the example, the
# embedded knowledge store, the acceptance suite of tests/acceptance/v1-18 when it exists, then the V1-12 gate (which chains
# V1-10, V1-06 and V1-07). It runs in localhost/aibox-docs-build:go1.27.0 as the gate user.
#
# RV-003: the third-party pins of the Feature are verified from the release host run (J-RV-19), not offline: the offline gate
# builds with a test pins file, asserts that a copy of the packaged file with an unverified entry is refused and prints the
# unverified entries of the packaged file; --require-verified-pins (the release gate) fails on any of them.
# The V1-18 acceptance suite is called as
#   tests/acceptance/v1-18/run.sh --aibox-review <rvtest build> --aibox-review-release <release build> --repo <root> [--evidence <dir>]
# The host journeys J-RV-18 to J-RV-20 run separately on a disposable host.
set -euo pipefail

require_verified_pins=0
skip_chain=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --require-verified-pins) require_verified_pins=1; shift ;;
    --no-chain) skip_chain=1; shift ;;
    *) printf 'usage: %s [--require-verified-pins] [--no-chain]\n' "$0" >&2; exit 2 ;;
  esac
done

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-18 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-18-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# The frozen contract is unchanged: its checksum list and its freeze tag. workspace-review@v3 governs the code; v1 and v2
# are superseded but stay frozen, and they must not change either.
contract_commit="none (tag missing in this checkout)"
for version in v1 v2 v3; do
  (cd "docs/specs/workspace-review/$version" && sha256sum --quiet -c FREEZE.sha256)
  if [[ -n "$(git diff --name-only "docs/specs/workspace-review/$version" HEAD -- "docs/specs/workspace-review/$version")" ]]; then
    printf 'docs/specs/workspace-review/%s differs from its tag.\n' "$version" >&2
    exit 1
  fi
  if git rev-parse -q --verify "docs/specs/workspace-review/$version^{commit}" > /dev/null; then
    tag_commit="$(git rev-parse "docs/specs/workspace-review/$version^{commit}")"
    if [[ -n "$(git diff --name-only "$tag_commit" HEAD -- "docs/specs/workspace-review/$version")" ]]; then
      printf 'docs/specs/workspace-review/%s changed since its tag.\n' "$version" >&2
      exit 1
    fi
    [[ "$version" == v3 ]] && contract_commit="$tag_commit"
  fi
done

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go vet -tags rvtest ./cmd/aibox-review ./internal/review/...
go test ./...
go test -tags rvtest ./cmd/aibox-review ./internal/review/...
go test -race ./cmd/aibox-review ./internal/review/...
go mod verify

# RV-010, RV-057: aibox-review has no MCP, runtime or container code and opens no network connection.
go list -deps ./cmd/aibox-review > "$evidence_dir/aibox-review-deps.txt"
if grep -E 'modelcontextprotocol|internal/mcpserver|internal/lifecycle|docker|podman|containerd' "$evidence_dir/aibox-review-deps.txt"; then
  printf 'aibox-review depends on a forbidden package family.\n' >&2
  exit 1
fi
if grep -E '^(net|net/.*|crypto/tls|crypto/x509)$' "$evidence_dir/aibox-review-deps.txt"; then
  printf 'aibox-review depends on a network package.\n' >&2
  exit 1
fi

# The Feature binary: the build command of delivery.feature.build, twice per architecture.
for arch in amd64 arm64; do
  for name in aibox-review; do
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
cp "$evidence_dir/aibox-review-linux-$native_arch" "$evidence_dir/aibox-review.native"
case "$("$evidence_dir/aibox-review.native" --version)" in
  "aibox-review 1.0.0") ;;
  *) printf 'aibox-review --version does not print the feature version 1.0.0.\n' >&2; exit 1 ;;
esac
# The shipped helper holds no test seam: the seams are behind the build tag rvtest (RV-043, RV-123).
if grep -a -q -e 'AIBOX_TEST_RV_' "$evidence_dir/aibox-review-linux-$native_arch"; then
  printf 'The shipped aibox-review holds a test seam.\n' >&2
  exit 1
fi

# Contracts, schemas and fixtures.
node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
uv run --script scripts/spec/validate-contracts.py
python3 -I scripts/spec/build-review-docs.py --check
node scripts/spec/render-devcontainer-examples.mjs --check

# The embedded knowledge store is current (this phase changes no topic; the check proves it).
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/storegen" ./internal/knowledge/cmd/storegen
"$evidence_dir/storegen" --check internal/knowledge/generated

# Features: sources match the catalog, the component tests (the publish test builds the binaries), the staged package.
node scripts/v1-05-features.mjs check
node --test features/test/*.test.mjs > "$evidence_dir/feature-tests.txt"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage-review" \
  --feature workspace/review --runtime-bin-dir "$evidence_dir" > /dev/null
review_package="$evidence_dir/stage-review/namespace-1/review"
for arch in amd64 arm64; do
  grep -q "^$(sha256sum "$evidence_dir/aibox-review-linux-$arch" | cut -d ' ' -f 1)  bin/aibox-review-linux-$arch\$" "$review_package/SHA256SUMS"
done
(cd "$review_package" && sha256sum --quiet -c SHA256SUMS)
# The packaged pins are complete and their status is printed (RV-003); the component test asserts the refusal of an unverified entry.
python3 -I - features/src/workspace/review/pins.json "$require_verified_pins" <<'PY'
import json, re, sys
pins = json.load(open(sys.argv[1]))
assert pins["schemaVersion"] == "aibox.review-pins/v1" and [i["name"] for i in pins["items"]] == ["delta", "gh-dash"], pins
open_items = [i["name"] for i in pins["items"] if i["status"] != "verified"]
for item in pins["items"]:
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", item["version"] or ""), item["name"]
    for arch in ("amd64", "arm64"):
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"][arch] or ""), (item["name"], arch)
print("review pins: %d item(s), unverified: %s" % (len(pins["items"]), ", ".join(open_items) or "none"))
if open_items and sys.argv[2] == "1":
    sys.exit("the review pins are not verified: " + ", ".join(open_items))
PY

# Roadmap demo (V1-18): aibox-review doctor --format json in a clean home without a credential: the local diff is ready,
# the pull-request review is optional, the boundary lists and the fallback are reported (RV-093). The started workspace is shown
# by the host journey J-RV-18.
demo_home="$(mktemp -d)"
demo_repo="$(mktemp -d)"
git -C "$demo_repo" init -q -b main
git -C "$demo_repo" remote add origin git@github.com:example/example.git
set +e
(cd "$demo_repo" && env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox-review.native" doctor --format json) \
  > "$evidence_dir/doctor-demo.json" 2> "$evidence_dir/doctor-demo.stderr"
demo_exit=$?
set -e
[[ "$demo_exit" -eq 0 ]] || { printf 'aibox-review doctor exited %s, want 0.\n' "$demo_exit" >&2; exit 1; }
python3 -I - "$evidence_dir/doctor-demo.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["schemaVersion"] == "aibox.review-status/v1", d
assert d["localDiff"]["ready"] is True and d["prReview"]["optional"] is True and d["fallback"]["available"] is True, d
assert d["boundary"]["networkWritePossible"] == "unknown" and d["boundary"]["credentials"] == [], d["boundary"]
assert len(d["boundary"]["enforced"]) == 4 and len(d["boundary"]["reported"]) == 6 and len(d["boundary"]["notEnforced"]) == 7, d["boundary"]
PY
if [[ -n "$(find "$demo_home" -mindepth 1 -not -path "$demo_home/.local*" -print -quit)" ]]; then
  printf 'aibox-review doctor created files under HOME other than its log.\n' >&2
  exit 1
fi

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 -I scripts/spec/check-review-docs.py "$evidence_dir/hugo"
git diff --check

# The V1-18 acceptance suite (tests/acceptance/v1-18): the product under test is built with the build tag rvtest, whose seams
# are the environment names AIBOX_TEST_RV_* (dev note, reading S-SEAMS); the build without the tag is --aibox-review-release,
# which must ignore them.
acceptance_status=absent
if [[ -x tests/acceptance/v1-18/run.sh ]]; then
  acceptance_status=ran
  seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-18-bin.XXXXXX")"
  chmod 755 "$seam_dir"
  CGO_ENABLED=0 go build -trimpath -tags rvtest -o "$seam_dir/aibox-review" ./cmd/aibox-review
  tests/acceptance/v1-18/run.sh --aibox-review "$seam_dir/aibox-review" --aibox-review-release "$evidence_dir/aibox-review.native" \
    --repo "$repo_root" --evidence "$evidence_dir/acceptance" > "$evidence_dir/acceptance.txt"
  rm -rf "$seam_dir"
fi

# The earlier phases still pass: V1-12 chains V1-10, V1-06 and V1-07 (and exits 3 where tmux 3.5a is missing in the image).
chain_status=skipped
chain_exit=0
if [[ $skip_chain -eq 0 ]]; then
  chain_status=ran
  set +e
  ./scripts/verify-v1-12.sh > "$evidence_dir/verify-v1-12.txt" 2>&1
  chain_exit=$?
  set -e
  if [[ $chain_exit -ne 0 && $chain_exit -ne 3 ]]; then
    tail -n 40 "$evidence_dir/verify-v1-12.txt" >&2
    printf 'The V1-12 gate failed (exit %s).\n' "$chain_exit" >&2
    exit 1
  fi
fi

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-18 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$contract_commit" "$acceptance_status" "$chain_status" "$chain_exit" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, contractCommit, acceptanceStatus, chainStatus, chainExit] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const text = name => readFileSync(join(directory, name), 'utf8');
const pages = Number((text('hugo-build.txt').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const demo = JSON.parse(text('doctor-demo.json'));
const evidence = {
  phase: 'V1-18', verification: 'offline', specs: ['workspace-review@v3'], contractCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  executables: {'aibox-review': {reproducible: true, builds: 2, amd64Digest: digest('aibox-review-linux-amd64'), arm64Digest: digest('aibox-review-linux-arm64')}},
  feature: {id: 'workspace/review', componentTests: 'features/test/review.test.mjs', testPinsFile: true, packageSums: 'verified',
    unverifiedPinRefused: true, note: 'third-party pins are verified at the release host run (RV-003); the offline gate builds with a test pins file'},
  demo: {command: 'aibox-review doctor --format json', localDiffReady: demo.localDiff.ready, prReviewOptional: demo.prReview.optional,
    fallbackAvailable: demo.fallback.available, result: 'doctor-demo.json', resultDigest: digest('doctor-demo.json')},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-review-docs.py'},
  acceptance: {runner: 'tests/acceptance/v1-18/run.sh', status: acceptanceStatus},
  chain: {gate: 'scripts/verify-v1-12.sh', status: chainStatus, exit: Number(chainExit)},
  checks: ['FREEZE.sha256 and no change to docs/specs/workspace-review/v1 and v2 since their tags', 'gofmt -l', 'go vet ./... and with the tag rvtest', 'go test ./... and with the tag rvtest',
    'go test -race of aibox-review and internal/review', 'go mod verify', 'dependency families of aibox-review and no network package',
    'reproducible builds of aibox-review for amd64 and arm64', 'no test seam in the shipped helper', 'specification, example and contract checks',
    'Feature sources, component tests with a test pins file, SHA256SUMS of workspace/review', 'embedded knowledge store is current',
    'roadmap demo (aibox-review doctor in a clean home)', 'v1 Hugo build and review documentation check', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-RV-18 to J-RV-20 (a disposable linux/amd64 host with Docker; the real pins are verified there)',
    ...(Number(chainExit) === 3 ? ['offline-tmux journeys of the V1-12 gate (tmux 3.5a is missing in the gate image)'] : [])],
  failed: [], skipped: [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'stage-review'].includes(name)),
};
if (!(pages > 0)) throw new Error('V1-18 offline evidence is incomplete');
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-18 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
if [[ $chain_exit -eq 3 ]]; then
  printf 'BLOCKED: the V1-12 gate reported exit 3 (tmux 3.5a missing in the gate image); its offline-tmux journeys were not run.\n' >&2
  exit 3
fi
