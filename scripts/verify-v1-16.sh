#!/usr/bin/env bash
# Verify V1-16's offline gate (doctor@v3, guidance@v2 and operator-interface@v4): the frozen contracts are unchanged, Go
# format/vet/tests (also -race and the test build with the tag drtest), the reproducible static builds of the executable (the
# release build and the seam build), the refusal of every AIBOX_TEST_ name by the release build, the specification and fixture
# checks (the doctor fixtures, the guidance fixtures, the adaptation install check of the Feature harness), the embedded
# knowledge store, the roadmap demo (aibox doctor on examples/doctor-fault, with the same logical request through the
# MCP tool), the documentation (the v1 Hugo build), the acceptance suite of tests/acceptance/v1-16 when it exists, then the
# V1-18 gate (which chains V1-12, V1-10, V1-06 and V1-07) unless --no-chain is given. It runs in localhost/aibox-docs-build:go1.27.0
# as the gate user.
#
# The V1-16 acceptance suite is called as
#   tests/acceptance/v1-16/run.sh --aibox BIN --aibox-seams BIN_DRTEST --repo ROOT --evidence DIR --jobs N --uv UV --node NODE --go GO --strace STRACE
# where BIN is the release build, BIN_DRTEST is the build with the tag drtest (the seams of doctor@v3 testSeams) and an empty
# STRACE means that the host has no strace. The host journeys of doctor@v3 and guidance@v2 (J-DR-30 to J-DR-33 and J-GD-30 to
# J-GD-32) run separately on a disposable linux/amd64 host.
# Prerequisites: uv with the pinned package jsonschema 4.23.0 (the uv script headers; a warm uv cache for an offline run),
# node, python3, git.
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
  printf 'V1-16 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-16-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-16.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT

# The frozen contracts are unchanged: their checksum lists and their freeze tags.
contract_commit="none (tags missing in this checkout)"
for contract in doctor/v1 guidance/v1 doctor/v2 doctor/v3 guidance/v2 operator-interface/v4; do
  (cd "docs/specs/$contract" && sha256sum --quiet -c FREEZE.sha256)
  if git rev-parse -q --verify "spec/${contract%/*}/${contract#*/}^{commit}" > /dev/null; then
    tag_commit="$(git rev-parse "spec/${contract%/*}/${contract#*/}^{commit}")"
    frozen_spec_unchanged "$tag_commit" "$contract" || exit 1
    [[ "$contract" == doctor/v3 ]] && contract_commit="$tag_commit"
  fi
done

python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -E '^error: docs/specs/(doctor|guidance|operator-interface/v4)/' <<<"$specs_out"; then
  printf 'check-specs reports errors under the specs of V1-16.\n' >&2; exit 1
fi
known="$(grep -cE '^error: ' <<<"$specs_out" || true)"
printf 'check-specs: %s error line(s) outside the specs of V1-16 (91 known upstream)\n' "$known"
if [[ "$known" -gt 91 ]]; then printf 'more than the 91 known errors.\n' >&2; exit 1; fi

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go vet -tags drtest ./...
go test ./...
go test -tags drtest ./internal/doctor/... ./internal/doctorfacts/... ./internal/settings/... ./internal/usecase/... ./internal/lifecycle/... ./cmd/aibox/...
go test -race ./internal/doctor/... ./internal/doctorfacts/... ./internal/usecase/... ./internal/knowledge/...
go mod verify

# The executable: the release build twice (reproducible) and the build with the seams of doctor@v3 testSeams.
for run in 1 2; do
  CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$evidence_dir/aibox.$run" ./cmd/aibox
done
cmp "$evidence_dir/aibox.1" "$evidence_dir/aibox.2"
mv "$evidence_dir/aibox.1" "$evidence_dir/aibox"
rm -f "$evidence_dir/aibox.2"
seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-16-bin.XXXXXX")"
chmod 755 "$seam_dir"
CGO_ENABLED=0 go build -trimpath -tags drtest -o "$seam_dir/aibox" ./cmd/aibox
# The release build holds no seam name (J-DR-03) and refuses each AIBOX_TEST_ name as an unknown environment name.
if grep -a -q -e 'AIBOX_TEST_DR_' "$evidence_dir/aibox"; then
  printf 'The release build holds a test seam.\n' >&2
  exit 1
fi
refusal_home="$(mktemp -d)"
set +e
env -i HOME="$refusal_home" PATH="$PATH" AIBOX_TEST_DR_NOW=2026-01-01T00:00:00Z \
  "$evidence_dir/aibox" doctor --context local --project examples/doctor-fault --format json --log-level off \
  > "$evidence_dir/refusal.json" 2> "$evidence_dir/refusal.stderr"
set -e
python3 -I - "$evidence_dir/refusal.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
finding = [f for f in d["data"]["findings"] if f["code"] == "settings.resolve"][0]
assert finding["status"] == "failed" and "unknown_environment_name" in finding["message"], finding
assert finding["observedAt"] != "2026-01-01T00:00:00Z", "the release build honoured a seam clock"
PY

# Contracts, schemas and fixtures.
node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
uv run --script scripts/spec/check-doctor-fixtures.py check
uv run --script scripts/spec/check-guidance-fixtures.py check
uv run --script scripts/spec/check-guidance-fixtures.py emit-live "$tmp/live"
node scripts/spec/check-adaptation-install.mjs "$tmp/live"

# The embedded knowledge store is current: generated from the guide pages, the templates and the schemas.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/storegen" ./internal/knowledge/cmd/storegen
"$evidence_dir/storegen" --check internal/knowledge/generated

# Roadmap demo (V1-16): the read-only findings of the fault project, in a clean home and a clean environment.
demo_home="$(mktemp -d)"
set +e
env -i HOME="$demo_home" PATH="$PATH" "$evidence_dir/aibox" doctor --context local --project examples/doctor-fault --format json --log-level off \
  > "$evidence_dir/doctor-demo.json" 2> "$evidence_dir/doctor-demo.stderr"
demo_exit=$?
set -e
[[ "$demo_exit" -eq 2 ]] || { printf 'aibox doctor on examples/doctor-fault exited %s, want 2.\n' "$demo_exit" >&2; exit 1; }
python3 -I - "$evidence_dir/doctor-demo.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["operation"] == "check_workspace" and d["outcome"] == "succeeded", d
failed = {f["code"]: f for f in d["data"]["findings"] if f["status"] == "failed"}
assert "feature.options" in failed and failed["feature.options"]["severity"] == "error", failed
assert "aibox://guides/v1/tools" in failed["feature.options"]["remediation"], failed["feature.options"]
PY
if [[ -n "$(find "$demo_home" -mindepth 1 -not -path "$demo_home/.local*" -print -quit)" ]]; then
  printf 'aibox doctor created files under HOME other than its log.\n' >&2
  exit 1
fi

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
git diff --check

# The V1-16 acceptance suite (tests/acceptance/v1-16), when it exists.
acceptance_status=absent
if [[ -x tests/acceptance/v1-16/run.sh ]]; then
  acceptance_status=ran
  tests/acceptance/v1-16/run.sh --aibox "$evidence_dir/aibox" --aibox-seams "$seam_dir/aibox" --repo "$repo_root" \
    --evidence "$evidence_dir/acceptance" --jobs "${AIBOX_VERIFY_JOBS:-2}" --uv "$(command -v uv)" --node "$(command -v node)" \
    --go "$(command -v go)" --strace "$(command -v strace || true)" > "$evidence_dir/acceptance.txt"
fi
rm -rf "$seam_dir"

# The earlier phases still pass: V1-18 chains V1-12, V1-10, V1-06 and V1-07 (and exits 3 where tmux 3.5a is missing in the image).
chain_status=skipped
chain_exit=0
if [[ $skip_chain -eq 0 ]]; then
  chain_status=ran
  set +e
  ./scripts/verify-v1-18.sh > "$evidence_dir/verify-v1-18.txt" 2>&1
  chain_exit=$?
  set -e
  if [[ $chain_exit -ne 0 && $chain_exit -ne 3 ]]; then
    tail -n 40 "$evidence_dir/verify-v1-18.txt" >&2
    printf 'The V1-18 gate failed (exit %s).\n' "$chain_exit" >&2
    exit 1
  fi
fi

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-16 changes v0 sources:\n%s\n' "$v0_changes" >&2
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
  phase: 'V1-16', verification: 'offline', specs: ['doctor@v3', 'guidance@v2', 'operator-interface@v4'], contractCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  executables: {aibox: {reproducible: true, builds: 2, digest: digest('aibox')}},
  demo: {command: 'aibox doctor --context local --project examples/doctor-fault --format json', exit: 2, findings: demo.data.findings.length,
    complete: demo.data.complete, result: 'doctor-demo.json', resultDigest: digest('doctor-demo.json')},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed'},
  acceptance: {runner: 'tests/acceptance/v1-16/run.sh', status: acceptanceStatus},
  chain: {gate: 'scripts/verify-v1-18.sh', status: chainStatus, exit: Number(chainExit)},
  checks: ['FREEZE.sha256 and no change to docs/specs/doctor/v3, docs/specs/guidance/v2 and docs/specs/operator-interface/v4 since their tags', 'gofmt -l',
    'go vet ./... and with the tag drtest', 'go test ./... and with the tag drtest', 'go test -race of the doctor, use case and knowledge packages', 'go mod verify',
    'reproducible builds of aibox', 'the release build holds no test seam and refuses AIBOX_TEST_ names', 'specification, doctor fixture and guidance fixture checks',
    'adaptation install check of the Feature harness', 'embedded knowledge store is current', 'roadmap demo (aibox doctor on examples/doctor-fault)',
    'v1 Hugo build', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-DR-30 to J-DR-33 and J-GD-30 to J-GD-32 (a disposable linux/amd64 host with Docker)',
    ...(acceptanceStatus === 'absent' ? ['the acceptance suite tests/acceptance/v1-16 is absent in this checkout'] : []),
    ...(Number(chainExit) === 3 ? ['offline-tmux journeys of the V1-12 gate (tmux 3.5a is missing in the gate image)'] : [])],
  failed: [], skipped: [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'acceptance'].includes(name)),
};
if (!(pages > 0)) throw new Error('V1-16 offline evidence is incomplete');
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-16 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
if [[ $chain_exit -eq 3 ]]; then
  printf 'BLOCKED: the V1-18 gate reported exit 3 (tmux 3.5a missing in the gate image); its offline-tmux journeys were not run.\n' >&2
  exit 3
fi
