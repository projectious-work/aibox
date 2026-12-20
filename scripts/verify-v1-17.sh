#!/usr/bin/env bash
# Verify V1-17 (harness-sidebar@v1). In the specification phase this gate runs the contract checks of the draft; the
# implementation phase adds, in this order, the frozen-contract tag comparison, gofmt/vet/tests, the reproducible
# build of ./cmd/aibox-sidebar, the Feature static checks (J-SB-08), the offline and offline-tmux journeys
# (J-SB-02 to J-SB-10, J-SB-12 to J-SB-17), the v1 Hugo build (J-SB-11) and the chained V1-10 gate, following
# scripts/verify-v1-15.sh. The host journeys J-SB-18 to J-SB-20 run separately on a disposable host.
set -euo pipefail

if [[ $# -ne 0 ]]; then
  printf 'usage: %s\n' "$0" >&2
  exit 2
fi

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
spec=docs/specs/harness-sidebar/v1

# The frozen contracts that this version builds on are unchanged: their checksum lists.
for dir in docs/specs/terminal-workspace/v3 docs/specs/harness-state/v2 docs/specs/workspace-customization/v1 docs/specs/operator-interface/v4 docs/specs/workspace-theme/v1 docs/specs/guidance/v1 docs/specs/doctor/v1; do
  (cd "$dir" && sha256sum --quiet -c FREEZE.sha256)
done

# The draft stays a draft until the owner freezes it.
if [[ -e "$spec/FREEZE.sha256" ]] && ! git rev-parse -q --verify "refs/tags/spec/harness-sidebar/v1" >/dev/null; then
  printf '%s has FREEZE.sha256 but the tag spec/harness-sidebar/v1 is missing.\n' "$spec" >&2
  exit 1
fi

# J-SB-01: the checker of this contract (schemas, fixtures, goldens, traceability, v0 blobs, frozen agreement).
uv run --script scripts/spec/check-sidebar-fixtures.py

python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -q "docs/specs/harness-sidebar/" <<<"$specs_out"; then
  printf 'check-specs reports errors under docs/specs/harness-sidebar/:\n%s\n' "$(grep "docs/specs/harness-sidebar/" <<<"$specs_out")" >&2
  exit 1
fi
node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
git diff --check

# v0 stays the current line: this branch changes no v0 source.
v1_base="$(git merge-base HEAD origin/main)"
v0_changes="$(git diff --name-only "$v1_base" HEAD -- cli images)"
if [[ -n "$v0_changes" ]]; then
  printf 'V1-17 changes v0 sources:\n%s\n' "$v0_changes" >&2
  exit 1
fi

printf 'V1-17 specification gate passed at %s\n' "$(git rev-parse HEAD)"
