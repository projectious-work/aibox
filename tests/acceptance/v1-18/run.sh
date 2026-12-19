#!/usr/bin/env sh
# V1-18 offline acceptance suite (workspace-review@v1, journeys J-RV-01 to J-RV-17 of the kind offline).
#   run.sh --aibox-review PATH --aibox-review-release PATH --repo ROOT --evidence DIR [--journey ID ...] [--jobs N] [--list]
# --aibox-review is built with the tag `rvtest`, --aibox-review-release without it.
# Exit 0: every selected journey passed; 1: a journey failed (a missing input fails the journey and is named "missing input: ...");
# 2: usage or infrastructure error. Every journey runs under a time limit (ACCEPTANCE_JOURNEY_TIMEOUT, default 900 s).
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
