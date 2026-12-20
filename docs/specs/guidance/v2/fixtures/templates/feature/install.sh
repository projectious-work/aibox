#!/bin/sh
# local/example: a tool from the producer's release archive, pinned by SHA256 per version and architecture.
# Replace the URL, the digests and the installed name; keep one case line for every version and architecture.
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init

arch=$(af_arch_name amd64 arm64)
case "$AF_VERSION/$AF_ARCH" in
  1.0.0/amd64) sha256=0000000000000000000000000000000000000000000000000000000000000000 ;;
  1.0.0/arm64) sha256=0000000000000000000000000000000000000000000000000000000000000000 ;;
  *) af_die "no pinned digest for $AF_VERSION/$AF_ARCH" ;;
esac
url="https://example.invalid/example/v$AF_VERSION/example_Linux_$arch.tar.gz"

af_fetch "$url" "$AF_TMP/artifact.tar.gz" "$sha256"
af_extract "$AF_TMP/artifact.tar.gz" "$AF_TMP/x"
af_install_bin "$AF_TMP/x/example" example

af_finish
