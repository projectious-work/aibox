#!/usr/bin/env bash
# Verify V1-15's offline gate (processkit-integration@v1): the frozen contract is unchanged, Go format/vet/
# tests, the knowledge store of the topic processkit, the real inspect of the two fixture projects, the pkfix
# fixtures and scripts of the contract (goldens of the merge reference model, the Feature, the calls with a
# stub helper, independence from processkit), the documentation recipe and its required statements, the v1
# Hugo build, then the chained V1-10 gate (which chains V1-06 and V1-07) and the V1-09 gate (which chains V1-08). It runs in
# localhost/aibox-docs-build:go1.27.0 as the gate user.
# The V1-15 acceptance suite (tests/acceptance/v1-15/run.sh) runs here and is mandatory; the host journeys
# J-PK-06 and J-PK-07 (linux/amd64 with Docker, scripts/verify-v1-15-host.py) run separately.
set -euo pipefail

if [[ $# -ne 0 ]]; then
  printf 'usage: %s\n' "$0" >&2
  exit 2
fi

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  printf 'V1-15 candidate worktree must be clean before evidence capture.\n' >&2
  exit 2
fi
evidence_dir="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-15-offline.XXXXXX")"
candidate_sha="$(git rev-parse HEAD)"
contract_tag=spec/processkit-integration/v1
fixtures=spec/processkit-integration/v1/fixtures

# The frozen contract is unchanged: its checksum list and the freeze tag.
(cd spec/processkit-integration/v1 && sha256sum --quiet -c FREEZE.sha256)
if [[ -n "$(git diff --name-only "$contract_tag" HEAD -- spec/processkit-integration/v1)" ]]; then
  printf 'spec/processkit-integration/v1 differs from the tag %s.\n' "$contract_tag" >&2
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
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox" ./cmd/aibox
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/aibox-harness" ./cmd/aibox-harness
CGO_ENABLED=0 go build -trimpath -o "$evidence_dir/storegen" ./internal/knowledge/cmd/storegen

# The committed knowledge store is current, and it holds the topic processkit (PK-131).
"$evidence_dir/storegen" --check internal/knowledge/generated
grep -q '"id": "processkit"' internal/knowledge/generated/guide-index.json

# J-PK-02: no product code, option or command for a content product (PK-150), inspect equal with and
# without the Feature (PK-002, PK-152, PK-168), over the CLI and over inspect_workspace.
python3 scripts/spec/check-content-feature-inspect.py "$evidence_dir/aibox" | tee "$evidence_dir/inspect-check.txt"

# J-PK-01, J-PK-03, J-PK-04: the schemas, the goldens of the merge, the calls of pkfix-merge.sh with a stub
# helper, the Feature files, the ledgers, the independence search, the roadmap and the product deltas.
uv run --script scripts/spec/check-processkit-fixtures.py check | tee "$evidence_dir/fixtures-check.txt"
# The pkfix script is shell: it parses, and a call without the helper exits 0 with one line (PK-157).
sh -n "$fixtures/project/.devcontainer/pkfix/pkfix-merge.sh"
sh -n "$fixtures/project/.devcontainer/pkfix/install.sh"
absent="$(mktemp -d)"
absent_line="$(env -i PATH="$absent" PKFIX_HOME="$fixtures/project/.devcontainer/pkfix" \
  /bin/sh "$fixtures/project/.devcontainer/pkfix/pkfix-merge.sh" postcreate 2>&1 >/dev/null)" || {
  printf 'pkfix-merge.sh postcreate without the helper did not exit 0.\n' >&2
  exit 1
}
[[ "$(printf '%s\n' "$absent_line" | wc -l)" -eq 1 && "$absent_line" == pkfix:* ]]
rm -rf "$absent"

node scripts/spec/validate.mjs
node scripts/spec/validate-examples.mjs
uv run --script scripts/spec/validate-contracts.py

./scripts/build-docs.sh --destination "$evidence_dir/hugo" > "$evidence_dir/hugo-build.txt"
python3 scripts/spec/check-content-feature-docs.py "$evidence_dir/hugo"
git diff --check

# The V1-15 acceptance suite is part of the phase and mandatory: a missing suite fails the gate.
if [[ ! -f tests/acceptance/v1-15/run.sh ]]; then
  printf 'tests/acceptance/v1-15/run.sh is missing.\n' >&2
  exit 1
fi
sh tests/acceptance/v1-15/run.sh --aibox "$evidence_dir/aibox" --aibox-harness "$evidence_dir/aibox-harness" --evidence "$evidence_dir/acceptance" \
  > "$evidence_dir/acceptance.txt"

# The earlier phases still pass: V1-10 runs its own gate on this tree (and that gate runs V1-06 and V1-07).
./scripts/verify-v1-10.sh > "$evidence_dir/verify-v1-10.txt"
# This phase changes the knowledge store, the registry test and the V1-09 suite, so the V1-09 gate runs too.
# Its acceptance suite needs a private uid and runs separately (see the dev note).
./scripts/verify-v1-09.sh > "$evidence_dir/verify-v1-09.txt"

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-15 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

printf 'V1-15 offline candidate SHA: %s\n' "$candidate_sha"
printf 'Evidence directory: %s\n' "$evidence_dir"
