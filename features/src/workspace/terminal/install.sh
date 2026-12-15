#!/bin/sh
# workspace/terminal: the terminal workspace of terminal-workspace@v1 (TW-008, TW-021, TW-022).
#
# Installs, as root at image build and never at run time:
#   tmux                  apt, the candidate that pins.json names (method debian-package)
#   yazi, lnav            pinned release archives, verified against pins.json
#   PowerKit and the plugins vim-tmux-navigator, tmux-sensible, tmux-yank
#                         pinned commit archives, verified against pins.json
#   aibox, aibox-tmux, aibox-agent-signal, aibox-status
#                         built from this repository; the package holds bin/<name>-linux-<arch>
#                         and a SHA256SUMS file over every file it ships
#   /etc/profile.d/aibox-tmux.sh, the PowerKit plugin files of aibox, the managed attention
#   entries and the marker /usr/local/share/aibox/terminal/feature.json.
# It installs neither TPM, tmux-resurrect nor tmux-continuum, declares no lifecycle hook and runs
# no command at container start.
#
# Order: guards, SHA256SUMS of the package, pins.json (an entry that is not verified fails the
# build with AIBOX_FEATURE_VERIFICATION_FAILED before any change), tmux candidate, download and
# verification of every third-party artifact, then the changes.
#
# Test seam: where AIBOX_FEATURE_ROOT names a test root (AF_ROOT is not empty), the environment
# variable AIBOX_TERMINAL_PINS_FILE may name the pins file to read in place of the packaged one.
# A real build (AF_ROOT empty) reads only the packaged pins.json.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

version=$AF_VERSION
config_path=${CONFIGPATH:-}
case "$config_path" in
  '') ;;
  /*)
    if [ -n "$(printf '%s' "$config_path" | tr -d '[:print:]')" ]; then
      af_die "configPath must not hold control characters"
    fi
    case "$config_path" in
      *\"* | *\\*) af_die "configPath must not hold quotes or backslashes" ;;
    esac
    ;;
  *) af_die "configPath must be empty or an absolute path" ;;
esac

# 1. The package: every file of SHA256SUMS exists and matches; the executables of this architecture are covered.
sums="$feature_dir/SHA256SUMS"
[ -f "$sums" ] || af_fail VERIFICATION_FAILED "file=SHA256SUMS reason=missing-from-package"
sum_of() { awk -v want="$1" '$2 == want { print $1; exit }' "$sums"; }
for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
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
for file in harness/aibox-attention.entries.json profile.d/aibox-tmux.sh pins.json; do
  [ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
done

# 2. pins.json (TW-022). The file is canonical JSON of two-space indentation; the reader below
# depends on that form, which the gate checks.
pins="$feature_dir/pins.json"
if [ -n "$AF_ROOT" ] && [ -n "${AIBOX_TERMINAL_PINS_FILE:-}" ]; then
  pins=$AIBOX_TERMINAL_PINS_FILE
fi
[ -f "$pins" ] || af_fail VERIFICATION_FAILED "file=pins.json reason=missing"

# pin NAME FIELD: print a member of the item NAME of pins.json ("null" for null, empty if absent).
# FIELD: kind, status, version, commit, or sha256.<amd64|arm64|any>.
pin() {
  awk -v want="$1" -v field="$2" '
    function value(text) { sub(/,[ ]*$/, "", text); if (text == "null") return "null"; gsub(/^"|"$/, "", text); return text }
    /^    \{[ ]*$/ { buffer = ""; inside = 1; next }
    /^    \}[,]?[ ]*$/ {
      if (inside && name == want) { print result; found = 1; exit }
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
need_hex() { # ITEM LABEL VALUE LENGTH
  case "$3" in
    '' | null) unverified "$1" "$2-is-null" ;;
  esac
  [ "${#3}" -eq "$4" ] || unverified "$1" "$2-has-the-wrong-length"
  case "$3" in *[!0-9a-f]*) unverified "$1" "$2-is-not-hexadecimal" ;; esac
}
need_version() { # ITEM VALUE
  case "$2" in
    '' | null) unverified "$1" "version-is-null" ;;
    *[!A-Za-z0-9._+~:-]*) unverified "$1" "version-has-an-unsafe-character" ;;
  esac
  [ "${#2}" -le 64 ] || unverified "$1" "version-is-too-long"
}

for item in tmux yazi lnav powerkit vim-tmux-navigator tmux-sensible tmux-yank; do
  [ -n "$(pin "$item" status)" ] || unverified "$item" "missing-from-pins"
  [ "$(pin "$item" status)" = verified ] || unverified "$item" "status-is-not-verified"
done
tmux_version=$(pin tmux version)
need_version tmux "$tmux_version"
for item in yazi lnav; do
  need_version "$item" "$(pin "$item" version)"
  need_hex "$item" sha256 "$(pin "$item" "sha256.$AF_ARCH")" 64
done
for item in powerkit vim-tmux-navigator tmux-sensible tmux-yank; do
  need_hex "$item" commit "$(pin "$item" commit)" 40
  need_hex "$item" sha256 "$(pin "$item" sha256.any)" 64
done

# 3. tmux: the candidate of the base must be the pinned version, before any change.
af_apt_require_version tmux "$tmux_version"

# 4. Download and verify every third-party artifact before the first change to the image.
af_helper_install unzip
fetch_item() { # ITEM URL EXTENSION SHA256
  af_fetch "$2" "$AF_TMP/$1.$3" "$4"
  af_extract "$AF_TMP/$1.$3" "$AF_TMP/x-$1"
}
yazi_version=$(pin yazi version)
lnav_version=$(pin lnav version)
yazi_arch=$(af_arch_name x86_64 aarch64)
lnav_arch=$(af_arch_name x86_64 arm64)
# The URLs below are the producers' release and archive locations. They are listed in the source
# field of pins.json; the pinned SHA-256 decides whether a fetched file is accepted.
fetch_item yazi "https://github.com/sxyazi/yazi/releases/download/v$yazi_version/yazi-$yazi_arch-unknown-linux-gnu.zip" zip "$(pin yazi "sha256.$AF_ARCH")"
fetch_item lnav "https://github.com/tstack/lnav/releases/download/v$lnav_version/lnav-$lnav_version-linux-musl-$lnav_arch.zip" zip "$(pin lnav "sha256.$AF_ARCH")"
plugin_url() { # ITEM
  case "$1" in
    powerkit) printf 'https://github.com/fabioluciano/tmux-powerkit/archive/%s.tar.gz' "$(pin "$1" commit)" ;;
    vim-tmux-navigator) printf 'https://github.com/christoomey/vim-tmux-navigator/archive/%s.tar.gz' "$(pin "$1" commit)" ;;
    tmux-sensible) printf 'https://github.com/tmux-plugins/tmux-sensible/archive/%s.tar.gz' "$(pin "$1" commit)" ;;
    tmux-yank) printf 'https://github.com/tmux-plugins/tmux-yank/archive/%s.tar.gz' "$(pin "$1" commit)" ;;
  esac
}
for item in powerkit vim-tmux-navigator tmux-sensible tmux-yank; do
  fetch_item "$item" "$(plugin_url "$item")" tar.gz "$(pin "$item" sha256.any)"
done
# The archives hold one top directory; the program is found inside it.
yazi_bin=$(find "$AF_TMP/x-yazi" -type f -name yazi | head -n 1)
lnav_bin=$(find "$AF_TMP/x-lnav" -type f -name lnav | head -n 1)
[ -n "$yazi_bin" ] || af_fail VERIFICATION_FAILED "file=yazi.zip reason=no-yazi-executable-in-archive"
[ -n "$lnav_bin" ] || af_fail VERIFICATION_FAILED "file=lnav.zip reason=no-lnav-executable-in-archive"

# 5. Changes.
asset_root="$AF_ROOT/usr/local/share/aibox/$version/terminal"
marker_dir="$AF_ROOT/usr/local/share/aibox/terminal"

af_apt_install tmux

for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
  af_install_bin "$feature_dir/bin/$name-linux-$AF_ARCH" "$name"
done
af_install_bin "$yazi_bin" yazi
af_install_bin "$lnav_bin" lnav

install -d -m 0755 "$AF_ROOT/usr/local/share/aibox" "$AF_ROOT/usr/local/share/aibox/$version" "$asset_root" \
  "$asset_root/tmux" "$asset_root/tmux/plugins" "$asset_root/tmux/powerkit-plugins" "$asset_root/harness"
install -m 0644 "$feature_dir/harness/aibox-attention.entries.json" "$asset_root/harness/aibox-attention.entries.json"
for file in "$feature_dir"/tmux/powerkit-plugins/*.sh; do
  install -m 0755 "$file" "$asset_root/tmux/powerkit-plugins/${file##*/}"
done
for item in powerkit vim-tmux-navigator tmux-sensible tmux-yank; do
  case "$item" in
    powerkit) directory=tmux-powerkit ;;
    *) directory=$item ;;
  esac
  target="$asset_root/tmux/plugins/$directory"
  set -- "$AF_TMP/x-$item"/*
  [ "$#" -eq 1 ] && [ -d "$1" ] || af_fail VERIFICATION_FAILED "file=$item.tar.gz reason=archive-has-not-one-top-directory"
  install -d -m 0755 "$target"
  cp -R "$1"/. "$target"/
  find "$target" -type d -exec chmod 0755 {} +
  find "$target" -type f -perm /111 -exec chmod 0755 {} +
  find "$target" -type f ! -perm /111 -exec chmod 0644 {} +
  printf '%s\n' "$(pin "$item" commit)" > "$target/.aibox-pin"
  chmod 0644 "$target/.aibox-pin"
done

install -d -m 0755 "$AF_ROOT/etc/profile.d"
install -m 0644 "$feature_dir/profile.d/aibox-tmux.sh" "$AF_ROOT/etc/profile.d/aibox-tmux.sh"

# The marker (TW-019, TW-020, TW-022): items are copied from pins.json, the built items from SHA256SUMS.
install -d -m 0755 "$marker_dir"
marker_tmp="$marker_dir/.feature.json.$$"
{
  printf '{\n'
  printf '  "featureVersion": "%s",\n' "$version"
  printf '  "configPath": "%s",\n' "$config_path"
  printf '  "assetRoot": "/usr/local/share/aibox/%s/terminal/",\n' "$version"
  printf '  "items": [\n'
  printf '    {"name": "tmux", "kind": "debian-package", "value": "%s", "sha256": ""},\n' "$tmux_version"
  printf '    {"name": "yazi", "kind": "release-archive", "value": "%s", "sha256": "%s"},\n' "$yazi_version" "$(pin yazi "sha256.$AF_ARCH")"
  printf '    {"name": "lnav", "kind": "release-archive", "value": "%s", "sha256": "%s"},\n' "$lnav_version" "$(pin lnav "sha256.$AF_ARCH")"
  for item in powerkit vim-tmux-navigator tmux-sensible tmux-yank; do
    printf '    {"name": "%s", "kind": "git-archive", "value": "%s", "sha256": "%s"},\n' "$item" "$(pin "$item" commit)" "$(pin "$item" sha256.any)"
  done
  for name in aibox aibox-tmux aibox-agent-signal aibox-status; do
    printf '    {"name": "%s", "kind": "executable", "value": "%s", "sha256": "%s"},\n' "$name" "$version" "$(sum_of "bin/$name-linux-$AF_ARCH")"
  done
  printf '    {"name": "aibox-attention.entries.json", "kind": "data", "value": "%s", "sha256": "%s"}\n' "$version" "$(sum_of harness/aibox-attention.entries.json)"
  printf '  ]\n'
  printf '}\n'
} > "$marker_tmp"
chmod 0644 "$marker_tmp"
mv "$marker_tmp" "$marker_dir/feature.json"

af_finish
