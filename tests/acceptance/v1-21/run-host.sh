#!/usr/bin/env bash
# V1-21 host journeys J-TR-12 (with the engine checks of J-LC-53) and J-TR-16. Not run by run.sh.
#   run-host.sh --confirm-disposable --aibox PATH --devcontainer PATH --repository OWNER/NAME --evidence DIR
# Only on a disposable linux/amd64 Docker host, as an ordinary user. It removes only what it created.
set -Eeuo pipefail
umask 077
suite_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
command -v python3 >/dev/null || { echo "run-host.sh: python3 is required" >&2; exit 2; }
exec python3 -I -B "$suite_dir/host.py" "$@"
