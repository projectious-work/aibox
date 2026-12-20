#!/bin/sh
set -eu
feature_dir=$(cd "${0%/*}" && pwd)
. "$feature_dir/lib/catalog.sh"
. "$feature_dir/lib/aibox-feature.sh"
af_init
arch=$(af_arch_name amd64 arm64)
case "$AF_VERSION/$AF_ARCH" in
  0.50.0/amd64) sha256=86d4e095c61d4f2973ec7d481503e4794fcb42d6860aa72938de47095ad4b0e0 ;;
  0.50.0/arm64) sha256=b855ff65875ca09b1fb8a8f9d0c32c25f801f49296ff066cb7209e3f371b5692 ;;
  0.51.0/amd64) sha256=50b97717876ca09ebe1380174612a8602e3d7496a1990c80d7853ecf61a5df32 ;;
  0.51.0/arm64) sha256=d58fcd5fbdab52341eee43e28091c2a2736b4d3f2525a8416e3c121f628b3729 ;;
  *) af_die "no pinned digest for $AF_VERSION/$AF_ARCH" ;;
esac
url="https://example.invalid/k9s/v$AF_VERSION/k9s_Linux_$arch.tar.gz"
af_fetch "$url" "$AF_TMP/artifact.tar.gz" "$sha256"
af_extract "$AF_TMP/artifact.tar.gz" "$AF_TMP/x"
af_install_bin "$AF_TMP/x/k9s" k9s
af_finish
