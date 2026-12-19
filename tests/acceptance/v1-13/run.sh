#!/usr/bin/env sh
# V1-13 offline acceptance suite (workspace-preview@v1, journeys J-PV-01 to J-PV-23).
#   run.sh --aibox-preview PATH --aibox-tex PATH --aibox-copy PATH --aibox-pdf-server PATH --evidence DIR
#          [--journey ID ...] [--jobs N] [--aibox PATH ... (J-PV-23)] [--vim PATH] [--lua PATH] [--strace PATH] [--list]
# Exit 0: every selected journey passed; 1: a journey failed (a missing input fails the journey and is named "missing input: ...");
# 2: usage or infrastructure error. The four executables are built with `-tags pvtest`; `aibox` with `-tags twtest`.
# The journeys need vim and lua5.4 (J-PV-09 to J-PV-11): run in localhost/aibox-docs-build:v113t (README).
set -eu
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: python3 is required" >&2; exit 2; }
exec python3 -I "$suite_dir/runner.py" "$@"
