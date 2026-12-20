#!/usr/bin/env sh
# V1-17 offline acceptance suite (harness-sidebar@v2, journeys J-SB-01 to J-SB-17: offline and offline-tmux).
#   run.sh --aibox-sidebar BIN --aibox-sidebar-release BIN --aibox BIN --aibox-tmux BIN --aibox-agent-signal BIN --repo ROOT --evidence DIR
#          [--journey ID ...] [--jobs N] [--tmux PATH] [--uv PATH] [--go PATH] [--strace PATH] [--allow-exec NAME ...] [--work-dir DIR] [--keep] [--list]
# --aibox-sidebar is the build with the tag `sbtest`; --aibox-sidebar-release is the release build (J-SB-08, J-SB-09).
# A journey whose binary is not given fails with "missing input" and is never counted as passed.
# Exit 0: every selected journey passed; 1: a journey failed; 2: usage error, unknown journey, no journey selected or infrastructure error.
# The host journeys J-SB-18 to J-SB-20 run with scripts/verify-v1-17-host.py and are reported as not_run here.
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
