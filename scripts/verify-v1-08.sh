#!/usr/bin/env bash
# Verify V1-08's offline gate (environment-lifecycle@v2): the frozen contract is
# unchanged, Go format/vet/tests (also with -race), the static build, a black-box
# smoke of the built binary that needs no container engine (a mutating command
# without an operator policy is refused with not_authorized and exit 3, and the
# lifecycle commands are registered), the specification, schema and fixture
# checks, the lifecycle documentation and the v1 Hugo build, then the V1-06 and
# V1-07 gates. It runs in localhost/aibox-docs-build:go1.27.0.
# The V1-08 acceptance suite (tests/acceptance/v1-08, offline journeys with fake
# executables) and the host journeys (linux/amd64 with Docker,
# scripts/verify-v1-08-host.py) run separately and are not part of this gate.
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
  printf 'V1-08 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-08-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
contract_tag=spec/environment-lifecycle/v2

# The frozen contract is unchanged: its checksum list and the freeze tag.
(cd spec/environment-lifecycle/v2 && sha256sum --quiet -c FREEZE.sha256)
contract_commit="$(git rev-parse "$contract_tag^{commit}")"
if [[ -n "$(git diff --name-only "$contract_tag" HEAD -- spec/environment-lifecycle/v2)" ]]; then
  printf 'spec/environment-lifecycle/v2 differs from the tag %s.\n' "$contract_tag" >&2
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

# -trimpath, no VCS stamp: the binary digest does not depend on the checkout path.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
GOOS=darwin GOARCH=arm64 go build -trimpath -o "$evidence_dir/aibox-darwin-arm64" ./cmd/aibox

# Black-box smoke without an engine: the lifecycle commands are registered, and a
# mutating command with no operator policy is refused (LC-080) with exit 3 before any call.
smoke_home="$(mktemp -d)"
smoke_project="$(mktemp -d)"
help_text="$(env -i HOME="$smoke_home" PATH="$PATH" "$evidence_dir/aibox" help)"
for command in build up stop remove rebuild status "operation status" attach; do
  grep -q "aibox $command " <<< "$help_text" || { printf 'aibox help does not list %s.\n' "$command" >&2; exit 1; }
done
set +e
env -i HOME="$smoke_home" PATH="$PATH" "$evidence_dir/aibox" build --project "$smoke_project" --format json \
  > "$evidence_dir/smoke-build-no-policy.json" 2> "$evidence_dir/smoke-build-no-policy.stderr"
smoke_exit=$?
set -e
rm -rf "$smoke_home" "$smoke_project"
if [[ "$smoke_exit" -ne 3 ]]; then
  printf 'build without a policy exited %s, want 3.\n' "$smoke_exit" >&2
  exit 1
fi

node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
node scripts/spec/validate-credential-recipes.mjs
uv run --script scripts/spec/validate-contracts.py
node scripts/spec/render-devcontainer-examples.mjs --check

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
node scripts/spec/check-lifecycle-docs.mjs "$evidence_dir/hugo" > "$evidence_dir/lifecycle-docs.txt"
git diff --check

# The earlier phases still pass: V1-06 and V1-07 run their own gates on this tree.
./scripts/verify-v1-06.sh > "$evidence_dir/verify-v1-06.txt"
./scripts/verify-v1-07.sh > "$evidence_dir/verify-v1-07.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-08 changes v0 sources:\n%s\n' "$v0_changes" >&2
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
const smoke = JSON.parse(text('smoke-build-no-policy.json'));
function acceptance() {
  const base = {runner: 'tests/acceptance/v1-08/run.sh'};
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
  phase: 'V1-08', verification: 'offline', spec: 'environment-lifecycle@v2', contractCommit, sourceCommit, startedAt, finishedAt,
  actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  go: {nativeTarget: `${process.platform}/${process.arch}`, binary: 'aibox', static: true, binaryDigest: digest('aibox'),
    darwinArm64Binary: 'aibox-darwin-arm64', darwinArm64Digest: digest('aibox-darwin-arm64')},
  smoke: {command: 'aibox build --project <empty directory> --format json (no operator policy)', exit: 3,
    result: 'smoke-build-no-policy.json', resultDigest: digest('smoke-build-no-policy.json'),
    outcome: smoke.outcome, errorCode: smoke.error && smoke.error.code},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-lifecycle-docs.mjs'},
  v0: {current: true, check: `no change under cli/ or images/ since ${v1Base}`},
  checks: ['FREEZE.sha256 and no change to spec/environment-lifecycle/v2 since its tag', 'gofmt -l', 'go vet ./...',
    'go test ./...', 'go test -race ./...', 'go mod verify', 'static Linux build and macOS arm64 cross build',
    'lifecycle commands registered and refusal without a policy through the binary',
    'specification, schema and fixture checks', 'Draft 2020-12 fixtures', 'example checks',
    'v1 Hugo build and lifecycle documentation check', 'V1-06 gate', 'V1-07 gate', 'git diff --check', 'no v0 source change'],
  notRun: ['offline journeys with fake executables (tests/acceptance/v1-08, separate track)',
    'host journeys (linux/amd64 with Docker; scripts/verify-v1-08-host.py)'],
  containerAcceptance: acceptance(),
  artifacts: readdirSync(directory).filter(name => name !== 'evidence.json' && name !== 'hugo'),
  failed: [], skipped: [],
};
if (!(pages > 0) || smoke.outcome !== 'refused' || !smoke.error || smoke.error.code !== 'not_authorized') {
  throw new Error('V1-08 offline evidence is incomplete: ' + JSON.stringify(evidence.smoke));
}
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-08 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
