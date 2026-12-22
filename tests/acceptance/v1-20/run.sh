#!/usr/bin/env sh
# V1-20 acceptance suite (v0-migration@v1): journeys J-MG-01 to J-MG-29 against the aibox binary (and the seam build).
#   run.sh --aibox PATH --aibox-mgtest PATH --evidence DIR [--journey ID ...] [--stride N] [--run-pending] [--list] [--coverage]
# Exit 0: no journey failed; 1: a journey failed (a missing input fails the journey and is named: `missing input: <what>`);
# 2: usage or infrastructure error. Pending journeys (none now) and host journeys are reported, never counted as passed.
set -eu
umask 022  # the product rejects an operator policy below a directory that others can write
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: missing input: python3 is required" >&2; exit 2; }
exec python3 -I -B "$suite_dir/runner.py" "$@"
