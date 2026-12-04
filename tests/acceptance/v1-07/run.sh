#!/usr/bin/env sh
# V1-07 offline acceptance suite (credential-transfer@v1), journeys J-CT-01 to J-CT-06.
#   run.sh --aibox PATH --evidence DIR [--journey ID ...] [--site DIR]
# Exit 0: every selected journey passed; 1: a journey failed or was not run;
# 2: usage or infrastructure error. The host journeys (J-CT-10 and later) run through
# scripts/verify-v1-07-host.py. See README.md.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
