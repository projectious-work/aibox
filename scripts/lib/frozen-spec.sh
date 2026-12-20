#!/usr/bin/env bash
# Shared check that a frozen specification version is unchanged since its tag or contract commit.
#
# A tag `spec/<slug>/vN` keeps the name it was made with. The tree it points to stores the version
# directory at `spec/<slug>/vN` (tags made before the move to docs/specs, MIG-002/MIG-003; standards-v3-paths: keep) or at
# `docs/specs/<slug>/vN` (later tags). The check therefore compares the CONTENT of the version
# directory in the tag (wherever it was stored) with `docs/specs/<slug>/vN` in HEAD, by tree hash:
# a changed byte, an added file and a deleted file all change the hash.
#
#   source scripts/lib/frozen-spec.sh
#   frozen_spec_unchanged <tag-or-commit> <slug>/vN [<head-ref>]   # 0 = identical; names the differences otherwise
#   frozen_spec_tree <ref> <slug>/vN                               # tree hash of the version directory in <ref>

frozen_spec_tree() {
  local ref="$1" sv="$2" base tree
  for base in docs/specs spec; do
    if tree="$(git rev-parse -q --verify "${ref}:${base}/${sv}" 2>/dev/null)"; then
      printf '%s\n' "$tree"
      return 0
    fi
  done
  return 1
}

frozen_spec_unchanged() {
  local ref="$1" sv="$2" head="${3:-HEAD}" old new
  if ! old="$(frozen_spec_tree "$ref" "$sv")"; then
    printf 'frozen-spec: %s has no version directory %s (tried docs/specs/ and spec/).\n' "$ref" "$sv" >&2
    return 2
  fi
  if ! new="$(git rev-parse -q --verify "${head}:docs/specs/${sv}" 2>/dev/null)"; then
    printf 'frozen-spec: %s has no docs/specs/%s.\n' "$head" "$sv" >&2
    return 2
  fi
  if [[ "$old" != "$new" ]]; then
    printf 'frozen-spec: docs/specs/%s differs from %s:\n' "$sv" "$ref" >&2
    git diff --name-status "$old" "$new" >&2
    return 1
  fi
}
