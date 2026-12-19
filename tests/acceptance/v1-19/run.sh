#!/usr/bin/env sh
# V1-19 offline acceptance suite (docs-matrix@v1, journeys J-DM-01 to J-DM-14).
#   run.sh --docs-matrix PATH --evidence DIR [--aibox PATH] [--journey ID ...] [--lts0-commit SHA] [--gate-image-digest D]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input fails the
# journey and is named: `missing input: <what>`); 2: usage or infrastructure error (also a
# missing --docs-matrix, reported as `missing input`). See runner.py for the options.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: missing input: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
