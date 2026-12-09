#!/bin/bash
# Run on the Mac, in a SECOND terminal, while the V1-09 OrbStack host run waits at J-OI-32 (codex) or J-OI-33 (claude):
#
#   tests/acceptance/v1-09/client-in-vm.sh codex|claude [--interactive]
#
# It finds the running aibox-v1-09-amd64-* machine and runs tests/acceptance/v1-09/host-client.sh inside it, with
# this terminal attached (for the client's login).
set -euo pipefail
name="${1:-}"
case "$name" in codex|claude) ;; *) echo "usage: $0 codex|claude [--interactive]" >&2; exit 2 ;; esac
machine=$(orb list 2>/dev/null | awk '{print $1}' | grep '^aibox-v1-09-amd64-' | tail -1 || true)
[ -n "$machine" ] || { echo "client-in-vm: no running aibox-v1-09-amd64-* OrbStack machine (is the host run waiting at the client step?)" >&2; exit 1; }
echo "== machine: $machine"
exec orb -m "$machine" bash -lc "cd \"\$HOME/aibox\" && tests/acceptance/v1-09/host-client.sh $*"
