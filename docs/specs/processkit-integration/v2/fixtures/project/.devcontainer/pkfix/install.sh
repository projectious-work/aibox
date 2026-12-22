#!/bin/sh
# pkfix Feature install step (runs at image build as root). It copies files only; it does not run the helper,
# because the project is not mounted at build time. Registration happens in postCreateCommand (pkfix-merge.sh).
set -eu
dest=/usr/local/share/pkfix
mkdir -p "$dest"
cp managed-entries.json empty-entries.json pkfix-merge.sh "$dest/"
chmod 0755 "$dest/pkfix-merge.sh"
