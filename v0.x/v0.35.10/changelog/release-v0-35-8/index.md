# v0.35.8 — fzf without a known vulnerability; the v0.35.7 changes in the published images

> The container images ship fzf 0.75.0, because fzf 0.76.0 contains a library with a known, fixable vulnerability. Everything else is as in v0.35.7.


v0.35.8 brings the changes of v0.35.7 to the published container images, with
one difference: the images ship fzf 0.75.0 instead of 0.76.0.

## Fixed

- **fzf 0.75.0 instead of 0.76.0.** On Linux, fzf 0.76.0 is the first release
  that uses the library `golang.org/x/text`, in version 0.28.0. That version
  has a known vulnerability (`GO-2026-5970`, also `CVE-2026-56852`): invalid
  UTF-8 input can cause an infinite loop. It is fixed in 0.39.0, but no fzf
  release contains the fix yet. The security scan of the release stopped
  v0.35.7 for this reason, before any image was published. fzf moves on as soon
  as a release with the fixed library exists.

## Changed

- Nothing else changed since v0.35.7. v0.35.7 was published with the Linux
  command-line files only, without macOS files and container images. For the
  changes that reach the images with this release (untrusted directories in
  Yazi and tmux, the dot for background work, safer previews, tool updates), see
  [the v0.35.7 changelog](../release-v0-35-7/).

## Upgrade

Run `aibox apply` (or `aibox up`) in each project and rebuild the image. If you
come from v0.35.6 or earlier, restart Yazi and your tmux session as well.

[Full v0.35.8 release notes](https://github.com/projectious-work/aibox/releases/tag/v0.35.8)


---
Source: https://projectious-work.github.io/aibox/v0.x/v0.35.10/changelog/release-v0-35-8/index.md
