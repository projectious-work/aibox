#!/usr/bin/env bash
# Proves scripts/lib/frozen-spec.sh: identical content passes (old and new tag layout) and a one-byte change,
# an added file and a deleted file each fail.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=lib/frozen-spec.sh
source "$here/lib/frozen-spec.sh"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git init -q . && git config user.email t@t && git config user.name t
mkdir -p spec/x/v1/sub && printf 'a\n' > spec/x/v1/a.md && printf 'b\n' > spec/x/v1/sub/b.md
git add . && git commit -qm old && git tag spec/x/v1                 # tag in the old layout
mkdir -p docs && git mv spec docs/specs && git commit -qm move
git tag spec/x/v1-new                                                # tag in the new layout
fail=0
expect() { # expect <0|nonzero> <label> <command...>
  local want="$1" label="$2"; shift 2
  if "$@" 2>/dev/null; then got=0; else got=1; fi
  if { [[ $want == 0 && $got == 0 ]] || [[ $want != 0 && $got != 0 ]]; }; then printf 'ok   %s\n' "$label"; else printf 'FAIL %s\n' "$label"; fail=1; fi
}
expect 0 "moved, identical (old-layout tag)" frozen_spec_unchanged spec/x/v1 x/v1
expect 0 "identical (new-layout tag)" frozen_spec_unchanged spec/x/v1-new x/v1
printf 'A\n' > docs/specs/x/v1/a.md; git commit -qam byte
expect 1 "one-byte change (old-layout tag)" frozen_spec_unchanged spec/x/v1 x/v1
expect 1 "one-byte change (new-layout tag)" frozen_spec_unchanged spec/x/v1-new x/v1
git reset -q --hard HEAD~1
expect 0 "reverted" frozen_spec_unchanged spec/x/v1 x/v1
printf 'c\n' > docs/specs/x/v1/c.md; git add . && git commit -qm add
expect 1 "added file" frozen_spec_unchanged spec/x/v1 x/v1
git reset -q --hard HEAD~1
git rm -q docs/specs/x/v1/sub/b.md && git commit -qm del
expect 1 "deleted file" frozen_spec_unchanged spec/x/v1 x/v1
expect 1 "unknown version" frozen_spec_unchanged spec/x/v1 x/v9
exit $fail
