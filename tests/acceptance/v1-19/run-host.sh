#!/usr/bin/env bash
# V1-19 host and network journeys J-DM-30 to J-DM-33 on a disposable linux/amd64 host:
#   tests/acceptance/v1-19/run-host.sh --output ABS_DIR --confirm-disposable [verify-v1-19-host.py options]
#   tests/acceptance/v1-19/run-host.sh --selftest
# Never publishes to the real gh-pages branch. A Pages deploy to a disposable fork needs --confirm-publish, a fork
# remote that is not the real repository, and runs as dry runs first. See scripts/verify-v1-19-host.py --help.
set -Eeuo pipefail
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(CDPATH= cd -- "$suite_dir/../../.." && pwd -P)
for t in python3 git; do command -v "$t" >/dev/null || { echo "run-host.sh: $t is required" >&2; exit 2; }; done
case " $* " in
  *" --selftest "*) ;;
  *)
    [ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo "run-host.sh: this host is not linux/amd64" >&2; exit 2; }
    command -v node >/dev/null || echo "run-host.sh: note: node is not on PATH (only the offline legacy-client journey needs it)" >&2 ;;
esac
exec python3 -I "$repo/scripts/verify-v1-19-host.py" "$@"
