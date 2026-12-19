#!/bin/sh
# workspace/review: the review Feature of workspace-review@v2 (RV-003, RV-009, RV-082, RV-087).
#
# Installs, as root at image build and never at run time:
#   aibox-review            built from this repository; the package holds bin/aibox-review-linux-<arch>
#                           and a SHA256SUMS file over every file it ships
#   delta                   a pinned release archive, verified against pins.json
#   gh-dash                 a pinned release asset, verified against pins.json, in /usr/local/lib/aibox/review
#                           and not on PATH (Q1)
#   /etc/gitconfig          one include.path value, added with git config --system --add (once)
#   /etc/profile.d/aibox-review.sh and the marker /usr/local/share/aibox/review/feature.json (and a copy of pins.json)
# It needs no other Feature, declares no lifecycle hook and runs no command at container start.
#
# Order: guards (root, os-release, architecture), the options, SHA256SUMS of the package, pins.json (an entry that is
# not verified fails the build with AIBOX_FEATURE_VERIFICATION_FAILED before any change), download and verification,
# then the changes.
#
# Test seam: where AIBOX_FEATURE_ROOT names a test root (AF_ROOT is not empty), AIBOX_REVIEW_PINS_FILE may name the
# pins file to read in place of the packaged one. A real build (AF_ROOT empty) reads only the packaged pins.json.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

version=$AF_VERSION

# 1. The option sshAliases (RV-009): at most 8 pairs alias=host, validated before any change.
aliases=${SSHALIASES:-}
alias_count=0
if [ -n "$aliases" ]; then
  old_ifs=$IFS
  IFS=,
  # shellcheck disable=SC2086
  set -- $aliases
  IFS=$old_ifs
  for pair in "$@"; do
    alias_count=$((alias_count + 1))
    name=${pair%%=*}
    host=${pair#*=}
    case "$pair" in
      *=*) ;;
      *) af_fail INVALID_OPTION "option=sshAliases reason=pair-without-equals-sign" ;;
    esac
    [ "$alias_count" -le 8 ] || af_fail INVALID_OPTION "option=sshAliases reason=more-than-8-pairs"
    printf '%s' "$name" | grep -Eq '^[A-Za-z0-9._-]{1,64}$' \
      || af_fail INVALID_OPTION "option=sshAliases reason=alias-does-not-match-the-rule"
    printf '%s' "$host" | grep -Eq '^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$' \
      || af_fail INVALID_OPTION "option=sshAliases reason=host-does-not-match-the-rule"
  done
  case "$aliases" in
    *,) af_fail INVALID_OPTION "option=sshAliases reason=empty-pair" ;;
  esac
fi

# 2. The package: every file of SHA256SUMS exists and matches; the executable of this architecture is covered.
sums="$feature_dir/SHA256SUMS"
[ -f "$sums" ] || af_fail VERIFICATION_FAILED "file=SHA256SUMS reason=missing-from-package"
sum_of() { awk -v want="$1" '$2 == want { print $1; exit }' "$sums"; }
file="bin/aibox-review-linux-$AF_ARCH"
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
for file in profile.d/aibox-review.sh pins.json; do
  [ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
done

# 3. pins.json (RV-003). The file is canonical JSON of two-space indentation; the reader below depends on that
# form, which the gate checks.
pins="$feature_dir/pins.json"
if [ -n "$AF_ROOT" ] && [ -n "${AIBOX_REVIEW_PINS_FILE:-}" ]; then
  pins=$AIBOX_REVIEW_PINS_FILE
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
check_pin() {
  [ -n "$(pin "$1" status)" ] || unverified "$1" missing-from-pins
  [ "$(pin "$1" status)" = verified ] || unverified "$1" status-is-not-verified
  pin_version=$(pin "$1" version)
  case "$pin_version" in
    '' | null) unverified "$1" version-is-null ;;
    *[!A-Za-z0-9._+~-]*) unverified "$1" version-has-an-unsafe-character ;;
  esac
  [ "${#pin_version}" -le 64 ] || unverified "$1" version-is-too-long
  pin_sha=$(pin "$1" "sha256.$AF_ARCH")
  case "$pin_sha" in
    '' | null) unverified "$1" sha256-is-null ;;
  esac
  [ "${#pin_sha}" -eq 64 ] || unverified "$1" sha256-has-the-wrong-length
  case "$pin_sha" in *[!0-9a-f]*) unverified "$1" sha256-is-not-hexadecimal ;; esac
}
check_pin delta
delta_version=$pin_version
delta_sha=$pin_sha
check_pin gh-dash
dash_version=$pin_version
dash_sha=$pin_sha

# 4. git is needed for the include; it comes from the base image (RV-005) and is installed here only where it is absent.
command -v git >/dev/null 2>&1 || af_apt_require git

# 5. Download and verify before the first change to the image. The URLs are the producer's release locations (the
# source field of pins.json); the pinned SHA-256 decides whether the fetched file is accepted.
delta_arch=$(af_arch_name x86_64-unknown-linux-musl aarch64-unknown-linux-gnu)
af_fetch "https://github.com/dandavison/delta/releases/download/$delta_version/delta-$delta_version-$delta_arch.tar.gz" \
  "$AF_TMP/delta.tar.gz" "$delta_sha"
af_extract "$AF_TMP/delta.tar.gz" "$AF_TMP/x-delta"
delta_bin=$(find "$AF_TMP/x-delta" -type f -name delta | head -n 1)
[ -n "$delta_bin" ] || af_fail VERIFICATION_FAILED "file=delta.tar.gz reason=no-delta-executable-in-archive"
dash_arch=$(af_arch_name amd64 arm64)
af_fetch "https://github.com/dlvhdr/gh-dash/releases/download/v$dash_version/gh-dash_v${dash_version}_linux-$dash_arch" \
  "$AF_TMP/gh-dash" "$dash_sha"

# 6. Changes.
marker_dir="$AF_ROOT/usr/local/share/aibox/review"
af_install_bin "$feature_dir/bin/aibox-review-linux-$AF_ARCH" aibox-review
af_install_bin "$delta_bin" delta
install -d -m 0755 "$AF_ROOT/usr/local/lib/aibox" "$AF_ROOT/usr/local/lib/aibox/review"
install -m 0755 "$AF_TMP/gh-dash" "$AF_ROOT/usr/local/lib/aibox/review/gh-dash"

install -d -m 0755 "$AF_ROOT/usr/local/share/aibox" "$marker_dir"
install -m 0644 "$pins" "$marker_dir/pins.json"

# One include.path value in /etc/gitconfig, added once (RV-082). Where the file has it already nothing changes.
include_path='~/.config/aibox/review/current/gitconfig'
install -d -m 0755 "$AF_ROOT/etc"
if ! GIT_CONFIG_SYSTEM="$AF_ROOT/etc/gitconfig" GIT_CONFIG_NOSYSTEM= git config --system --get-all include.path 2>/dev/null \
  | grep -Fxq "$include_path"; then
  GIT_CONFIG_SYSTEM="$AF_ROOT/etc/gitconfig" GIT_CONFIG_NOSYSTEM= git config --system --add include.path "$include_path" \
    || af_die "cannot add include.path to /etc/gitconfig"
fi

install -d -m 0755 "$AF_ROOT/etc/profile.d"
install -m 0644 "$feature_dir/profile.d/aibox-review.sh" "$AF_ROOT/etc/profile.d/aibox-review.sh"

# The marker: version, the validated aliases and the pinned versions of the third-party tools.
marker_tmp="$marker_dir/.feature.json.$$"
{
  printf '{\n'
  printf '  "featureVersion": "%s",\n' "$version"
  printf '  "sshAliases": "%s",\n' "$aliases"
  printf '  "deltaPinned": "%s",\n' "$delta_version"
  printf '  "ghDashPinned": "%s"\n' "$dash_version"
  printf '}\n'
} > "$marker_tmp"
chmod 0644 "$marker_tmp"
mv "$marker_tmp" "$marker_dir/feature.json"

af_finish
