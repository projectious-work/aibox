#!/bin/sh
# workspace/theme: the theme Feature of workspace-theme@v1 (TH-100 to TH-104).
#
# Installs, as root at image build and never at run time:
#   starship                a pinned release archive, verified against pins.json
#   aibox-theme             built from this repository; the package holds bin/aibox-theme-linux-<arch>
#                           and a SHA256SUMS file over every file it ships
#   /etc/profile.d/aibox-theme.sh, the shell init /usr/local/share/aibox/<version>/theme/init.sh, one marked
#   block of /etc/bash.bashrc and the marker /usr/local/share/aibox/theme/feature.json.
# It needs no other Feature to install; refresh renders the theme part only where workspace/terminal is
# installed too (terminal-workspace TW-281). It declares no lifecycle hook and runs no command at container start.
#
# Order: guards (root, os-release, architecture), SHA256SUMS of the package, pins.json (an entry that is not
# verified fails the build with AIBOX_FEATURE_VERIFICATION_FAILED before any change), download and verification,
# then the changes.
#
# Test seam: where AIBOX_FEATURE_ROOT names a test root (AF_ROOT is not empty), AIBOX_THEME_PINS_FILE may name the
# pins file to read in place of the packaged one. A real build (AF_ROOT empty) reads only the packaged pins.json.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

version=$AF_VERSION

# 1. The package: every file of SHA256SUMS exists and matches; the executable of this architecture is covered.
sums="$feature_dir/SHA256SUMS"
[ -f "$sums" ] || af_fail VERIFICATION_FAILED "file=SHA256SUMS reason=missing-from-package"
sum_of() { awk -v want="$1" '$2 == want { print $1; exit }' "$sums"; }
file="bin/aibox-theme-linux-$AF_ARCH"
[ -f "$feature_dir/$file" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=missing-from-package"
[ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
while read -r expected file; do
  [ -n "$file" ] || continue
  case "$file" in
    /* | *..*) af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=unsafe-path" ;;
  esac
  case "$file" in
    bin/*-linux-*) case "$file" in *"-linux-$AF_ARCH") ;; *) continue ;; esac ;;
  esac
  [ -f "$feature_dir/$file" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=missing-from-package"
  actual=$(sha256sum "$feature_dir/$file" | cut -d ' ' -f 1)
  [ "$actual" = "$expected" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 expected=$expected actual=$actual"
done < "$sums"
for file in profile.d/aibox-theme.sh init/init.sh pins.json; do
  [ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
done

# 2. pins.json (TH-102). The file is canonical JSON of two-space indentation; the reader below depends on that
# form, which the gate checks.
pins="$feature_dir/pins.json"
if [ -n "$AF_ROOT" ] && [ -n "${AIBOX_THEME_PINS_FILE:-}" ]; then
  pins=$AIBOX_THEME_PINS_FILE
fi
[ -f "$pins" ] || af_fail VERIFICATION_FAILED "file=pins.json reason=missing"

# pin NAME FIELD: print a member of the item NAME of pins.json ("null" for null, empty if absent).
pin() {
  awk -v want="$1" -v field="$2" '
    function value(text) { sub(/,[ ]*$/, "", text); if (text == "null") return "null"; gsub(/^"|"$/, "", text); return text }
    /^    \{[ ]*$/ { inside = 1; next }
    /^    \}[,]?[ ]*$/ {
      if (inside && name == want) { print result; exit }
      inside = 0; name = ""; result = ""; sha = 0; next
    }
    inside {
      if ($0 ~ /^      "name": /) { line = $0; sub(/^      "name": /, "", line); name = value(line) }
      else if ($0 ~ /^      "sha256": \{/) { sha = 1 }
      else if (sha && $0 ~ /^      \}/) { sha = 0 }
      else if (sha && $0 ~ /^        "/) {
        line = $0; key = line; sub(/^        "/, "", key); sub(/".*$/, "", key)
        sub(/^        "[a-z0-9]*": /, "", line)
        if (field == "sha256." key) result = value(line)
      } else if ($0 ~ /^      "/) {
        line = $0; key = line; sub(/^      "/, "", key); sub(/".*$/, "", key)
        sub(/^      "[a-z0-9]*": /, "", line)
        if (field == key) result = value(line)
      }
    }
  ' "$pins"
}

unverified() { af_fail VERIFICATION_FAILED "file=pins.json item=$1 reason=$2"; }
[ -n "$(pin starship status)" ] || unverified starship missing-from-pins
[ "$(pin starship status)" = verified ] || unverified starship status-is-not-verified
starship_version=$(pin starship version)
case "$starship_version" in
  '' | null) unverified starship version-is-null ;;
  *[!A-Za-z0-9._+~-]*) unverified starship version-has-an-unsafe-character ;;
esac
[ "${#starship_version}" -le 64 ] || unverified starship version-is-too-long
starship_sha=$(pin starship "sha256.$AF_ARCH")
case "$starship_sha" in
  '' | null) unverified starship sha256-is-null ;;
esac
[ "${#starship_sha}" -eq 64 ] || unverified starship sha256-has-the-wrong-length
case "$starship_sha" in *[!0-9a-f]*) unverified starship sha256-is-not-hexadecimal ;; esac

# 3. Download and verify before the first change to the image.
starship_arch=$(af_arch_name x86_64 aarch64)
# The URL is the producer's release location (the source field of pins.json); the pinned SHA-256 decides whether
# the fetched file is accepted.
af_fetch "https://github.com/starship/starship/releases/download/v$starship_version/starship-$starship_arch-unknown-linux-musl.tar.gz" \
  "$AF_TMP/starship.tar.gz" "$starship_sha"
af_extract "$AF_TMP/starship.tar.gz" "$AF_TMP/x-starship"
starship_bin=$(find "$AF_TMP/x-starship" -type f -name starship | head -n 1)
[ -n "$starship_bin" ] || af_fail VERIFICATION_FAILED "file=starship.tar.gz reason=no-starship-executable-in-archive"

# 3b. The marked block of /etc/bash.bashrc is read before the first change. A block that is whole (a begin line followed by an end line,
# once or more) is replaced in step 4; a damaged one (a begin line without an end line, an end line without a begin line, a block inside a
# block) is not guessed at: the build fails and the file is left as it was, so no other line of the file is ever dropped.
bashrc="$AF_ROOT/etc/bash.bashrc"
begin='# >>> aibox workspace/theme >>>'
end='# <<< aibox workspace/theme <<<'
if [ -f "$bashrc" ] && ! awk -v b="$begin" -v e="$end" '
    $0 == b { if (inside) bad = 1; inside = 1; next }
    $0 == e { if (!inside) bad = 1; inside = 0; next }
    END { exit (bad || inside) ? 1 : 0 }' "$bashrc"; then
  af_fail VERIFICATION_FAILED "file=/etc/bash.bashrc reason=marked-block-is-damaged"
fi

# 4. Changes.
asset_root="$AF_ROOT/usr/local/share/aibox/$version/theme"
marker_dir="$AF_ROOT/usr/local/share/aibox/theme"
init_path="/usr/local/share/aibox/$version/theme/init.sh"

af_install_bin "$feature_dir/bin/aibox-theme-linux-$AF_ARCH" aibox-theme
af_install_bin "$starship_bin" starship

install -d -m 0755 "$AF_ROOT/usr/local/share/aibox" "$AF_ROOT/usr/local/share/aibox/$version" "$asset_root"
install -m 0644 "$feature_dir/init/init.sh" "$asset_root/init.sh"

install -d -m 0755 "$AF_ROOT/etc/profile.d"
sed "s|@INIT@|$init_path|g" "$feature_dir/profile.d/aibox-theme.sh" > "$AF_TMP/aibox-theme.sh"
install -m 0644 "$AF_TMP/aibox-theme.sh" "$AF_ROOT/etc/profile.d/aibox-theme.sh"

# One marked block in /etc/bash.bashrc (TH-103): the panes of the aibox tmux server run a non-login
# bash, so the init is sourced there too; the block does nothing where TMUX is unset (the recovery shell of
# `aibox attach`). The rest of the file is untouched. A block of an earlier version of this Feature is replaced, so a layer
# installed over an older one names the init of this version and not a path that no longer exists.
install -d -m 0755 "$AF_ROOT/etc"
[ -f "$bashrc" ] || : > "$bashrc"
if grep -qxF "$begin" "$bashrc"; then
  # drop the old block and the one blank line in front of it
  awk -v b="$begin" -v e="$end" '
    skip { if ($0 == e) skip = 0; next }
    $0 == b { held = 0; skip = 1; next }
    { if (held) print ""; if ($0 == "") { held = 1; next } held = 0; print }
    END { if (held) print "" }' "$bashrc" > "$AF_TMP/bash.bashrc"
  cat "$AF_TMP/bash.bashrc" > "$bashrc"
fi
{
  printf '\n%s\n' "$begin"
  printf 'if [ -n "${TMUX-}" ] && [ -r "%s" ]; then\n  . "%s"\nfi\n' "$init_path" "$init_path"
  printf '%s\n' "$end"
} >> "$bashrc"

# The marker (TH-104): the items are copied from pins.json, the built item from SHA256SUMS.
install -d -m 0755 "$marker_dir"
marker_tmp="$marker_dir/.feature.json.$$"
{
  printf '{\n'
  printf '  "featureVersion": "%s",\n' "$version"
  printf '  "assetRoot": "/usr/local/share/aibox/%s/theme/",\n' "$version"
  printf '  "items": [\n'
  printf '    {"name": "starship", "kind": "release-archive", "value": "%s", "sha256": "%s"},\n' "$starship_version" "$starship_sha"
  printf '    {"name": "aibox-theme", "kind": "executable", "value": "%s", "sha256": "%s"}\n' "$version" "$(sum_of "bin/aibox-theme-linux-$AF_ARCH")"
  printf '  ]\n'
  printf '}\n'
} > "$marker_tmp"
chmod 0644 "$marker_tmp"
mv "$marker_tmp" "$marker_dir/feature.json"

af_finish
