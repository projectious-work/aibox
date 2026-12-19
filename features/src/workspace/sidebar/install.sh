#!/bin/sh
# workspace/sidebar: the opt-in harness-status sidebar Feature of harness-sidebar@v1 (SB-003 to SB-006, SB-055).
#
# Installs, as root at image build and never at run time:
#   /usr/local/bin/aibox-sidebar                         the helper, built from this repository (the package holds
#                                                        bin/aibox-sidebar-linux-<arch> and a SHA256SUMS file over
#                                                        every file it ships)
#   /usr/local/share/aibox/sidebar/feature.json          the marker
#   /usr/local/share/aibox/<version>/sidebar/pins.json   the qualification pins
#   /usr/local/share/aibox/<version>/sidebar/sidebar.tmux.conf   the snippet at the versioned path
#   /usr/local/share/aibox/sidebar/sidebar.tmux.conf     the same snippet at the unversioned path that the user
#                                                        includes from user.conf (it survives a Feature upgrade)
# It needs no other Feature to install, declares no lifecycle hook, installs no profile.d file, writes no tmux
# configuration of the user and runs no command at container start.
#
# Order: guards (root, os-release, architecture), SHA256SUMS of the package, pins.json (a malformed file, a missing or
# an extra entry fails the build with AIBOX_FEATURE_VERIFICATION_FAILED before any change; a metric that is
# `unverified` does not fail it: the metric reads source_not_qualified), then the changes.
#
# Test seam: where AIBOX_FEATURE_ROOT names a test root (AF_ROOT is not empty), AIBOX_SIDEBAR_PINS_FILE may name the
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
file="bin/aibox-sidebar-linux-$AF_ARCH"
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
for file in pins.json snippet/sidebar.tmux.conf; do
  [ -n "$(sum_of "$file")" ] || af_fail VERIFICATION_FAILED "file=$file algorithm=sha256 reason=no-entry-in-SHA256SUMS"
done

# 2. pins.json (SB-006). The file is canonical JSON of two-space indentation with one entry for the one source of the
# contract; the reader below accepts exactly that form and nothing else (the gate checks the packaged file).
pins="$feature_dir/pins.json"
if [ -n "$AF_ROOT" ] && [ -n "${AIBOX_SIDEBAR_PINS_FILE:-}" ]; then
  pins=$AIBOX_SIDEBAR_PINS_FILE
fi
[ -f "$pins" ] || af_fail VERIFICATION_FAILED "file=pins.json reason=missing"

# The reader prints "ok <verifiedVersion or null> <context> <fiveHour> <weekly>" or "bad <reason>".
pin_state=$(awk '
  function bad(reason) { print "bad " reason; failed = 1; exit }
  function expect(pattern, reason) { if ($0 !~ pattern) bad(reason) }
  function status(line, name,   v) {
    v = line; sub(/^        "[A-Za-z]*": "/, "", v); sub(/",?$/, "", v)
    if (v != "verified" && v != "unverified") bad("metric-" name "-is-not-verified-or-unverified")
    return v
  }
  { n++ }
  n == 1 { expect("^[{]$", "not-canonical-json"); next }
  n == 2 { expect("^  \"schemaVersion\": \"aibox.sidebar-pins/v1\",$", "schemaVersion-is-not-aibox.sidebar-pins/v1"); next }
  n == 3 { expect("^  \"sources\": \\[$", "sources-member-missing"); next }
  n == 4 { expect("^    [{]$", "no-source-entry"); next }
  n == 5 { expect("^      \"name\": \"claude-statusline\",$", "entry-is-not-for-claude-statusline"); next }
  n == 6 { expect("^      \"kind\": \"provider-source\",$", "kind-is-not-provider-source"); next }
  n == 7 { expect("^      \"harness\": \"claude\",$", "harness-is-not-claude"); next }
  n == 8 {
    if ($0 ~ "^      \"verifiedVersion\": null,$") version = "null"
    else if ($0 ~ "^      \"verifiedVersion\": \"[0-9]+[.][0-9]+\",$") { version = $0; sub(/^      "verifiedVersion": "/, "", version); sub(/",$/, "", version) }
    else bad("verifiedVersion-is-not-null-or-major.minor")
    next
  }
  n == 9 { expect("^      \"metrics\": [{]$", "metrics-member-missing"); next }
  n == 10 { expect("^        \"context\": \"", "metric-context-missing"); ctx = status($0, "context"); next }
  n == 11 { expect("^        \"fiveHour\": \"", "metric-fiveHour-missing"); five = status($0, "fiveHour"); next }
  n == 12 { expect("^        \"weekly\": \"[a-z]*\"$", "metric-weekly-missing-or-extra-metric"); week = status($0, "weekly"); next }
  n == 13 { expect("^      [}],$", "metrics-has-an-extra-member"); next }
  n == 14 { expect("^      \"check\": \"[^\"\\\\]+\"$", "check-member-missing-or-not-text"); if (length($0) < 27 || length($0) > 417) bad("check-text-length"); next }
  n == 15 { expect("^    [}]$", "source-entry-has-an-extra-member-or-there-is-a-second-entry"); next }
  n == 16 { expect("^  \\]$", "sources-has-an-extra-entry"); next }
  n == 17 { expect("^[}]$", "not-canonical-json"); next }
  { bad("trailing-content") }
  END {
    if (failed) exit
    if (n != 17) { print "bad truncated-file"; exit }
    if (version == "null" && (ctx == "verified" || five == "verified" || week == "verified")) { print "bad verified-metric-without-verifiedVersion"; exit }
    print "ok " version " " ctx " " five " " week
  }
' "$pins")
case "$pin_state" in
  ok\ *) ;;
  *) af_fail VERIFICATION_FAILED "file=pins.json reason=${pin_state#bad }" ;;
esac
set -- $pin_state
verified_version=$2

# 3. Changes.
asset_root="$AF_ROOT/usr/local/share/aibox/$version/sidebar"
marker_dir="$AF_ROOT/usr/local/share/aibox/sidebar"

af_install_bin "$feature_dir/bin/aibox-sidebar-linux-$AF_ARCH" aibox-sidebar

install -d -m 0755 "$AF_ROOT/usr/local/share/aibox" "$AF_ROOT/usr/local/share/aibox/$version" "$asset_root" "$marker_dir"
install -m 0644 "$pins" "$asset_root/pins.json"
install -m 0644 "$feature_dir/snippet/sidebar.tmux.conf" "$asset_root/sidebar.tmux.conf"
install -m 0644 "$feature_dir/snippet/sidebar.tmux.conf" "$marker_dir/sidebar.tmux.conf"

# The marker (SB-005): the helper item from SHA256SUMS, the source item from the pins.
marker_tmp="$marker_dir/.feature.json.$$"
if [ "$verified_version" = null ]; then source_value=null; else source_value="\"$verified_version\""; fi
{
  printf '{\n'
  printf '  "featureVersion": "%s",\n' "$version"
  printf '  "assetRoot": "/usr/local/share/aibox/%s/sidebar/",\n' "$version"
  printf '  "items": [\n'
  printf '    {"name": "aibox-sidebar", "kind": "built", "value": "%s", "sha256": "%s"},\n' "$version" "$(sum_of "bin/aibox-sidebar-linux-$AF_ARCH")"
  printf '    {"name": "claude-statusline", "kind": "provider-source", "value": %s}\n' "$source_value"
  printf '  ]\n'
  printf '}\n'
} > "$marker_tmp"
chmod 0644 "$marker_tmp"
mv "$marker_tmp" "$marker_dir/feature.json"

af_finish
