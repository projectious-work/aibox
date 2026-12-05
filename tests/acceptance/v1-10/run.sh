#!/usr/bin/env sh
# V1-10 offline acceptance suite (harness-state@v1, journeys J-HS-01 to J-HS-09).
#   run.sh --aibox PATH --harness-test PATH --evidence DIR [--journey ID ...]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input
# fails the journey and is named); 2: usage or infrastructure error.
# See runner.py for the options. Permission steps need root and setpriv (HS-127).
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
