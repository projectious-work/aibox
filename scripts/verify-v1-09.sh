#!/usr/bin/env bash
# Verify V1-09's offline gate (operator-interface@v3): the frozen contract is unchanged (checksum list and
# freeze tag), Go format/vet/tests (also with -race), the static build, a black-box smoke of the built binary
# that needs no container engine and no project (the default `mcp serve` context is knowledge: it answers
# initialize and reads aibox://product/v1 over standard input and output, and `aibox help` lists logs), the
# specification, schema and fixture checks (no error for a path under spec/operator-interface/), the lifecycle
# documentation check and the v1 Hugo build, then the V1-08 gate (which runs V1-06 and V1-07). It runs in
# localhost/aibox-docs-build:go1.27.0.
# The V1-09 acceptance suite (tests/acceptance/v1-09, offline journeys J-OI-01..J-OI-27 with fake executables
# and a raw JSON-RPC client) and the host journeys (linux/amd64 with Docker and two real clients that a human
# starts: tests/acceptance/v1-09/run-host.sh, scripts/verify-v1-09-host.py) run separately and are not part of
# this gate. Pass the acceptance run's summary.json with --acceptance-summary to record its counts; the summary
# must name the binary and the commit this gate built.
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
  printf 'V1-09 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-09-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
contract_tag=spec/operator-interface/v3

# The frozen contract is unchanged: its checksum list and the freeze tag.
(cd spec/operator-interface/v3 && sha256sum --quiet -c FREEZE.sha256)
contract_commit="$(git rev-parse "$contract_tag^{commit}")"
if [[ -n "$(git diff --name-only "$contract_tag" HEAD -- spec/operator-interface/v3)" ]]; then
  printf 'spec/operator-interface/v3 differs from the tag %s.\n' "$contract_tag" >&2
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
# The test seams exist only under the build tag aibox_testseams: the acceptance suite gets that binary as
# --aibox-seams for exactly the steps that need a seam, and the shipped binary above as --aibox for all others.
# V1-11 (R-V2-TW1): the terminal-workspace seams of J-OI-37 (the marker root) are read in a build with the tag twtest as well.
CGO_ENABLED=0 go build -trimpath -tags aibox_testseams,twtest -o "$evidence_dir/aibox-testseams" ./cmd/aibox
printf 'acceptance: tests/acceptance/v1-09/run.sh --aibox %s --aibox-seams %s --evidence <dir>\n' "$evidence_dir/aibox" "$evidence_dir/aibox-testseams"
GOOS=darwin GOARCH=arm64 go build -trimpath -o "$evidence_dir/aibox-darwin-arm64" ./cmd/aibox

# Black-box smoke without an engine and without a project (OI-002, OI-050, OI-170, OI-172, OI-212):
# `mcp serve` with no --context is the knowledge context; it answers initialize for 2025-11-25 with the
# server name aibox and the capabilities tools and resources, and reads the product resource; help lists logs.
smoke_home="$(mktemp -d)"
help_text="$(env -i HOME="$smoke_home" PATH="$PATH" "$evidence_dir/aibox" help)"
for command in logs "mcp serve" "operation status" status inspect; do
  grep -q "aibox $command" <<< "$help_text" || { printf 'aibox help does not list %s.\n' "$command" >&2; exit 1; }
done
env -i HOME="$smoke_home" PATH="$PATH" python3 -I - "$evidence_dir/aibox" "$evidence_dir/smoke-mcp-knowledge.json" <<'PY'
import json, subprocess, sys, threading
aibox, out = sys.argv[1:3]
p = subprocess.Popen([aibox, "mcp", "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
timer = threading.Timer(60, p.kill); timer.start()
def send(m): p.stdin.write((json.dumps(m) + "\n").encode()); p.stdin.flush()
def reply(i):
    for line in p.stdout:
        m = json.loads(line)
        if m.get("id") == i:
            return m
    raise SystemExit("the server closed standard output before answering %r" % i)
send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "gate-smoke", "version": "1"}}})
init = reply(1)["result"]
send({"jsonrpc": "2.0", "method": "notifications/initialized"})
send({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "aibox://product/v1"}})
prod = json.loads(reply(2)["result"]["contents"][0]["text"])
p.stdin.close(); code = p.wait(); timer.cancel()
bad = []
if init.get("protocolVersion") != "2025-11-25": bad.append("protocolVersion")
if init.get("serverInfo", {}).get("name") != "aibox": bad.append("serverInfo.name")
if init.get("capabilities") != {"tools": {}, "resources": {}}: bad.append("capabilities")
if prod.get("context") != "knowledge": bad.append("product.context is not knowledge")
if sorted(prod.get("tools", [])) != ["get_guide", "get_template"]: bad.append("product.tools")
if code != 0: bad.append("exit code %r after end of input" % code)
json.dump({"initialize": {"protocolVersion": init.get("protocolVersion"), "serverName": init.get("serverInfo", {}).get("name"),
           "capabilities": init.get("capabilities")}, "product": {"context": prod.get("context"), "tools": prod.get("tools"),
           "productVersion": prod.get("productVersion")}, "exit": code, "problems": bad}, open(out, "w"), indent=2)
if bad:
    raise SystemExit("smoke of mcp serve (knowledge) failed: " + ", ".join(bad))
PY
rm -r "$smoke_home"

node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
node scripts/spec/validate-credential-recipes.mjs
uv run --script scripts/spec/validate-contracts.py
node scripts/spec/render-devcontainer-examples.mjs --check
# check-specs reports 91 upstream errors in environment-lifecycle/v2 and harness-state/v2 (overview.md, "Known upstream
# defects"); this version must add none (J-OI-01): fail on any line that names a path of this specification.
python3 .standards/standards.py check-specs --base origin/main > "$evidence_dir/check-specs.txt" 2>&1 || true
if grep -q 'spec/operator-interface' "$evidence_dir/check-specs.txt"; then
  printf 'check-specs reports an error for spec/operator-interface:\n' >&2
  grep 'spec/operator-interface' "$evidence_dir/check-specs.txt" >&2
  exit 1
fi

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
node scripts/spec/check-lifecycle-docs.mjs "$evidence_dir/hugo" > "$evidence_dir/lifecycle-docs.txt"
git diff --check

# The earlier phases still pass: the V1-08 gate runs V1-06 and V1-07 on this tree.
./scripts/verify-v1-08.sh > "$evidence_dir/verify-v1-08.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-09 changes v0 sources:\n%s\n' "$v0_changes" >&2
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
const smoke = JSON.parse(text('smoke-mcp-knowledge.json'));
function acceptance() {
  const base = {runner: 'tests/acceptance/v1-09/run.sh'};
  if (!acceptancePath) return {...base, status: 'separate', recorded: false};
  const raw = readFileSync(acceptancePath);
  const run = JSON.parse(raw);
  const binary = digest('aibox').replace(/^sha256:/, '');
  if (run.aiboxSha256 !== binary) throw new Error(`acceptance run used aibox ${run.aiboxSha256}, the gate built ${binary}`);
  const seamsBinary = digest('aibox-testseams').replace(/^sha256:/, '');
  if (run.aiboxSeamsSha256 !== seamsBinary) throw new Error(`acceptance run used aibox-seams ${run.aiboxSeamsSha256}, the gate built ${seamsBinary}`);
  if (run.commit !== sourceCommit) throw new Error(`acceptance run is of commit ${run.commit}, the gate of ${sourceCommit}`);
  if (run.spec !== 'operator-interface@v3') throw new Error(`acceptance run is of ${run.spec}`);
  const counts = run.counts || {};
  if (run.infrastructureError || counts.failed !== 0 || counts.not_run !== 0 || !(counts.passed > 0)) {
    throw new Error('acceptance run did not pass: ' + JSON.stringify({counts, infrastructureError: run.infrastructureError}));
  }
  return {...base, status: 'passed', recorded: true, spec: run.spec, startedAt: run.started, finishedAt: run.finished,
    aiboxSha256: run.aiboxSha256, aiboxSeamsSha256: run.aiboxSeamsSha256, counts, summaryDigest: 'sha256:' + createHash('sha256').update(raw).digest('hex')};
}
const evidence = {
  phase: 'V1-09', verification: 'offline', spec: 'operator-interface@v3', contractCommit, sourceCommit, startedAt, finishedAt,
  actor: process.env.AIBOX_VERIFY_ACTOR || 'local-verifier',
  host: {platform: process.platform, arch: process.arch, kernel: os.release()},
  go: {nativeTarget: `${process.platform}/${process.arch}`, binary: 'aibox', static: true, binaryDigest: digest('aibox'),
    testSeamsBinary: 'aibox-testseams', testSeamsBuildTag: 'aibox_testseams,twtest', testSeamsBinaryDigest: digest('aibox-testseams'),
    darwinArm64Binary: 'aibox-darwin-arm64', darwinArm64Digest: digest('aibox-darwin-arm64')},
  smoke: {command: 'aibox mcp serve (no --context): initialize 2025-11-25, resources/read aibox://product/v1', exit: smoke.exit,
    result: 'smoke-mcp-knowledge.json', resultDigest: digest('smoke-mcp-knowledge.json'),
    protocolVersion: smoke.initialize.protocolVersion, context: smoke.product.context},
  documentation: {command: './scripts/build-docs.sh', pages, result: 'passed', check: 'scripts/spec/check-lifecycle-docs.mjs'},
  v0: {current: true, check: `no change under cli/ or images/ since ${v1Base}`},
  checks: ['FREEZE.sha256 and no change to spec/operator-interface/v3 since its tag', 'gofmt -l', 'go vet ./...',
    'go test ./...', 'go test -race ./...', 'go mod verify', 'static Linux build and macOS arm64 cross build',
    'default mcp serve context knowledge: initialize and product resource through the binary; help lists logs',
    'specification, schema and fixture checks', 'check-specs reports no error under spec/operator-interface',
    'Draft 2020-12 fixtures', 'example checks', 'v1 Hugo build and lifecycle documentation check',
    'V1-08 gate (with V1-06 and V1-07)', 'git diff --check', 'no v0 source change'],
  notRun: ['offline journeys J-OI-01..J-OI-27 (tests/acceptance/v1-09, separate track; J-OI-25 runs the interface documentation checks)',
    'host journeys J-OI-30..J-OI-36 (linux/amd64 with Docker and two real clients; scripts/verify-v1-09-host.py)'],
  containerAcceptance: acceptance(),
  artifacts: readdirSync(directory).filter(name => name !== 'evidence.json' && name !== 'hugo'),
  failed: [], skipped: [],
};
if (!(pages > 0) || smoke.problems.length || smoke.exit !== 0 || smoke.product.context !== 'knowledge') {
  throw new Error('V1-09 offline evidence is incomplete: ' + JSON.stringify(evidence.smoke));
}
writeFileSync(join(directory, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
NODE

printf 'V1-09 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
