# Workspace preview: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-13, "Restore previews and LaTeX". It is written on the recommended answer of each owner question (Q1 to Q15, `/home/aibox/worktrees/reviews/v113-owner-questions.md`); requirements that depend on one carry a `(Qn)` marker.

## Goal

Restore, in the v1 architecture of native Dev Container files, what v0 offered for reading and writing documents in the terminal workspace: previews of every media, data and archive format in Yazi, a Vim and clipboard workflow, standalone viewers, multi-document LaTeX build and watch, and a read-only browser preview of the built PDFs. The roadmap demo is "a disposable workspace previews a supported file and runs a LaTeX task with bounded fallback behavior".

Four facts shape the design.

1. **Tools are already a Feature.** `tool-catalog@v1` delivers glow, bat, chafa, resvg, poppler, ffmpeg, 7z, csvkit, sqlite3, TeX Live and the rest. This version adds one opt-in Feature, `workspace/preview`, that delivers wiring only: four executables, Yazi files and Vim defaults.
2. **One safe renderer.** Yazi calls one plugin that calls `aibox-preview render` by argument vector. Every format passes the same size, magic, timeout, no-network and output-sanitizing rules, so safety is verified in one place.
3. **LaTeX builds are bounded.** `aibox-tex` validates the project's `customizations.aibox.latex`, builds each document into a private staging directory, publishes atomically and keeps the last good PDF. Without TeX it exits with a fixed code and names the Features to select.
4. **The browser preview is a read-only sidecar.** A static Go server in a scratch image mounts only the cache directory read-only, listens on loopback by default, checks the Host header and loads nothing from the network.

## Frozen contracts

Built on, not changed: operator-interface@v2, tool-catalog@v1, workspace-customization@v1, environment-lifecycle@v2 and, as the dependency that replaces terminal-workspace@v1, terminal-workspace@v2 (co-frozen with V1-12). The Yazi files of this phase are verified Feature assets that the preview part of terminal-workspace@v2 copies into the managed generation through `refresh`; nothing here writes below `~/.config/yazi`, and `interfaces.json` `twV2Needs` lists exactly what this version requires of that part. `interfaces.json` `gaps` lists what they leave open (the preview part, the unverified Yazi pin, looser latex schema, missing catalog entries, unclassified port publication).

## v0 inventory and disposition

`interfaces.json` `v0Disposition` has one row for every v0 behaviour of the preview, editor, clipboard and LaTeX files read from `origin/lts/v0`, with its disposition (preserved, changed, dropped, added), the reason and the requirements that realize it.

## Offline and host verification

Offline journeys (J-PV-01 to J-PV-23) run in the gate image with fake tools and need no engine, network or TeX. Host journeys (J-PV-30 to J-PV-38) run on a disposable linux/amd64 Docker host and record booleans, digests and counts only.

## Trade-offs worth knowing

- **No `security_opt` on the sidecar.** environment-lifecycle@v2 classifies `cap_add`, `security_opt` and `devices` as privileged and refuses the operation outright (LC-074), so the recipe omits `no-new-privileges`. The scratch image has no setuid binary and runs as user 65532 with all capabilities dropped, so little is lost. The cache bind mount still needs one host approval per build, up or rebuild (LC-076, LC-082).
- **Network isolation is a socket filter.** Renderers are started through a re-exec that installs a seccomp filter refusing every socket family but AF_UNIX; it works unprivileged under Docker's default profile. Where it cannot be installed the render still runs and says so.
- **The sidecar image.** The gate builds it and pushes it to the test registry; the recipe always refers to it by digest. Signing and the published `ghcr.io` image arrive with V1-23 (Q5).
- **Port publication is not reviewed by the lifecycle.** Only `aibox-tex check` reports a non-loopback publication (gap G9), and loopback is reachable by every local user of the engine host.
