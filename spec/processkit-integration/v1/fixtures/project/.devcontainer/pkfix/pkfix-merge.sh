#!/bin/sh
# Registers the entries of owner pkfix through the aibox harness helper. Modes: register (postCreateCommand), status (read-only), detach.
set -eu
home="${PKFIX_HOME:-/usr/local/share/pkfix}"
case "${1:-register}" in
  register) source="$home/managed-entries.json"; extra="" ;;
  status)   source="$home/managed-entries.json"; extra="--dry-run" ;;
  detach)   source="$home/empty-entries.json"; extra="" ;;
  *) echo "usage: pkfix-merge.sh [register|status|detach]" >&2; exit 1 ;;
esac
if ! command -v aibox-harness >/dev/null 2>&1; then
  echo "pkfix: aibox-harness not found; entries are not registered" >&2
  exit 0
fi
harnesses=$(cat "$home/harnesses" 2>/dev/null || true)
if [ -z "$harnesses" ]; then
  echo "pkfix: no harness selected; nothing to register" >&2
  exit 0
fi
set -- merge --source "$source" --project "$PWD"
old_ifs=$IFS
IFS=,
for h in $harnesses; do
  case "$h" in cursor) echo "pkfix: cursor is refused" >&2; exit 2 ;; esac
  set -- "$@" --harness "$h"
done
IFS=$old_ifs
set -- "$@" --kind all --format json
exec aibox-harness "$@" $extra
