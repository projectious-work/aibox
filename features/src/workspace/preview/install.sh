#!/bin/sh
# workspace/preview: the preview and LaTeX Feature of workspace-preview@v1 (PV-002 to PV-012, PV-073, PV-090).
#
# Installs, as root at image build and never at run time:
#   aibox-preview, aibox-tex, aibox-copy, aibox-pdf-server   built from this repository; the package holds
#                           bin/<name>-linux-<arch> and a SHA256SUMS file over every file it ships
#   pdf-watch, open-in-editor, aibox-size-tree, aibox-latex-build, aibox-latex-watch   symbolic links to them
#   /usr/local/share/aibox/<version>/preview/   the Yazi assets, vim/aibox.vim, the Compose recipes, the sidecar
#                           Containerfile and the asset SHA256SUMS that the preview part of terminal-workspace reads
#   vim                     the Debian package, at the version that pins.json names (method debian-package)
#   /etc/vim/vimrc.local    one managed block that sources vim/aibox.vim; nothing else in the file is touched
#   /usr/local/share/aibox/preview/feature.json   the marker, with the required yaziPin
# It writes nothing under any home directory, no /etc/profile.d file and no Yazi file, runs no command at container
# start and installs none of the tools of the groups latex, data-preview, preview-archive and preview-enhanced.
#
# Order: guards (root, os-release, architecture), SHA256SUMS of the package, pins.json (an entry that is not verified
# fails the build with AIBOX_FEATURE_VERIFICATION_FAILED before any change), the Debian candidate of vim, then the
# changes.
#
# Test seam: where AIBOX_FEATURE_ROOT names a test root (AF_ROOT is not empty), AIBOX_PREVIEW_PINS_FILE may name the
# pins file to read in place of the packaged one. A real build (AF_ROOT empty) reads only the packaged pins.json.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

version=$AF_VERSION

# 1. The package: every file of SHA256SUMS exists and matches; the executables of this architecture are covered.
sums="$feature_dir/SHA256SUMS"
[ -f "$sums" ] || af_fail VERIFICATION_FAILED "file=SHA256SUMS reason=missing-from-package"
sum_of() { awk -v want="$1" '$2 == want { print $1; exit }' "$sums"; }
for name in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
  file="bin/$name-linux-$AF_ARCH"
  [ -f "$feature_dir/$file" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=missing-from-package"
  [ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
done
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
share_files=$(cd "$feature_dir" && find share -type f | LC_ALL=C sort)
[ -n "$share_files" ] || af_fail VERIFICATION_FAILED "file=share reason=missing-from-package"
for file in pins.json $share_files; do
  [ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
done
for file in share/yazi/yazi.toml share/yazi/keymap.toml share/yazi/init.lua share/vim/aibox.vim; do
  [ -f "$feature_dir/$file" ] || af_fail VERIFICATION_FAILED "file=$file reason=missing-from-package"
done
case "$share_files" in
  *share/yazi/theme.toml*) af_fail VERIFICATION_FAILED "file=share/yazi/theme.toml reason=forbidden-asset" ;;
esac

# 2. pins.json (PV-007). The file is canonical JSON of two-space indentation; the reader below depends on that
# form, which the gate checks.
pins="$feature_dir/pins.json"
if [ -n "$AF_ROOT" ] && [ -n "${AIBOX_PREVIEW_PINS_FILE:-}" ]; then
  pins=$AIBOX_PREVIEW_PINS_FILE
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
        sub(/^      "[A-Za-z0-9]*": /, "", line)
        if (field == key) result = value(line)
      }
    }
  ' "$pins"
}

unverified() { af_fail VERIFICATION_FAILED "file=pins.json item=$1 reason=$2"; }
check_hex() { # ITEM VALUE
  case "$2" in '' | null) unverified "$1" sha256-is-null ;; esac
  [ "${#2}" -eq 64 ] || unverified "$1" sha256-has-the-wrong-length
  case "$2" in *[!0-9a-f]*) unverified "$1" sha256-is-not-hexadecimal ;; esac
}
check_version() { # ITEM VALUE
  case "$2" in
    '' | null) unverified "$1" version-is-null ;;
    *[!A-Za-z0-9._+~:-]*) unverified "$1" version-has-an-unsafe-character ;;
  esac
  [ "${#2}" -le 64 ] || unverified "$1" version-is-too-long
}

for item in aibox-preview aibox-tex aibox-copy aibox-pdf-server yazi-assets vim; do
  [ -n "$(pin "$item" status)" ] || unverified "$item" missing-from-pins
  [ "$(pin "$item" status)" = verified ] || unverified "$item" status-is-not-verified
  check_version "$item" "$(pin "$item" version)"
done
for item in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
  want=$(pin "$item" "sha256.$AF_ARCH")
  check_hex "$item" "$want"
  [ "$want" = "$(sum_of "bin/$item-linux-$AF_ARCH")" ] || unverified "$item" sha256-differs-from-the-shipped-executable
done

# The assets: the sha256 of the sorted list of the file hashes of the yazi directory equals the pin; yaziPin is a
# bare x.y.z (PV-073).
yazi_pin=$(pin yazi-assets yaziPin)
case "$yazi_pin" in
  '' | null) unverified yazi-assets yaziPin-is-null ;;
  *[!0-9.]* | .* | *. | *..*) unverified yazi-assets yaziPin-is-not-x.y.z ;;
esac
[ "$(printf '%s' "$yazi_pin" | tr -cd . | wc -c | tr -d ' ')" = 2 ] || unverified yazi-assets yaziPin-is-not-x.y.z
assets_sha=$(pin yazi-assets sha256.any)
check_hex yazi-assets "$assets_sha"
assets_actual=$(awk '$2 ~ /^share\/yazi\// { print $1 }' "$sums" | LC_ALL=C sort | sha256sum | cut -d ' ' -f 1)
[ "$assets_actual" = "$assets_sha" ] || unverified yazi-assets sha256-differs-from-the-shipped-assets
yazi_file_count=$(awk '$2 ~ /^share\/yazi\// { n++ } END { print n + 0 }' "$sums")
[ "$yazi_file_count" -le 64 ] || unverified yazi-assets more-than-64-files
vim_version=$(pin vim version)

# 3. vim: the candidate of the base must be the pinned version, before any change.
af_apt_require_version vim "$vim_version"

# 4. Changes.
asset_root="$AF_ROOT/usr/local/share/aibox/$version/preview"
marker_dir="$AF_ROOT/usr/local/share/aibox/preview"
asset_path="/usr/local/share/aibox/$version/preview"

af_apt_install vim

for name in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
  af_install_bin "$feature_dir/bin/$name-linux-$AF_ARCH" "$name"
done
for alias in "pdf-watch aibox-preview" "open-in-editor aibox-preview" "aibox-size-tree aibox-preview" \
  "aibox-latex-build aibox-tex" "aibox-latex-watch aibox-tex"; do
  # shellcheck disable=SC2086
  set -- $alias
  ln -sf "$2" "$AF_ROOT/usr/local/bin/$1"
done

install -d -m 0755 "$AF_ROOT/usr/local/share/aibox" "$AF_ROOT/usr/local/share/aibox/$version" "$asset_root"
for file in $share_files; do
  rel=${file#share/}
  install -d -m 0755 "$asset_root/$(dirname "$rel")"
  install -m 0644 "$feature_dir/$file" "$asset_root/$rel"
done
{
  for file in $share_files; do
    printf '%s  %s\n' "$(sum_of "$file")" "${file#share/}"
  done
} > "$AF_TMP/asset-sums"
install -m 0644 "$AF_TMP/asset-sums" "$asset_root/SHA256SUMS"

# One managed block in /etc/vim/vimrc.local (PV-090): added if absent, replaced in place if present; the rest of the
# file is copied byte for byte.
vimrc="$AF_ROOT/etc/vim/vimrc.local"
begin='" aibox-managed:preview BEGIN'
end='" aibox-managed:preview END'
install -d -m 0755 "$AF_ROOT/etc/vim"
[ -f "$vimrc" ] || : > "$vimrc"
{
  printf '%s\n' "$begin"
  printf 'source %s/vim/aibox.vim\n' "$asset_path"
  printf '%s\n' "$end"
} > "$AF_TMP/vim-block"
if grep -qxF "$begin" "$vimrc"; then
  awk -v begin="$begin" -v end="$end" -v block="$AF_TMP/vim-block" '
    $0 == begin && !done { while ((getline line < block) > 0) print line; skipping = 1; done = 1; next }
    skipping { if ($0 == end) skipping = 0; next }
    { print }
  ' "$vimrc" > "$AF_TMP/vimrc.new"
else
  { cat "$vimrc"; if [ -s "$vimrc" ] && [ "$(tail -c 1 "$vimrc" | wc -l)" -eq 0 ]; then printf '\n'; fi; cat "$AF_TMP/vim-block"; } > "$AF_TMP/vimrc.new"
fi
cat "$AF_TMP/vimrc.new" > "$vimrc"
chmod 0644 "$vimrc"

# The marker (PV-012): the items are copied from pins.json, the built items from SHA256SUMS.
install -d -m 0755 "$marker_dir"
marker_tmp="$marker_dir/.feature.json.$$"
{
  printf '{\n'
  printf '  "featureVersion": "%s",\n' "$version"
  printf '  "assetRoot": "%s/",\n' "$asset_path"
  printf '  "yaziPin": "%s",\n' "$yazi_pin"
  printf '  "items": [\n'
  for name in aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
    printf '    {"name": "%s", "kind": "executable", "value": "%s", "sha256": "%s"},\n' "$name" "$version" "$(sum_of "bin/$name-linux-$AF_ARCH")"
  done
  printf '    {"name": "yazi-assets", "kind": "data", "value": "%s", "sha256": "%s"},\n' "$(pin yazi-assets version)" "$assets_sha"
  printf '    {"name": "vim", "kind": "debian-package", "value": "%s", "sha256": ""}\n' "$vim_version"
  printf '  ]\n'
  printf '}\n'
} > "$marker_tmp"
chmod 0644 "$marker_tmp"
mv "$marker_tmp" "$marker_dir/feature.json"

af_finish
