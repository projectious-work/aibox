#!/usr/bin/env bash
# Builds the release binaries of the V1-17 products (both Linux architectures) and stages the package of workspace/sidebar, inside the gate image.
#   build-binaries.sh OUTDIR           (run from the repository root; needs go and node)
set -euo pipefail
out=${1:?usage: build-binaries.sh OUTDIR}
mkdir -p "$out/bin"
for arch in amd64 arm64; do
  for b in aibox-sidebar aibox-agent-signal; do
    CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags '-s -w -buildid=' -o "$out/bin/$b-linux-$arch" "./cmd/$b"
  done
done
rm -rf "$out/stage"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$out/stage" \
  --feature workspace/sidebar --runtime-bin-dir "$out/bin" > /dev/null
ls "$out/stage"
