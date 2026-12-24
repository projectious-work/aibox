#!/usr/bin/env bash
# Verify V1-21's offline gate (trust-boundary@v1, environment-lifecycle@v4, credential-transfer@v3 and
# operator-interface@v6): the frozen contracts are unchanged, Go format/vet/tests (also -race and with the tags trtest,
# mgtest and harnesstest), the reproducible static builds of aibox and aibox-harness and the seam builds, the refusal of the
# trust seam variables by the release build, the specification, fixture and architecture checks, the embedded knowledge
# store, the documentation (the v1 Hugo build), the acceptance suite of tests/acceptance/v1-21, then the V1-20 gate unless
# --no-chain is given. A missing freeze tag and a missing suite fail the gate.
# It runs in localhost/aibox-docs-build:go1.27.0 as the gate user.
#
# The V1-21 acceptance suite belongs to the tests track and is called as
#   tests/acceptance/v1-21/run.sh --aibox BIN --harness HARNESS --trtest BIN_TRTEST --harness-trtest HARNESS_TRTEST
#     --evidence DIR
# where BIN and HARNESS are the release builds of aibox and aibox-harness, and the two others are the builds with the tag
# trtest (trust-boundary@v1 testSeams). Its own controls (unit) run first.
# The host journeys run separately on a disposable linux/amd64 host.
# Prerequisites: those of scripts/verify-v1-20.sh; the freeze tags of the four contracts must be in the checkout.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/frozen-spec.sh"

skip_chain=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-chain) skip_chain=1; shift ;;
    *) printf 'usage: %s [--no-chain]\n' "$0" >&2; exit 2 ;;
  esac
done
command -v uv >/dev/null || { printf 'uv is required (jsonschema 4.23.0 comes with the script headers).\n' >&2; exit 2; }

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-21 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-21-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-21.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT

# The frozen contracts are unchanged: their checksum lists and their freeze tags.
for contract in trust-boundary/v1 environment-lifecycle/v3 environment-lifecycle/v4 credential-transfer/v3 operator-interface/v6; do
  (cd "docs/specs/$contract" && sha256sum --quiet -c FREEZE.sha256)
  tag="spec/${contract%/*}/${contract#*/}"
  tag_commit="$(git rev-parse -q --verify "$tag^{commit}")" || { printf 'The freeze tag %s is missing in this checkout.\n' "$tag" >&2; exit 1; }
  frozen_spec_unchanged "$tag_commit" "$contract" || exit 1
  if [[ "$contract" == trust-boundary/v1 ]]; then contract_commit="$tag_commit"; fi
done

python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -E '^error: docs/specs/(trust-boundary|environment-lifecycle/v[34]|credential-transfer/v3|operator-interface/v6)/' <<<"$specs_out"; then
  printf 'check-specs reports errors under the specs of V1-21.\n' >&2; exit 1
fi
known="$(grep -cE '^error: ' <<<"$specs_out" || true)"
printf 'check-specs: %s error line(s) outside the specs of V1-21 (91 known)\n' "$known"
if [[ "$known" -ne 91 ]]; then
  printf 'check-specs does not report exactly the 91 known errors; fix the new one, or lower the number where one is gone.\n' >&2; exit 1
fi

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
for tag in trtest mgtest harnesstest; do go vet -tags "$tag" ./...; done
go test -p 4 -timeout 30m ./...
go test -p 4 -timeout 30m -tags trtest ./internal/lifecycle/... ./internal/harnessmerge/... ./internal/settings/... ./cmd/...
go test -p 4 -timeout 30m -race ./internal/lifecycle/... ./internal/harnessmerge/... ./internal/redact/... ./internal/mcpserver/...
go mod verify

# The executables: the release builds twice (reproducible) and the builds with the seams of trust-boundary@v1 testSeams.
for name in aibox aibox-harness; do
  for run in 1 2; do
    CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$evidence_dir/$name.$run" "./cmd/$name"
  done
  cmp "$evidence_dir/$name.1" "$evidence_dir/$name.2"
  mv "$evidence_dir/$name.1" "$evidence_dir/$name"
  rm -f "$evidence_dir/$name.2"
done
seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-21-bin.XXXXXX")"
chmod 755 "$seam_dir"
for name in aibox aibox-harness; do
  CGO_ENABLED=0 go build -trimpath -tags trtest -o "$seam_dir/$name" "./cmd/$name"
done
# The supported target is linux/amd64: build and vet it also where the gate runs on another architecture.
GOOS=linux GOARCH=amd64 go build ./...
GOOS=linux GOARCH=amd64 go vet ./...
# The release build refuses the trust seam variables as unknown names (testSeams.release).
refusal_home="$(mktemp -d)"
for name in SWAP_AFTER_READ BEFORE_WRITE; do
  set +e
  env -i HOME="$refusal_home" PATH="$PATH" "AIBOX_TEST_TR_$name=1" "$evidence_dir/aibox" inspect --context local --project examples/minimal --format json --log-level off \
    > "$evidence_dir/refusal.json" 2> "$evidence_dir/refusal.stderr"
  refusal_exit=$?
  set -e
  if [[ $refusal_exit -ne 2 ]] || ! grep -q "AIBOX_TEST_TR_$name" "$evidence_dir/refusal.json" "$evidence_dir/refusal.stderr"; then
    printf 'The release build did not refuse AIBOX_TEST_TR_%s (exit %s).\n' "$name" "$refusal_exit" >&2
    exit 1
  fi
done

# Contracts, schemas, fixtures and the architecture rules.
node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
python3 scripts/spec/check-architecture.py

# The embedded knowledge store is current: generated from the guide pages, the templates and the schemas.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/storegen" ./internal/knowledge/cmd/storegen
"$evidence_dir/storegen" --check internal/knowledge/generated

# Roadmap demo (V1-21): the workspace-local read of the minimal example. The denial of host authority from inside a
# container is a host journey.
env -i HOME="$(mktemp -d)" PATH="$PATH" "$evidence_dir/aibox" inspect --context local --project examples/minimal --format json --log-level off \
  > "$evidence_dir/demo-inspect.json"

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
git diff --check

# The V1-21 acceptance suite (tests/acceptance/v1-21).
[[ -x tests/acceptance/v1-21/run.sh ]] || { printf 'The acceptance suite tests/acceptance/v1-21/run.sh is missing.\n' >&2; exit 1; }
acceptance_status=ran
python3 -B -m unittest discover -s tests/acceptance/v1-21/unit -t tests/acceptance/v1-21/unit \
  > "$evidence_dir/acceptance-controls.txt" 2>&1 || { tail -n 40 "$evidence_dir/acceptance-controls.txt" >&2; exit 1; }
tests/acceptance/v1-21/run.sh --aibox "$evidence_dir/aibox" --harness "$evidence_dir/aibox-harness" \
  --trtest "$seam_dir/aibox" --harness-trtest "$seam_dir/aibox-harness" \
  --evidence "$evidence_dir/acceptance" > "$evidence_dir/acceptance.txt"
rm -rf "$seam_dir"

# The earlier phases still pass: the V1-20 gate chains the older gates (and exits 3 where tmux 3.5a is missing in the image).
chain_status=skipped
chain_exit=0
if [[ $skip_chain -eq 0 ]]; then
  chain_status=ran
  set +e
  ./scripts/verify-v1-20.sh > "$evidence_dir/verify-v1-20.txt" 2>&1
  chain_exit=$?
  set -e
  if [[ $chain_exit -ne 0 && $chain_exit -ne 3 ]]; then
    tail -n 40 "$evidence_dir/verify-v1-20.txt" >&2
    printf 'The V1-20 gate failed (exit %s).\n' "$chain_exit" >&2
    exit 1
  fi
fi

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-21 changes v0 sources:\n%s\n' "$v0_changes" >&2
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
const evidence = {
  phase: 'V1-21', verification: 'offline',
  specs: ['trust-boundary@v1', 'environment-lifecycle@v4', 'credential-transfer@v3', 'operator-interface@v6'], contractCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  executables: {aibox: {reproducible: true, builds: 2, digest: digest('aibox')},
    'aibox-harness': {reproducible: true, builds: 2, digest: digest('aibox-harness')}},
  demo: {command: 'aibox inspect --context local --project examples/minimal', resultDigest: digest('demo-inspect.json')},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed'},
  acceptance: {runner: 'tests/acceptance/v1-21/run.sh', status: acceptanceStatus},
  chain: {gate: 'scripts/verify-v1-20.sh', status: chainStatus, exit: Number(chainExit)},
  checks: ['FREEZE.sha256 and no change to the frozen specs of V1-21 since their tags', 'standards check and check-specs', 'gofmt -l',
    'go vet ./... and with the tags trtest, mgtest and harnesstest', 'go test ./... and with the tag trtest', 'go test -race of the lifecycle, harness, redaction and MCP packages', 'go mod verify',
    'reproducible builds of aibox and aibox-harness', 'linux/amd64 build and vet', 'the release build refuses the trust seam variables', 'specification and architecture checks',
    'embedded knowledge store is current', 'roadmap demo (local inspect)', 'v1 Hugo build', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys of trust-boundary@v1 (a disposable linux/amd64 host with Docker)',
    ...(chainStatus === 'skipped' ? ['the V1-20 gate (--no-chain)'] : []),
    ...(Number(chainExit) === 3 ? ['offline-tmux journeys of the V1-12 gate (tmux 3.5a is missing in the gate image)'] : [])],
  failed: [], skipped: [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'acceptance'].includes(name)),
};
if (!(pages > 0)) throw new Error('V1-21 offline evidence is incomplete');
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-21 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
if [[ $chain_exit -eq 3 ]]; then
  printf 'BLOCKED: the V1-20 gate reported exit 3 (tmux 3.5a missing in the gate image); its offline-tmux journeys were not run.\n' >&2
  exit 3
fi
