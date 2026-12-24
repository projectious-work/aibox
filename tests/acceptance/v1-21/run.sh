#!/usr/bin/env sh
# V1-21 offline acceptance suite (trust-boundary@v1 and the V1-21 contract versions).
#   run.sh --aibox PATH --evidence DIR [--harness PATH] [--trtest PATH] [--harness-trtest PATH] [--group NAME] [--case ID] [--list]
# Exit 0: all selected cases passed; 1: a case failed or was skipped; 2: usage or infrastructure error.
set -eu
umask 022  # the product rejects an operator policy below a directory that others can write
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null 2>&1 || { echo "run.sh: missing input: python3 is required" >&2; exit 2; }
exec python3 -I -B "$suite_dir/runner.py" "$@"
