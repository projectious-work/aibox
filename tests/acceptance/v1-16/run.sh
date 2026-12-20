#!/usr/bin/env sh
# V1-16 offline acceptance suite (doctor@v3, guidance@v2 and the changed journeys of operator-interface@v4).
#   run.sh --aibox BIN --aibox-seams BIN --repo ROOT --evidence DIR [--journey ID ...] [--jobs N] [--list]
# --aibox: release build; --aibox-seams: build with the tag drtest. Exit 0: all selected journeys passed; 1: a journey failed (a missing
# input fails the journey and is named "missing input: ..."); 2: usage or infrastructure error, unknown journey, nothing selected.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
