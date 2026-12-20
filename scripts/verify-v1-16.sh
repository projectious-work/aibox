#!/usr/bin/env bash
# Verify the specification of V1-16 (draft): doctor@v1, guidance@v1 and operator-interface@v4.
# The mode-0000 credential case of doctor@v1 needs a non-root user for the binary journeys (uid 65534 via setpriv); see doctor interfaces.json testSeams.
# Standalone runner of the checkers (as the checkers of V1-10 to V1-15). Prerequisites: uv with the pinned package
# jsonschema 4.23.0 (the uv script headers; a warm uv cache for an offline run), node, python3, git.
set -euo pipefail
if [[ $# -ne 0 ]]; then printf 'usage: %s\n' "$0" >&2; exit 2; fi
command -v uv >/dev/null || { printf 'uv is required (jsonschema 4.23.0 comes with the script headers).\n' >&2; exit 2; }
cd "$(git rev-parse --show-toplevel)"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/aibox-v1-16.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
python3 .standards/standards.py check
specs_out="$(python3 .standards/standards.py check-specs --base origin/main 2>&1 || true)"
if grep -E '^error: docs/specs/(doctor|guidance|operator-interface/v4)/' <<<"$specs_out"; then
  printf 'check-specs reports errors under the specs of V1-16.\n' >&2; exit 1
fi
known="$(grep -cE '^error: ' <<<"$specs_out" || true)"
printf 'check-specs: %s error line(s) outside the specs of V1-16 (91 known upstream)\n' "$known"
if [[ "$known" -gt 91 ]]; then printf 'more than the 91 known errors.\n' >&2; exit 1; fi
node scripts/spec/validate.mjs
uv run --script scripts/spec/validate-contracts.py
uv run --script scripts/spec/check-doctor-fixtures.py check
uv run --script scripts/spec/check-guidance-fixtures.py check
uv run --script scripts/spec/check-guidance-fixtures.py emit-live "$tmp/live"
node scripts/spec/check-adaptation-install.mjs "$tmp/live"
