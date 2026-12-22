#!/bin/sh
# Registers the entries of owner pkfix through the aibox harness helper.
# Usage: pkfix-merge.sh MODE [--project DIR]
# Modes: postcreate (the Feature's postCreateCommand; a refused merge is reported and never fails the container),
#        register (by hand; passes the exit code on), status (read-only dry run), detach (removes unedited entries).
# The project is DIR, else the working directory (the workspace folder for a lifecycle command).
set -eu
home="${PKFIX_HOME:-/usr/local/share/pkfix}"
mode="${1:-register}"
[ $# -gt 0 ] && shift
project="$PWD"
if [ "${1:-}" = "--project" ] && [ -n "${2:-}" ]; then project="$2"; fi
case "$mode" in
  postcreate|register) source="$home/managed-entries.json"; extra="" ;;
  status)              source="$home/managed-entries.json"; extra="--dry-run" ;;
  detach)              source="$home/empty-entries.json"; extra="" ;;
  *) echo "usage: pkfix-merge.sh postcreate|register|status|detach [--project DIR]" >&2; exit 1 ;;
esac
if ! command -v aibox-harness >/dev/null 2>&1; then
  echo "pkfix: aibox-harness not found; entries are not registered" >&2
  exit 0
fi
rc=0
aibox-harness merge --source "$source" --project "$project" --kind all --format json $extra || rc=$?
if [ "$rc" -ne 0 ] && [ "$mode" = "postcreate" ]; then
  echo "pkfix: aibox-harness merge exited $rc; entries are not registered" >&2
  exit 0
fi
exit "$rc"
