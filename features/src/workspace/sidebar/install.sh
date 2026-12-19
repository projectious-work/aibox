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

# 2. pins.json (SB-006). Any JSON text of the contract is read, whatever its white space or member order: the reader below
# tokenises it, flattens it to leaf paths and accepts exactly the nine leaves of schemas/pins.schema.json for the one source
# `claude-statusline` (a missing or an extra member, a second entry, a duplicate member, a string with an escape or any other
# value fails the build with AIBOX_FEATURE_VERIFICATION_FAILED before any change).
pins="$feature_dir/pins.json"
if [ -n "$AF_ROOT" ] && [ -n "${AIBOX_SIDEBAR_PINS_FILE:-}" ]; then
  pins=$AIBOX_SIDEBAR_PINS_FILE
fi
[ -f "$pins" ] || af_fail VERIFICATION_FAILED "file=pins.json reason=missing"

# The reader prints "ok <verifiedVersion or null> <context> <fiveHour> <weekly>" or "bad <reason>".
pin_state=$(awk '
  function bad(reason) { print "bad " reason; failed = 1; exit }
  function skipws() { while (pos <= len && index(" \t\n\r", substr(doc, pos, 1)) > 0) pos++ }
  # value(path): parse one value at pos; leaves are stored as leaf[path] = kind ":" text.
  function value(path,   c, start, key, n, text, lit) {
    skipws()
    if (pos > len) bad("truncated-file")
    if (++depth > 8) bad("too-deep")
    c = substr(doc, pos, 1)
    if (c == "{") {
      pos++; n = 0; skipws()
      if (substr(doc, pos, 1) == "}") { pos++; bad("empty-object") }
      while (1) {
        skipws()
        if (substr(doc, pos, 1) != "\"") bad("not-canonical-json")
        key = str()
        if ((path "." key) in seen) bad("duplicate-member-" key)
        seen[path "." key] = 1
        skipws()
        if (substr(doc, pos, 1) != ":") bad("not-canonical-json")
        pos++
        value(path == "" ? key : path "." key)
        skipws()
        c = substr(doc, pos, 1); pos++
        if (c == "}") break
        if (c != ",") bad("not-canonical-json")
      }
    } else if (c == "[") {
      pos++; n = 0; skipws()
      if (substr(doc, pos, 1) == "]") { pos++; bad("sources-has-no-entry") }
      while (1) {
        value(path "." n); n++
        skipws()
        c = substr(doc, pos, 1); pos++
        if (c == "]") break
        if (c != ",") bad("not-canonical-json")
      }
    } else if (c == "\"") {
      text = str(); leaf[path] = "s:" text; nleaf++
    } else {
      start = pos
      while (pos <= len && index(",]} \t\n\r", substr(doc, pos, 1)) == 0) pos++
      lit = substr(doc, start, pos - start)
      if (lit != "null") bad("value-is-not-a-string-or-null")
      leaf[path] = "null"; nleaf++
    }
    depth--
  }
  function str(   start, text) {
    pos++; start = pos
    while (pos <= len && substr(doc, pos, 1) != "\"") {
      if (substr(doc, pos, 1) == "\\") bad("string-with-an-escape")
      pos++
    }
    if (pos > len) bad("truncated-file")
    text = substr(doc, start, pos - start); pos++
    return text
  }
  function status(name,   v) {
    v = leaf["sources.0.metrics." name]
    if (v !~ /^s:/) bad("metric-" name "-missing")
    v = substr(v, 3)
    if (v != "verified" && v != "unverified") bad("metric-" name "-is-not-verified-or-unverified")
    return v
  }
  { doc = doc $0 "\n" }
  END {
    len = length(doc); pos = 1
    value("")
    skipws()
    if (pos <= len) bad("trailing-content")
    allowed = " schemaVersion sources.0.name sources.0.kind sources.0.harness sources.0.verifiedVersion sources.0.metrics.context sources.0.metrics.fiveHour sources.0.metrics.weekly sources.0.check "
    for (k in leaf) if (index(allowed, " " k " ") == 0) bad("unexpected-member-" k)
    if (leaf["schemaVersion"] != "s:aibox.sidebar-pins/v1") bad("schemaVersion-is-not-aibox.sidebar-pins/v1")
    if (leaf["sources.0.name"] != "s:claude-statusline") bad("entry-is-not-for-claude-statusline")
    if (leaf["sources.0.kind"] != "s:provider-source") bad("kind-is-not-provider-source")
    if (leaf["sources.0.harness"] != "s:claude") bad("harness-is-not-claude")
    v = leaf["sources.0.verifiedVersion"]
    if (v == "null") version = "null"
    else if (v ~ /^s:[0-9]+[.][0-9]+$/) version = substr(v, 3)
    else bad("verifiedVersion-is-not-null-or-major.minor")
    ctx = status("context"); five = status("fiveHour"); week = status("weekly")
    c = leaf["sources.0.check"]
    if (c !~ /^s:/) bad("check-member-missing-or-not-text")
    if (length(c) - 2 < 10 || length(c) - 2 > 400) bad("check-text-length")
    if (version == "null" && (ctx == "verified" || five == "verified" || week == "verified")) bad("verified-metric-without-verifiedVersion")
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
