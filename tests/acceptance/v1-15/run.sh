#!/usr/bin/env sh
# V1-15 offline acceptance suite (processkit-integration@v1, journeys J-PK-01 to J-PK-05).
#   run.sh --aibox PATH --aibox-harness PATH --evidence DIR [--journey ID ...]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input fails the
# journey and is named "missing input: ..."); 2: usage or infrastructure error.
# See runner.py for the options.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
