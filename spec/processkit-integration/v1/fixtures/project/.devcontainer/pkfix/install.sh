#!/bin/sh
# pkfix Feature install step (runs at image build as root). It copies files only; it does not run the helper,
# because the project is not mounted at build time. Registration happens in postCreateCommand (pkfix-merge.sh).
set -eu
dest=/usr/local/share/pkfix
harnesses="${HARNESSES:-claude,codex}"
case ",$harnesses," in
  *,cursor,*) echo "pkfix: cursor runs on the host and is not a valid value of harnesses" >&2; exit 1 ;;
esac
mkdir -p "$dest"
cp managed-entries.json empty-entries.json pkfix-merge.sh "$dest/"
chmod 0755 "$dest/pkfix-merge.sh"
printf '%s\n' "$harnesses" > "$dest/harnesses"
