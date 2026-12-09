#!/usr/bin/env bash
# Verify V1-07's offline gate: the frozen contract is unchanged, Go
# format/vet/tests, the static build, the roadmap demo (credentialDelivery of the
# file-bind example), the credential examples and fixtures through the built
# binary, the recipe pages and examples, the earlier phases' specification
# checks and the v1 Hugo build. It runs in localhost/aibox-docs-build:go1.27.0.
# The V1-07 acceptance suite (written independently from the contract, offline
# journeys J-CT-01 to J-CT-06) and the V1-06 harness need the development
# container's Python and rootless Podman, so they run separately there.
# Pass the V1-07 acceptance run's summary.json with --acceptance-summary to
# record its counts in evidence.json; the summary must name the binary this gate
# builds. The host journeys J-CT-10 to J-CT-24 are not part of this gate.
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
  printf 'V1-07 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-07-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
contract_tag=spec/credential-transfer/v2

# The frozen contract is unchanged: its checksum list and the freeze tag.
(cd spec/credential-transfer/v2 && sha256sum --quiet -c FREEZE.sha256)
contract_commit="$(git rev-parse "$contract_tag^{commit}")"
if [[ -n "$(git diff --name-only "$contract_tag" HEAD -- spec/credential-transfer/v2)" ]]; then
  printf 'spec/credential-transfer/v2 differs from the tag %s.\n' "$contract_tag" >&2
  exit 1
fi

# credential-transfer@v1 stays frozen too.
(cd spec/credential-transfer/v1 && sha256sum --quiet -c FREEZE.sha256)
if [[ -n "$(git diff --name-only spec/credential-transfer/v1 HEAD -- spec/credential-transfer/v1)" ]]; then
  printf 'spec/credential-transfer/v1 differs from its tag.\n' >&2
  exit 1
fi

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go test ./...
go test -race ./...
go mod verify
# -trimpath: the binary digest does not depend on the checkout path.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
GOOS=darwin GOARCH=arm64 go build -trimpath -o "$evidence_dir/aibox-darwin-arm64" ./cmd/aibox

# Roadmap demo (V1-07): the credentialDelivery classification of the file-bind example.
demo_home="$(mktemp -d)"
env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox" inspect --context local \
  --project examples/credential-file-bind --effective-config --format json \
  > "$evidence_dir/inspect-credential-file-bind.json" 2> "$evidence_dir/inspect-credential-file-bind.stderr"
rm -rf "$demo_home"

# The four examples, the negative fixture, the classification fixture and the
# canary fixture through the built binary, against their goldens (J-CT-05, J-CT-06).
uv run --script scripts/spec/check-credential-inspect.py "$evidence_dir/aibox" "$evidence_dir/credential-inspect"

node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
node scripts/spec/validate-credential-recipes.mjs
uv run --script scripts/spec/validate-contracts.py
node scripts/spec/render-devcontainer-examples.mjs --check

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
git diff --check

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-07 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$v1_base" "$contract_commit" "$acceptance_summary" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, readdirSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, v1Base, contractCommit, acceptancePath] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const text = name => readFileSync(join(directory, name), 'utf8');
const pages = Number((text('hugo-build.txt').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const demo = JSON.parse(text('inspect-credential-file-bind.json'));
const delivery = demo.data.credentialDelivery || [];
const inspected = JSON.parse(text('credential-inspect/credential-inspect-summary.json'));
// N5: the container acceptance run is recorded with its counts when given.
function acceptance() {
  const base = {runner: 'tests/acceptance/v1-07/run.sh'};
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
const evidence = {
  phase: 'V1-07', verification: 'offline', spec: 'credential-transfer@v2', contractCommit, sourceCommit, startedAt, finishedAt,
  actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  go: {nativeTarget: `${process.platform}/${process.arch}`, binary: 'aibox', static: true, binaryDigest: digest('aibox'),
    darwinArm64Binary: 'aibox-darwin-arm64', darwinArm64Digest: digest('aibox-darwin-arm64')},
  demo: {command: 'aibox inspect --context local --project examples/credential-file-bind --effective-config --format json',
    result: 'inspect-credential-file-bind.json', resultDigest: digest('inspect-credential-file-bind.json'), outcome: demo.outcome,
    credentialDelivery: delivery.map(({kind, class: cls, sourceForm, access}) => ({kind, class: cls, sourceForm, access}))},
  credentialInspect: {script: 'scripts/spec/check-credential-inspect.py', projects: inspected.cases.length, failed: inspected.failed},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed'},
  v0: {current: true, check: `no change under cli/ or images/ since ${v1Base}`},
  checks: ['FREEZE.sha256 and no change to spec/credential-transfer/v2 since its tag', 'gofmt -l', 'go vet ./...',
    'go test ./...', 'go test -race ./...', 'go mod verify', 'static Linux build and macOS arm64 cross build',
    'roadmap demo with --effective-config', 'credential examples and fixtures against their goldens through the binary',
    'recipe pages, snippets and examples', 'specification and example checks', 'Draft 2020-12 fixtures',
    'v1 Hugo build', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-CT-10 to J-CT-24 (linux/amd64 with Docker; scripts/verify-v1-07-host.py)'],
  containerAcceptance: acceptance(),
  artifacts: readdirSync(directory).filter(name => name !== 'evidence.json' && name !== 'hugo'),
  failed: [], skipped: [],
};
if (!(pages > 0) || demo.outcome !== 'succeeded' || delivery.length !== 2 || inspected.failed.length !== 0 || inspected.cases.length < 7) {
  throw new Error('V1-07 offline evidence is incomplete: ' + JSON.stringify({pages, outcome: demo.outcome, entries: delivery.length, inspected}));
}
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-07 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
