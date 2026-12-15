#!/usr/bin/env sh
# V1-11 offline acceptance suite (terminal-workspace@v1 and operator-interface@v2, journeys J-TW-01 to J-TW-23).
#   run.sh --aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH --aibox-harness PATH
#          --evidence DIR [--journey ID ...] [--list]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input fails the
# journey or the run and is named "missing input: ..."); 2: usage or infrastructure error.
# The offline-tmux journeys J-TW-13 to J-TW-15 need a real tmux 3.5a on PATH (or --tmux).
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
