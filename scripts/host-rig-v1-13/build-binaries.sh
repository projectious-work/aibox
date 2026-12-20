#!/usr/bin/env bash
# Builds the release binaries of the product (both Linux architectures, with the command of feature.build.aibox) and stages the packages of
# workspace/terminal and workspace/preview, inside the gate image. Run it from the repository root:
#   build-binaries.sh OUTDIR
# Called by scripts/verify-v1-13-host-rig.sh in the gate image; it needs go and node. The real Yazi of the gate image is copied to OUTDIR/yazi.
set -euo pipefail
out=${1:?usage: build-binaries.sh OUTDIR}
mkdir -p "$out/bin"
for arch in amd64 arm64; do
  for b in aibox aibox-tmux aibox-agent-signal aibox-status aibox-preview aibox-tex aibox-copy aibox-pdf-server; do
    CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags '-s -w -buildid=' -o "$out/bin/$b-linux-$arch" "./cmd/$b"
  done
done
rm -rf "$out/stage"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$out/stage" \
  --feature workspace/terminal --feature workspace/preview --runtime-bin-dir "$out/bin" > /dev/null
install -m 0755 "$(command -v yazi)" "$out/yazi"
ls "$out/stage"
