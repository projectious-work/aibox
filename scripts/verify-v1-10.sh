#!/usr/bin/env bash
# Verify V1-10's offline gate (harness-state@v2): the frozen contract is
# unchanged, Go format/vet/tests (also with the harnesstest tag and -race), the
# dependency families of aibox-harness, the reproducible static builds, the
# plan and merge fixtures through the real binaries, the launch decisions, the
# roadmap demo (examples/harnesses), the Feature checks and component tests,
# the harness documentation and the v1 Hugo build, then the V1-06 and V1-07
# gates. It runs in localhost/aibox-docs-build:go1.27.0 as the gate user.
# The V1-10 acceptance suite (tests/acceptance/v1-10) and the host journeys
# J-HS-10 to J-HS-17 (linux/amd64 with Docker) run separately.
# Pass the acceptance run's summary.json with --acceptance-summary to record its
# counts; the summary must name the binary this gate builds.
set -euo pipefail

acceptance_summary=""
if [[ "${1:-}" == "--acceptance-summary" && -n "${2:-}" ]]; then
  acceptance_summary="$(realpath "$2")"
  shift 2
fi
if [[ $# -ne 0 ]]; then
  printf 'usage: %s [--acceptance-summary <summary.json>]\n' "$0" >&2
  exit 2
fi

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-10 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-10-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
contract_tag=spec/harness-state/v2

# The frozen contract is unchanged: its checksum list and the freeze tag.
(cd spec/harness-state/v2 && sha256sum --quiet -c FREEZE.sha256)
contract_commit="$(git rev-parse "$contract_tag^{commit}")"
if [[ -n "$(git diff --name-only "$contract_tag" HEAD -- spec/harness-state/v2)" ]]; then
  printf 'spec/harness-state/v2 differs from the tag %s.\n' "$contract_tag" >&2
  exit 1
fi

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go vet -tags harnesstest ./cmd/aibox-harness
go test ./...
go test -tags harnesstest ./cmd/aibox-harness
go test -race ./...
go mod verify

# aibox-harness has no network, Docker or tmux code (A4, J-HS-09 b). crypto/sha256 stays: the
# managed-entry marker is a SHA-256 over the entry (its internal crypto packages come with it), and os/user
# stays for the passwd home of rule M13.
go list -deps ./cmd/aibox-harness > "$evidence_dir/harness-deps.txt"
if grep -E '^(net|net/.*|crypto/tls|crypto/x509|crypto/rsa|crypto/ecdsa|crypto/ed25519|crypto/ecdh|crypto/hmac|crypto/rand|plugin)$|docker|podman|tmux|containerd' "$evidence_dir/harness-deps.txt"; then
  printf 'aibox-harness depends on a forbidden package family.\n' >&2
  exit 1
fi

# -trimpath, no VCS stamp: the binary digest does not depend on the checkout path.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
GOOS=darwin GOARCH=arm64 go build -trimpath -o "$evidence_dir/aibox-darwin-arm64" ./cmd/aibox

# The Feature binary: the build command of ownedFeatures[workspace/runtime], twice per architecture.
for arch in amd64 arm64; do
  for run in 1 2; do
    CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" \
      -o "$evidence_dir/aibox-harness-linux-$arch.$run" ./cmd/aibox-harness
  done
  cmp "$evidence_dir/aibox-harness-linux-$arch.1" "$evidence_dir/aibox-harness-linux-$arch.2"
  mv "$evidence_dir/aibox-harness-linux-$arch.1" "$evidence_dir/aibox-harness-linux-$arch"
  rm "$evidence_dir/aibox-harness-linux-$arch.2"
done
native_arch="$(go env GOARCH)"
cp "$evidence_dir/aibox-harness-linux-$native_arch" "$evidence_dir/aibox-harness"
# aibox-harness-test: the same program with the three test flags (HS-123); never shipped.
CGO_ENABLED=0 go build -trimpath -buildvcs=false -tags harnesstest -o "$evidence_dir/aibox-harness-test" ./cmd/aibox-harness
if grep -a -q -e '--test-bin-dir' -e '--test-home' -e '--test-shell' -e 'harnesstest' "$evidence_dir/aibox-harness"; then
  printf 'The shipped aibox-harness holds a test seam.\n' >&2
  exit 1
fi
[[ "$("$evidence_dir/aibox-harness" --version)" == "aibox-harness 1.0.0" ]]

# Roadmap demo (V1-10): the harness state of examples/harnesses.
demo_home="$(mktemp -d)"
env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox" inspect --context local \
  --project examples/harnesses --format json \
  > "$evidence_dir/inspect-harnesses.json" 2> "$evidence_dir/inspect-harnesses.stderr"
# The evidence copy holds no local path: the workspace root is written relative to the repository.
python3 - "$evidence_dir/inspect-harnesses.json" "$PWD" <<'PY'
import json, sys
path, root = sys.argv[1:3]
with open(path) as handle:
    document = json.load(handle)
target = document["target"]
if target["workspaceRoot"].startswith(root + "/"):
    target["workspaceRoot"] = target["workspaceRoot"][len(root) + 1:]
if target["workspaceRoot"].startswith("/"):
    raise SystemExit("inspect-harnesses.json still holds an absolute workspace root")
with open(path, "w") as handle:
    json.dump(document, handle, separators=(",", ":"))
    handle.write("\n")
PY
# No network, Docker or runtime: the plan, the launch decision and the merge of the example run in
# an empty network namespace where the kernel allows one (J-HS-09 c); the method is recorded.
network_method=none
if unshare -rn true 2>/dev/null; then
  network_method=unshare-rn
  net_run() { env -i HOME="$demo_home" PATH="$PATH" unshare -rn "$@"; }
else
  net_run() { env -i HOME="$demo_home" PATH="$PATH" "$@"; }
fi
net_run "$evidence_dir/aibox-harness" plan --project examples/harnesses --format json > "$evidence_dir/plan-harnesses.json"
net_run "$evidence_dir/aibox-harness" plan --probe --project examples/harnesses --format json > "$evidence_dir/plan-probe-harnesses.json"
net_run "$evidence_dir/aibox-harness" launch claude --dry-run --project examples/harnesses --format json > "$evidence_dir/launch-claude.json"
net_run "$evidence_dir/aibox-harness" merge --dry-run --project examples/harnesses \
  --source examples/harnesses/.devcontainer/managed-entries.example.json --format json > "$evidence_dir/merge-harnesses.json"
rm -rf "$demo_home"

# The plan, merge, path and launch fixtures through the binaries, against their goldens.
uv run --script scripts/spec/check-harness-fixtures.py "$evidence_dir/aibox" "$evidence_dir/aibox-harness" \
  "$evidence_dir/aibox-harness-test" "$evidence_dir/harness-fixtures"

# Features: sources match the catalog, the component tests (the publish test builds the runtime
# binaries), and the package of workspace/runtime holds the digests of the reproducible build.
node scripts/v1-05-features.mjs check
node --test features/test/*.test.mjs > "$evidence_dir/feature-tests.txt"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage" \
  --feature workspace/runtime --runtime-bin-dir "$evidence_dir" > /dev/null
runtime_package="$evidence_dir/stage/namespace-1/runtime"
for arch in amd64 arm64; do
  grep -q "^$(sha256sum "$evidence_dir/aibox-harness-linux-$arch" | cut -d ' ' -f 1)  bin/aibox-harness-linux-$arch\$" \
    "$runtime_package/SHA256SUMS"
done
(cd "$runtime_package" && sha256sum --quiet -c SHA256SUMS)

node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
node scripts/spec/validate-credential-recipes.mjs
uv run --script scripts/spec/validate-contracts.py
node scripts/spec/render-devcontainer-examples.mjs --check

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 scripts/spec/check-harness-docs.py "$evidence_dir/hugo"
git diff --check

# The earlier phases still pass: V1-06 and V1-07 run their own gates on this tree.
./scripts/verify-v1-06.sh > "$evidence_dir/verify-v1-06.txt"
./scripts/verify-v1-07.sh > "$evidence_dir/verify-v1-07.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-10 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$v1_base" "$contract_commit" "$network_method" "$acceptance_summary" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, v1Base, contractCommit, networkMethod, acceptancePath] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const text = name => readFileSync(join(directory, name), 'utf8');
const json = name => JSON.parse(text(name));
const pages = Number((text('hugo-build.txt').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const demo = json('inspect-harnesses.json');
const state = demo.data.harnessState;
const plan = json('plan-harnesses.json');
const fixtures = json('harness-fixtures/harness-fixtures-summary.json');
const canonical = value => JSON.stringify(value, (key, member) => member && typeof member === 'object' && !Array.isArray(member)
  ? Object.fromEntries(Object.entries(member).sort(([a], [b]) => a < b ? -1 : 1)) : member);
function acceptance() {
  const base = {runner: 'tests/acceptance/v1-10/run.sh'};
  if (!acceptancePath) return {...base, status: 'separate', recorded: false};
  const raw = readFileSync(acceptancePath);
  const run = JSON.parse(raw);
  const binary = digest('aibox').replace(/^sha256:/, '');
  if (run.aiboxSha256 !== binary) throw new Error(`acceptance run used aibox ${run.aiboxSha256}, the gate built ${binary}`);
  if (run.commit !== sourceCommit) throw new Error(`acceptance run is of commit ${run.commit}, the gate of ${sourceCommit}`);
  const counts = run.counts || {};
  if (run.infrastructureError || counts.failed !== 0 || counts.not_run !== 0 || !(counts.passed > 0)) {
    throw new Error('acceptance run did not pass: ' + JSON.stringify({counts, infrastructureError: run.infrastructureError}));
  }
  return {...base, status: 'passed', recorded: true, spec: run.spec, startedAt: run.started, finishedAt: run.finished,
    counts, summaryDigest: 'sha256:' + createHash('sha256').update(raw).digest('hex')};
}
const statuses = Object.fromEntries(state.harnesses.map(entry => [entry.id, entry.status]));
const evidence = {
  phase: 'V1-10', verification: 'offline', spec: 'harness-state@v2', contractCommit, sourceCommit, startedAt, finishedAt,
  actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  go: {nativeTarget: `${process.platform}/${process.arch}`, binary: 'aibox', static: true, binaryDigest: digest('aibox'),
    darwinArm64Binary: 'aibox-darwin-arm64', darwinArm64Digest: digest('aibox-darwin-arm64')},
  runtime: {command: 'CGO_ENABLED=0 GOOS=linux GOARCH=<arch> go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" ./cmd/aibox-harness',
    reproducible: true, builds: 2,
    amd64Digest: digest('aibox-harness-linux-amd64'), arm64Digest: digest('aibox-harness-linux-arm64'),
    testBinaryDigest: digest('aibox-harness-test')},
  demo: {command: 'aibox inspect --context local --project examples/harnesses --format json',
    result: 'inspect-harnesses.json', resultDigest: digest('inspect-harnesses.json'), outcome: demo.outcome,
    panes: state.panes, statuses, sensitiveRequestCount: state.authority.sensitiveRequestCount,
    planEqualsInspect: canonical(plan) === canonical(state)},
  harnessFixtures: {script: 'scripts/spec/check-harness-fixtures.py', plan: fixtures.plan, merge: fixtures.merge,
    path: fixtures.path, launch: fixtures.launch, failed: fixtures.failed},
  network: {method: networkMethod},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-harness-docs.py'},
  v0: {current: true, check: `no change under cli/ or images/ since ${v1Base}`},
  checks: ['FREEZE.sha256 and no change to spec/harness-state/v2 since its tag', 'gofmt -l', 'go vet ./... and with the harnesstest tag',
    'go test ./... and with the harnesstest tag', 'go test -race ./...', 'go mod verify', 'dependency families of aibox-harness',
    'static Linux build and macOS arm64 cross build', 'reproducible aibox-harness builds for amd64 and arm64',
    'no test seam in the shipped binary', 'roadmap demo on examples/harnesses', 'plan equals inspect',
    'plan, merge, path and launch fixtures through the binaries', 'Feature sources, component tests and SHA256SUMS of workspace/runtime',
    'specification and example checks', 'Draft 2020-12 fixtures', 'v1 Hugo build and harness documentation check',
    'V1-06 gate', 'V1-07 gate', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-HS-10 to J-HS-17 (linux/amd64 with Docker; scripts/verify-v1-10-host.py)'],
  containerAcceptance: acceptance(),
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'stage'].includes(name)),
  failed: [], skipped: [],
};
const expectedPanes = ['claude', 'opencode'];
if (!(pages > 0) || demo.outcome !== 'succeeded' || JSON.stringify(state.panes) !== JSON.stringify(expectedPanes)
  || statuses.claude !== 'launchable' || statuses.opencode !== 'launchable' || statuses.codex !== 'installed_not_launched'
  || statuses.pi !== 'installed_not_launched' || state.authority.sensitiveRequestCount !== 0
  || !evidence.demo.planEqualsInspect || fixtures.failed.length !== 0 || fixtures.plan < 13 || fixtures.merge < 41) {
  throw new Error('V1-10 offline evidence is incomplete: ' + JSON.stringify(evidence.demo));
}
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-10 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
