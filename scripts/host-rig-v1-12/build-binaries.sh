#!/usr/bin/env bash
# Builds the release binaries of the product (both Linux architectures, as the publish step builds them) and stages the
# package of workspace/theme, inside the gate image. Run it from the repository root:
#   build-binaries.sh OUTDIR
# It is called by scripts/verify-v1-12-host-rig.sh in the gate image; it needs go and node.
set -euo pipefail
out=${1:?usage: build-binaries.sh OUTDIR}
mkdir -p "$out/bin"
for arch in amd64 arm64; do
  for b in aibox aibox-tmux aibox-agent-signal aibox-status aibox-theme aibox-harness aibox-audio; do
    CGO_ENABLED=0 GOOS=linux GOARCH=$arch go build -trimpath -buildvcs=false -ldflags '-s -w -buildid=' -o "$out/bin/$b-linux-$arch" "./cmd/$b"
  done
done
rm -rf "$out/stage"
node scripts/v1-05-features.mjs stage --registry localhost:5000/aibox-features --out "$out/stage" \
  --feature workspace/theme --feature workspace/terminal --runtime-bin-dir "$out/bin" > /dev/null
ls "$out/stage"
