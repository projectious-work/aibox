#!/bin/sh
# workspace/runtime: installs the aibox-harness binary built from this repository. The package holds
# bin/aibox-harness-linux-<arch> for each architecture and a SHA256SUMS file over them; the
# architecture comes from dpkg --print-architecture (harness-state@v2 ownedFeatures[workspace/runtime]).
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

name="aibox-harness-linux-$AF_ARCH"
binary="$feature_dir/bin/$name"
sums="$feature_dir/SHA256SUMS"
[ -f "$sums" ] && [ -f "$binary" ] || af_fail VERIFICATION_FAILED "file=$name algorithm=sha256 reason=missing-from-package"

expected=$(awk -v want="bin/$name" '$2 == want { print $1; exit }' "$sums")
[ -n "$expected" ] || af_fail VERIFICATION_FAILED "file=$name algorithm=sha256 reason=no-entry-in-SHA256SUMS"
actual=$(sha256sum "$binary" | cut -d ' ' -f 1)
if [ "$actual" != "$expected" ]; then
  af_fail VERIFICATION_FAILED "file=$name algorithm=sha256 expected=$expected actual=$actual"
fi

af_install_bin "$binary" aibox-harness

af_finish
