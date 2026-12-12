#!/usr/bin/env sh
# V1-14 offline acceptance suite (audio-bridge@v1, journeys J-AU-01 to J-AU-15).
#   run.sh --aibox PATH [--aibox-audio PATH] [--aibox-audio-test PATH] --evidence DIR [--journey ID ...]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input
# fails the journey and is named); 2: usage or infrastructure error.
# Host journeys J-AU-30 to J-AU-35 and J-AU-37: scripts/verify-v1-14-host.py.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
