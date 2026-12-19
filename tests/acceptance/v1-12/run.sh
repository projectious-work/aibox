#!/usr/bin/env sh
# V1-12 offline acceptance suite (workspace-theme@v1, journeys J-TH-01 to J-TH-23 of the kinds offline and offline-tmux).
#   run.sh --aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH --aibox-harness PATH
#          --aibox-theme PATH --evidence DIR [--journey ID ...] [--starship PATH] [--powerkit DIR] [--list]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input fails the journey
# and is named "missing input: ..."); 2: usage or infrastructure error.
# The products are built with the tags `twtest thtest`. The offline-tmux journeys J-TH-21 to J-TH-23 need a real tmux 3.5a.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
