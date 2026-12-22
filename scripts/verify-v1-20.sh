#!/usr/bin/env bash
# Verify V1-20's offline gate (v0-migration@v1, operator-interface@v5 and guidance@v3): the frozen contracts are unchanged, Go
# format/vet/tests (also -race and with the tag mgtest), the reproducible static builds of the executable (the release build and
# the seam build), the refusal of the seam variables by the release build, the specification, migration, guidance and architecture
# checks, the embedded knowledge store, the roadmap demo (preview, apply and rollback of a v0 project), the documentation (the v1
# Hugo build), the acceptance suite of tests/acceptance/v1-20, then the V1-16 gate unless --no-chain is given. A missing
# freeze tag and a missing suite fail the gate.
# It runs in localhost/aibox-docs-build:go1.27.0 as the gate user.
#
# The V1-20 acceptance suite is called as
#   tests/acceptance/v1-20/run.sh --aibox BIN --aibox-mgtest BIN_MGTEST --evidence DIR
# where BIN is the release build and BIN_MGTEST is the build with the tag mgtest (the seams of v0-migration@v1 testSeams).
# The host journeys J-MG-30 to J-MG-34 run separately on a disposable linux/amd64 host.
# Prerequisites: uv with the pinned package jsonschema 4.23.0 (the uv script headers; a warm uv cache for an offline run),
# node, python3, git. In a fresh worktree run `python3 .standards/standards.py sync` first: without the generated views
# `standards.py check` fails. The freeze tags of the four contracts must be in the checkout (git fetch --tags).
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
  printf 'V1-20 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-20-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-20.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT

# The frozen contracts are unchanged: their checksum lists and their freeze tags.
for contract in operation-core/v1 v0-migration/v1 operator-interface/v5 guidance/v3; do
  (cd "docs/specs/$contract" && sha256sum --quiet -c FREEZE.sha256)
  tag="spec/${contract%/*}/${contract#*/}"
  tag_commit="$(git rev-parse -q --verify "$tag^{commit}")" || { printf 'The freeze tag %s is missing in this checkout.\n' "$tag" >&2; exit 1; }
  frozen_spec_unchanged "$tag_commit" "$contract" || exit 1
  if [[ "$contract" == v0-migration/v1 ]]; then contract_commit="$tag_commit"; fi
done

python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -E '^error: docs/specs/(operation-core|v0-migration|operator-interface/v5|guidance/v3)/' <<<"$specs_out"; then
  printf 'check-specs reports errors under the specs of V1-20.\n' >&2; exit 1
fi
known="$(grep -cE '^error: ' <<<"$specs_out" || true)"
printf 'check-specs: %s error line(s) outside the specs of V1-20 (91 known)\n' "$known"
if [[ "$known" -ne 91 ]]; then
  printf 'check-specs does not report exactly the 91 known errors; fix the new one, or lower the number where one is gone.\n' >&2; exit 1
fi

unformatted="$(gofmt -l cmd internal)"
if [[ -n "$unformatted" ]]; then
  printf 'gofmt lists files:\n%s\n' "$unformatted" >&2
  exit 1
fi
go vet ./...
go vet -tags mgtest ./...
go test -p 4 ./...
go test -p 4 -tags mgtest ./internal/migrate/... ./internal/mcpserver/... ./internal/settings/... ./cmd/aibox/...
go test -p 4 -race ./internal/migrate/... ./internal/mcpserver/... ./internal/knowledge/...
go mod verify

# The executable: the release build twice (reproducible) and the build with the seams of v0-migration@v1 testSeams.
for run in 1 2; do
  CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w -buildid=" -o "$evidence_dir/aibox.$run" ./cmd/aibox
done
cmp "$evidence_dir/aibox.1" "$evidence_dir/aibox.2"
mv "$evidence_dir/aibox.1" "$evidence_dir/aibox"
rm -f "$evidence_dir/aibox.2"
seam_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-20-bin.XXXXXX")"
chmod 755 "$seam_dir"
CGO_ENABLED=0 go build -trimpath -tags mgtest -o "$seam_dir/aibox" ./cmd/aibox
# The supported target is linux/amd64: build and vet it also where the gate runs on another architecture.
GOOS=linux GOARCH=amd64 go build ./...
GOOS=linux GOARCH=amd64 go vet ./...
# The release build refuses the seam variables of testSeams as unknown names (MG-141). Their names are in the binary as the
# text of the embedded contract, so the check is one of behaviour.
refusal_home="$(mktemp -d)"
for name in STATE_ROOT CLOCK CRASH_AFTER TORN IO_ERROR ENDPOINT CREATE FREE_BYTES LOCK_HELD KINDS OWNERS SIZES UNREADABLE; do
  set +e
  env -i HOME="$refusal_home" PATH="$PATH" "AIBOX_TEST_$name=1" "$evidence_dir/aibox" migrate preview --project examples/minimal --format json --log-level off \
    > "$evidence_dir/refusal.json" 2> "$evidence_dir/refusal.stderr"
  refusal_exit=$?
  set -e
  if [[ $refusal_exit -ne 2 ]] || ! grep -q "AIBOX_TEST_$name is not a known environment name" "$evidence_dir/refusal.json" "$evidence_dir/refusal.stderr"; then
    printf 'The release build did not refuse AIBOX_TEST_%s (exit %s).\n' "$name" "$refusal_exit" >&2
    exit 1
  fi
done

# Contracts, schemas, fixtures and the architecture rules.
node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
uv run --script scripts/spec/check-v0-migration-fixtures.py
uv run --script scripts/spec/check-guidance-fixtures.py check
python3 scripts/spec/check-architecture.py

# The embedded knowledge store is current: generated from the guide pages, the templates and the schemas.
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/storegen" ./internal/knowledge/cmd/storegen
"$evidence_dir/storegen" --check internal/knowledge/generated

# Roadmap demo (V1-20): preview, apply and rollback of a minimal v0 project in a clean home. The engine identity comes from
# the seam build, because the gate has no container engine.
demo="$(mktemp -d)"
mkdir -p "$demo/home" "$demo/project"
python3 -I - internal/migrate/testdata/projects.json "$demo/project" <<'PY'
import json, os, sys
for rel, text in json.load(open(sys.argv[1]))["c01-minimal"]["files"].items():
    path = os.path.join(sys.argv[2], rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(text)
PY
cp -a "$demo/project" "$demo/original"
migrate() { env -i HOME="$demo/home" PATH="$PATH" AIBOX_TEST_ENDPOINT=sha256:demo "$seam_dir/aibox" migrate "$@" --project "$demo/project" --format json --log-level off; }
migrate preview > "$evidence_dir/demo-preview.json"
read -r plan_id digest < <(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["data"]["planId"], d["inputDigest"])' "$evidence_dir/demo-preview.json")
migrate apply --plan-id "$plan_id" --digest "$digest" --yes > "$evidence_dir/demo-apply.json"
[[ -f "$demo/project/.devcontainer/devcontainer.json" ]] || { printf 'The demo wrote no definition.\n' >&2; exit 1; }
migrate rollback --plan-id "$plan_id" --digest "$digest" --yes > "$evidence_dir/demo-rollback.json"
diff -r "$demo/original" "$demo/project"
rm -rf "$demo"

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
git diff --check

# The V1-20 acceptance suite (tests/acceptance/v1-20).
[[ -x tests/acceptance/v1-20/run.sh ]] || { printf 'The acceptance suite tests/acceptance/v1-20/run.sh is missing.\n' >&2; exit 1; }
acceptance_status=ran
tests/acceptance/v1-20/run.sh --aibox "$evidence_dir/aibox" --aibox-mgtest "$seam_dir/aibox" \
  --evidence "$evidence_dir/acceptance" > "$evidence_dir/acceptance.txt"
rm -rf "$seam_dir"

# The earlier phases still pass: V1-16 chains V1-18, V1-12, V1-10, V1-06 and V1-07 (and exits 3 where tmux 3.5a is missing in the image).
chain_status=skipped
chain_exit=0
if [[ $skip_chain -eq 0 ]]; then
  chain_status=ran
  set +e
  ./scripts/verify-v1-16.sh > "$evidence_dir/verify-v1-16.txt" 2>&1
  chain_exit=$?
  set -e
  if [[ $chain_exit -ne 0 && $chain_exit -ne 3 ]]; then
    tail -n 40 "$evidence_dir/verify-v1-16.txt" >&2
    printf 'The V1-16 gate failed (exit %s).\n' "$chain_exit" >&2
    exit 1
  fi
fi

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-20 changes v0 sources:\n%s\n' "$v0_changes" >&2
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
const demo = name => JSON.parse(text(name));
const evidence = {
  phase: 'V1-20', verification: 'offline', specs: ['v0-migration@v1', 'operator-interface@v5', 'guidance@v3'], contractCommit,
  sourceCommit, startedAt, finishedAt, actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  executables: {aibox: {reproducible: true, builds: 2, digest: digest('aibox')}},
  demo: {project: 'internal/migrate/testdata c01-minimal', build: 'tag mgtest (fake engine identity)',
    steps: ['preview', 'apply', 'rollback'].map(step => ({step, outcome: demo(`demo-${step}.json`).outcome, resultDigest: digest(`demo-${step}.json`)}))},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed'},
  acceptance: {runner: 'tests/acceptance/v1-20/run.sh', status: acceptanceStatus},
  chain: {gate: 'scripts/verify-v1-16.sh', status: chainStatus, exit: Number(chainExit)},
  checks: ['FREEZE.sha256 and no change to the frozen specs of V1-20 since their tags', 'standards check and check-specs', 'gofmt -l',
    'go vet ./... and with the tag mgtest', 'go test ./... and with the tag mgtest', 'go test -race of the migration, MCP and knowledge packages', 'go mod verify',
    'reproducible builds of aibox', 'linux/amd64 build and vet', 'the release build refuses the migration seam variables', 'specification, migration fixture, guidance fixture and architecture checks',
    'embedded knowledge store is current', 'roadmap demo (preview, apply, rollback)', 'v1 Hugo build', 'git diff --check', 'no v0 source change'],
  notRun: ['host journeys J-MG-30 to J-MG-34 (a disposable linux/amd64 host with Docker)',
    ...(chainStatus === 'skipped' ? ['the V1-16 gate (--no-chain)'] : []),
    ...(Number(chainExit) === 3 ? ['offline-tmux journeys of the V1-12 gate (tmux 3.5a is missing in the gate image)'] : [])],
  failed: [], skipped: [],
  artifacts: readdirSync(directory).filter(name => !['evidence.json', 'hugo', 'acceptance'].includes(name)),
};
if (!(pages > 0)) throw new Error('V1-20 offline evidence is incomplete');
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-20 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
if [[ $chain_exit -eq 3 ]]; then
  printf 'BLOCKED: the V1-16 gate reported exit 3 (tmux 3.5a missing in the gate image); its offline-tmux journeys were not run.\n' >&2
  exit 3
fi
