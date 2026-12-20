#!/usr/bin/env bash
# Verify V1-14's offline gate (audio-bridge@v1): the frozen contract is unchanged, Go format/vet/tests (also
# with the audiotest tag and -race), the dependency families of aibox-audio (no network, no crypto, no plugin),
# the reproducible static builds of aibox-audio and the test build without a seam in the shipped binary, the
# host plan fixtures through the real binary in an empty network namespace, the roadmap demo
# (examples/audio), the specification and example checks, the Feature sources and component tests, the
# SHA256SUMS of audio/diagnostics, the audio documentation and the v1 Hugo build, then the V1-10 gate (which
# runs V1-06 and V1-07). It runs in localhost/aibox-docs-build:go1.27.0 as the gate user.
# The V1-14 acceptance suite (tests/acceptance/v1-14) runs here when it exists; the host journeys J-AU-30 to
# J-AU-35 and J-AU-37 (linux/amd64 with Docker and a private PulseAudio server, scripts/verify-v1-14-host.py)
# run separately. Pass a finished acceptance run's summary.json with --acceptance-summary to record its counts;
# the summary must name the binary this gate builds.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/frozen-spec.sh"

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
  printf 'V1-14 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-14-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
contract_tag=spec/audio-bridge/v1

# The frozen contract is unchanged: its checksum list and the freeze tag.
(cd docs/specs/audio-bridge/v1 && sha256sum --quiet -c FREEZE.sha256)
contract_commit="$(git rev-parse "$contract_tag^{commit}")"
frozen_spec_unchanged "$contract_tag" audio-bridge/v1 || exit 1
# audio-bridge@v2 (the read-only audio guide of AU-084) is frozen too: its checksum list and its tag.
(cd docs/specs/audio-bridge/v2 && sha256sum --quiet -c FREEZE.sha256)
git rev-parse "spec/audio-bridge/v2^{commit}" >/dev/null
frozen_spec_unchanged spec/audio-bridge/v2 audio-bridge/v2 || exit 1

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go vet -tags audiotest ./cmd/aibox-audio
go test ./...
go test -tags audiotest ./cmd/aibox-audio
go test -race ./...
go mod verify

# aibox-audio opens no listener and dials nothing (AU-063): no network, TLS, crypto or plugin package.
go list -deps ./cmd/aibox-audio > "$evidence_dir/audio-deps.txt"
if grep -E '^(net|net/.*|crypto/.*|plugin)$|docker|podman|tmux|containerd' "$evidence_dir/audio-deps.txt"; then
  printf 'aibox-audio depends on a forbidden package family.\n' >&2
  exit 1
fi

# -trimpath, no VCS stamp: the binary digest does not depend on the checkout path.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
GOOS=darwin GOARCH=arm64 go build -trimpath -o "$evidence_dir/aibox-darwin-arm64" ./cmd/aibox
# The host copy builds for macOS too (the release asset of V1-23).
GOOS=darwin GOARCH=arm64 CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" \
  -o "$evidence_dir/aibox-audio-darwin-arm64" ./cmd/aibox-audio

# The Feature binary: the build command of ownedFeature.tool.build, twice per architecture.
for arch in amd64 arm64; do
  for run in 1 2; do
    CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" \
      -o "$evidence_dir/aibox-audio-linux-$arch.$run" ./cmd/aibox-audio
  done
  cmp "$evidence_dir/aibox-audio-linux-$arch.1" "$evidence_dir/aibox-audio-linux-$arch.2"
  mv "$evidence_dir/aibox-audio-linux-$arch.1" "$evidence_dir/aibox-audio-linux-$arch"
  rm "$evidence_dir/aibox-audio-linux-$arch.2"
done
native_arch="$(go env GOARCH)"
cp "$evidence_dir/aibox-audio-linux-$native_arch" "$evidence_dir/aibox-audio"
# aibox-audio-test: the same program with the test seams (AU-064); never packaged.
CGO_ENABLED=0 go build -trimpath -buildvcs=false -tags audiotest -o "$evidence_dir/aibox-audio-test" ./cmd/aibox-audio
# Go compares short strings inline, so the seam is checked by behaviour: the shipped binary rejects the
# flag (exit 2) and ignores the variable, the test build accepts both.
set +e
"$evidence_dir/aibox-audio" host check --test-root /nonexistent > /dev/null 2>&1
shipped_flag=$?
"$evidence_dir/aibox-audio-test" host check --test-root /nonexistent --format json > /dev/null 2>&1
test_flag=$?
set -e
[[ "$shipped_flag" -eq 2 && "$test_flag" -ne 2 ]]
[[ "$("$evidence_dir/aibox-audio" --version)" == "aibox-audio 1.0.0" ]]
[[ "$("$evidence_dir/aibox-audio-test" --version)" == "aibox-audio 1.0.0" ]]

# Roadmap demo (V1-14): the audio declaration of examples/audio.
demo_home="$(mktemp -d)"
env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox" inspect --context local \
  --project examples/audio --format json \
  > "$evidence_dir/inspect-audio.json" 2> "$evidence_dir/inspect-audio.stderr"
# The evidence copy holds no local path: the workspace root is written relative to the repository.
python3 - "$evidence_dir/inspect-audio.json" "$PWD" <<'PY'
import json, sys
path, root = sys.argv[1:3]
with open(path) as handle:
    document = json.load(handle)
target = document["target"]
if target["workspaceRoot"].startswith(root + "/"):
    target["workspaceRoot"] = target["workspaceRoot"][len(root) + 1:]
if target["workspaceRoot"].startswith("/"):
    raise SystemExit("inspect-audio.json still holds an absolute workspace root")
with open(path, "w") as handle:
    json.dump(document, handle, separators=(",", ":"))
    handle.write("\n")
PY

# The host plans through the binary, in an empty network namespace where the kernel allows one (J-AU-10).
network_method=none
if unshare -rn true 2>/dev/null; then
  network_method=unshare-rn
  net_run() { unshare -rn env -i HOME="$demo_home" PATH="" "$@"; }
else
  net_run() { env -i HOME="$demo_home" PATH="" "$@"; }
fi
plans=0
while IFS=' ' read -r fixture target server route port; do
  args=(host plan --target "$target" --server "$server" --route "$route" --format json)
  [[ "$port" == - ]] || args+=(--port "$port")
  net_run "$evidence_dir/aibox-audio" "${args[@]}" > "$evidence_dir/plan-$fixture.json"
  cmp "$evidence_dir/plan-$fixture.json" "docs/specs/audio-bridge/v1/fixtures/host-plan/$fixture.json"
  plans=$((plans + 1))
done <<'PLANS'
T01-pulseaudio-tcp T01 pulseaudio tcp -
T02-pulseaudio-tcp T02 pulseaudio tcp -
T03-pulseaudio-tcp T03 pulseaudio tcp -
T04-pulseaudio-tcp T04 pulseaudio tcp -
T04-pulseaudio-tcp-4800 T04 pulseaudio tcp 4800
T04-pipewire-tcp T04 pipewire tcp -
T04-pulseaudio-socket T04 pulseaudio socket -
T05-pulseaudio-tcp T05 pulseaudio tcp -
T05-pulseaudio-socket T05 pulseaudio socket -
T06-pulseaudio-tcp T06 pulseaudio tcp -
T06-pulseaudio-socket T06 pulseaudio socket -
PLANS
for bad in "T99" "T01 --route socket" "T04 --port 80"; do
  # shellcheck disable=SC2086
  if net_run "$evidence_dir/aibox-audio" host plan --target $bad > /dev/null 2>&1; then
    printf 'host plan accepted %s\n' "$bad" >&2
    exit 1
  fi
done
# The refusal of the host check in a container: the test build with a marker under a test root, no probe.
refuse_root="$(mktemp -d)"
touch "$refuse_root/.dockerenv"
set +e
net_run "$evidence_dir/aibox-audio-test" host check --test-root "$refuse_root" --format json > "$evidence_dir/host-check-container.json"
refused=$?
set -e
[[ "$refused" -eq 3 ]]
rm -rf "$demo_home" "$refuse_root"

# The contract: schemas, fixtures, goldens against the reference model, the example and the recipes.
uv run --script scripts/spec/check-audio-fixtures.py
python3 scripts/spec/check-audio-example.py

# Features: sources match the catalog, the component tests, and the package of audio/diagnostics holds
# the digests of the reproducible build.
node scripts/v1-05-features.mjs check --complete
node --test features/test/*.test.mjs > "$evidence_dir/feature-tests.txt"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$evidence_dir/stage" \
  --feature audio/voice --feature audio/diagnostics --runtime-bin-dir "$evidence_dir" > /dev/null
diagnostics_package="$evidence_dir/stage/namespace-1/diagnostics"
for arch in amd64 arm64; do
  grep -q "^$(sha256sum "$evidence_dir/aibox-audio-linux-$arch" | cut -d ' ' -f 1)  bin/aibox-audio-linux-$arch\$" \
    "$diagnostics_package/SHA256SUMS"
done
(cd "$diagnostics_package" && sha256sum --quiet -c SHA256SUMS)
[[ ! -e "$evidence_dir/stage/namespace-1/voice/bin" ]]

node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
node scripts/spec/validate-credential-recipes.mjs
uv run --script scripts/spec/validate-contracts.py
node scripts/spec/render-devcontainer-examples.mjs --check

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 scripts/spec/check-audio-docs.py "$evidence_dir/hugo"
git diff --check

# The acceptance suite of the tests track, when it exists (tests/acceptance/v1-14/run.sh).
if [[ -x tests/acceptance/v1-14/run.sh && -z "$acceptance_summary" ]]; then
  mkdir -p "$evidence_dir/acceptance"
  tests/acceptance/v1-14/run.sh --aibox "$evidence_dir/aibox" --aibox-audio "$evidence_dir/aibox-audio" \
    --aibox-audio-test "$evidence_dir/aibox-audio-test" --evidence "$evidence_dir/acceptance"
  acceptance_summary="$evidence_dir/acceptance/summary.json"
fi

# The earlier phases still pass: V1-10 runs its own gate on this tree, with V1-06 and V1-07.
./scripts/verify-v1-10.sh > "$evidence_dir/verify-v1-10.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-14 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$v1_base" "$contract_commit" "$network_method" "$plans" "$acceptance_summary" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, v1Base, contractCommit, networkMethod, planCount, acceptancePath] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const text = name => readFileSync(join(directory, name), 'utf8');
const json = name => JSON.parse(text(name));
const pages = Number((text('hugo-build.txt').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const demo = json('inspect-audio.json');
const audio = demo.data.configuration.find(entry => entry.key === 'devcontainer.audio');
function acceptance() {
  const base = {runner: 'tests/acceptance/v1-14/run.sh'};
  if (!acceptancePath) return {...base, status: 'absent', recorded: false};
  const raw = readFileSync(acceptancePath);
  const run = JSON.parse(raw);
  const binary = digest('aibox').replace(/^sha256:/, '');
  const used = (run.inputs || {}).aibox;
  if (used !== binary) throw new Error(`acceptance run used aibox ${used}, the gate built ${binary}`);
  if (run.commit !== sourceCommit) throw new Error(`acceptance run is of commit ${run.commit}, the gate of ${sourceCommit}`);
  const counts = run.counts || {};
  if (run.partial || (run.frozenInputs && (run.frozenInputs.changed.length || run.frozenInputs.missing.length)) || counts.failed !== 0 || counts.passed !== counts.total || counts.passed !== 15) {
    throw new Error('acceptance run did not pass: ' + JSON.stringify({counts, partial: run.partial, frozenInputs: run.frozenInputs}));
  }
  return {...base, status: 'passed', recorded: true, spec: run.spec, startedAt: run.started, finishedAt: run.finished,
    counts, summaryDigest: 'sha256:' + createHash('sha256').update(raw).digest('hex')};
}
const evidence = {
  phase: 'V1-14', verification: 'offline', spec: 'audio-bridge@v1', contractCommit, sourceCommit, startedAt, finishedAt,
  actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  go: {nativeTarget: `${process.platform}/${process.arch}`, binary: 'aibox', static: true, binaryDigest: digest('aibox'),
    darwinArm64Binary: 'aibox-darwin-arm64', darwinArm64Digest: digest('aibox-darwin-arm64')},
  helper: {command: 'CGO_ENABLED=0 GOOS=linux GOARCH=<arch> go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" ./cmd/aibox-audio',
    reproducible: true, builds: 2,
    amd64Digest: digest('aibox-audio-linux-amd64'), arm64Digest: digest('aibox-audio-linux-arm64'),
    darwinArm64Digest: digest('aibox-audio-darwin-arm64'), testBinaryDigest: digest('aibox-audio-test')},
  demo: {command: 'aibox inspect --context local --project examples/audio --format json',
    result: 'inspect-audio.json', resultDigest: digest('inspect-audio.json'), outcome: demo.outcome,
    route: audio.value.bridge.route, findings: audio.value.findings, prerequisites: audio.value.prerequisites},
  hostPlans: {through: 'aibox-audio host plan', fixtures: Number(planCount)},
  network: {method: networkMethod},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-audio-docs.py'},
  v0: {current: true, check: `no change under cli/ or images/ since ${v1Base}`},
  checks: ['FREEZE.sha256 and no change to docs/specs/audio-bridge/v1 and v2 since their tags', 'gofmt -l', 'go vet ./... and with the audiotest tag',
    'go test ./... and with the audiotest tag', 'go test -race ./...', 'go mod verify', 'dependency families of aibox-audio',
    'static Linux build and macOS arm64 cross builds', 'reproducible aibox-audio builds for amd64 and arm64',
    'no test seam in the shipped binary', 'roadmap demo on examples/audio', 'host plan fixtures through the binary',
    'host check refusal in a container', 'Draft 2020-12 fixtures and goldens against the reference model',
    'recipes, example and opt-in rules', 'Feature sources, component tests and SHA256SUMS of audio/diagnostics',
    'specification and example checks', 'v1 Hugo build and audio documentation check', 'V1-10 gate (with V1-06 and V1-07)',
    'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-AU-30 to J-AU-35 and J-AU-37 (linux/amd64 with Docker; scripts/verify-v1-14-host.py)'],
  containerAcceptance: acceptance(),
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'stage', 'acceptance'].includes(name)),
  failed: [], skipped: [],
};
if (!(pages > 0) || demo.outcome !== 'succeeded' || evidence.demo.route !== 'tcp' || !audio.value.findings.includes('bridge_exposes_input')
  || audio.value.client.feature === null || audio.value.client.helperFeature === null || Number(planCount) !== 11
  || evidence.demo.prerequisites.length !== 5) {
  throw new Error('V1-14 offline evidence is incomplete: ' + JSON.stringify(evidence.demo));
}
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-14 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
