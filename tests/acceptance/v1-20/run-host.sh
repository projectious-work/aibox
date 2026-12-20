#!/usr/bin/env bash
# V1-20 host journeys J-MG-30 to J-MG-34 (a real v0.35.x release and a real container engine on a disposable linux/amd64 host).
# They are not run by run.sh (state: not_run). This script checks the evidence that a host run wrote:
#   tests/acceptance/v1-20/run-host.sh --evidence-dir DIR     DIR holds J-MG-30.json .. J-MG-34.json (aibox.migration-host-evidence/v1)
#   tests/acceptance/v1-20/run-host.sh --describe             prints what the host run has to do (fixtures/host/*.expected.json)
set -Eeuo pipefail
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null || { echo "run-host.sh: python3 is required" >&2; exit 2; }
case "${1:-}" in
  --evidence-dir) [ -n "${2:-}" ] || { echo "run-host.sh: --evidence-dir needs a directory" >&2; exit 2; }
                  exec python3 -I -B "$suite_dir/runner.py" --host-evidence "$2" ;;
  --describe)     exec python3 -I -B "$suite_dir/runner.py" --list ;;
  *) echo "usage: run-host.sh --evidence-dir DIR | --describe" >&2; exit 2 ;;
esac
