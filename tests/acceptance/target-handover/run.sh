#!/usr/bin/env sh
# Acceptance suite of target-handover@v1 (`aibox target verify`). See README.md.
#   run.sh --aibox BIN --evidence DIR [--allow-skips] [JOURNEY ...]
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I -B "$suite_dir/runner.py" "$@"
