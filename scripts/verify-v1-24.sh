#!/usr/bin/env bash
# Verify V1-24's offline gate (target-handover@v1): the frozen contracts are unchanged, Go format/vet/tests (also -race for the
# packages of the phase), the reproducible static build of aibox, the specification and architecture checks, the embedded
# knowledge store, the documentation (the v1 Hugo build) and the acceptance suite of tests/acceptance/target-handover with its
# own controls.
# It runs in the gate image of tools/docs-build. Two checks of the suite need root (they give a file to another owner): started
# as an ordinary user they are skipped and recorded as skipped. Started as root, the suite runs aibox as the user "tester".
# Prerequisites: those of scripts/verify-v1-21.sh; the freeze tags of the three contracts must be in the checkout.
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/frozen-spec.sh"

[[ $# -eq 0 ]] || { printf 'usage: %s\n' "$0" >&2; exit 2; }
command -v uv >/dev/null || { printf 'uv is required.\n' >&2; exit 2; }
command -v strace >/dev/null || { printf 'strace is required (J-TH-04).\n' >&2; exit 2; }

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-24 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-24-offline.XXXXXX")"
chmod 755 "$evidence_dir"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

for contract in target-handover/v1 operation-core/v3 operator-interface/v7; do
  (cd "docs/specs/$contract" && sha256sum --quiet -c FREEZE.sha256)
  tag="spec/$contract"
  tag_commit="$(git rev-parse -q --verify "$tag^{commit}")" || { printf 'The freeze tag %s is missing in this checkout.\n' "$tag" >&2; exit 1; }
  frozen_spec_unchanged "$tag_commit" "$contract" || exit 1
  if [[ "$contract" == target-handover/v1 ]]; then contract_commit="$tag_commit"; fi
done
python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -E '^error: docs/specs/(target-handover|operation-core/v3|operator-interface/v7)/' <<<"$specs_out"; then
  printf 'check-specs reports errors under the specs of V1-24.\n' >&2; exit 1
fi

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then printf 'gofmt lists files:\n%s\n' "$unformatted" >&2; exit 1; fi
go vet ./...
go test -p 4 -timeout 30m ./...
go test -p 4 -timeout 30m -race ./internal/handover/... ./internal/usecase/... ./internal/output/... ./cmd/aibox
go mod verify

for run in 1 2; do
  CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$evidence_dir/aibox.$run" ./cmd/aibox
done
cmp "$evidence_dir/aibox.1" "$evidence_dir/aibox.2"
mv "$evidence_dir/aibox.1" "$evidence_dir/aibox"
rm -f "$evidence_dir/aibox.2"

node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
python3 scripts/spec/check-architecture.py
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/storegen" ./internal/knowledge/cmd/storegen
"$evidence_dir/storegen" --check internal/knowledge/generated
./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"

# The acceptance suite and its controls (a stand-in for aibox, once right and once for each known defect).
py=(uv run --no-project --with 'pyyaml==6.0.3' --with 'jsonschema==4.23.0' --with 'cryptography==50.0.1' python3)
"${py[@]}" -B -m unittest discover -s tests/acceptance/target-handover/unit > "$evidence_dir/acceptance-controls.txt" 2>&1 \
  || { tail -n 40 "$evidence_dir/acceptance-controls.txt" >&2; exit 1; }
"${py[@]}" -B tests/acceptance/target-handover/runner.py --aibox "$evidence_dir/aibox" --evidence "$evidence_dir/acceptance" --allow-skips \
  > "$evidence_dir/acceptance.txt" || { cat "$evidence_dir/acceptance.txt" >&2; exit 1; }
git diff --check

finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
node - "$evidence_dir" "$candidate_sha" "$started_at" "$finished_at" "$contract_commit" <<'NODE'
const {createHash} = require('node:crypto');
const {readFileSync, writeFileSync} = require('node:fs');
const {join} = require('node:path');
const os = require('node:os');
const [directory, sourceCommit, startedAt, finishedAt, contractCommit] = process.argv.slice(2);
const digest = name => 'sha256:' + createHash('sha256').update(readFileSync(join(directory, name))).digest('hex');
const pages = Number((readFileSync(join(directory, 'hugo-build.txt'), 'utf8').match(/Pages\s*\│?\s*(\d+)/) || [])[1]);
const summary = JSON.parse(readFileSync(join(directory, 'acceptance/summary.json'), 'utf8'));
if (!(pages > 0) || summary.counts.failed !== 0) throw new Error('V1-24 offline evidence is incomplete');
if (summary.binarySha256 !== digest('aibox').slice(7)) throw new Error('the suite ran another binary');
writeFileSync(join(directory, 'evidence.json'), JSON.stringify({
  phase: 'V1-24', verification: 'offline',
  specs: ['target-handover@v1', 'operation-core@v3', 'operator-interface@v7'], contractCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  executables: {aibox: {reproducible: true, builds: 2, digest: digest('aibox')}},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed'},
  acceptance: {runner: 'tests/acceptance/target-handover/run.sh', status: 'ran', counts: summary.counts},
  checks: ['FREEZE.sha256 and no change to the frozen specs of V1-24 since their tags', 'standards check and check-specs', 'gofmt -l', 'go vet ./...',
    'go test ./...', 'go test -race of the handover, use case, output and command packages', 'go mod verify', 'reproducible build of aibox',
    'specification and architecture checks', 'embedded knowledge store is current', 'v1 Hugo build', 'controls of the acceptance suite', 'git diff --check'],
  notRun: ['the environment lifecycle with an engine and without a handover (part of J-TH-05): host journeys of V1-08', 'macOS'],
  failed: [], skipped: summary.counts.skipped ? [`${summary.counts.skipped} check(s) of the acceptance suite that need root`] : [],
}, null, 2) + '\n');
NODE
printf 'V1-24 offline candidate SHA: %s\nEvidence directory: %s\n' "$candidate_sha" "$evidence_dir"
