# Workspace preview: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-13, "Restore previews and LaTeX". It is written on the recommended answer of each owner question (Q1 to Q12, `/home/aibox/worktrees/reviews/v113-owner-questions.md`); requirements that depend on one carry a `(Qn)` marker.

## Goal

Restore, in the v1 architecture of native Dev Container files, what v0 offered for reading and writing documents in the terminal workspace: previews of every media, data and archive format in Yazi, a Vim and clipboard workflow, standalone viewers, multi-document LaTeX build and watch, and a read-only browser preview of the built PDFs. The roadmap demo is "a disposable workspace previews a supported file and runs a LaTeX task with bounded fallback behavior".

Four facts shape the design.

1. **Tools are already a Feature.** `tool-catalog@v1` delivers glow, bat, chafa, resvg, poppler, ffmpeg, 7z, csvkit, sqlite3, TeX Live and the rest. This version adds one opt-in Feature, `workspace/preview`, that delivers wiring only: four executables, Yazi files and Vim defaults.
2. **One safe renderer.** Yazi calls one plugin that calls `aibox-preview render` by argument vector. Every format passes the same size, magic, timeout, no-network and output-sanitizing rules, so safety is verified in one place.
3. **LaTeX builds are bounded.** `aibox-tex` validates the project's `customizations.aibox.latex`, builds each document into a private staging directory, publishes atomically and keeps the last good PDF. Without TeX it exits with a fixed code and names the Features to select.
4. **The browser preview is a read-only sidecar.** A static Go server in a scratch image mounts only the cache directory read-only, listens on loopback by default, checks the Host header and loads nothing from the network.

## Frozen contracts

Built on, not changed: terminal-workspace@v1, operator-interface@v2, tool-catalog@v1, workspace-customization@v1. `interfaces.json` `gaps` lists what they leave open (closed refresh scopes, unverified Yazi pin, looser latex schema, missing catalog entries).

## v0 inventory and disposition

`interfaces.json` `v0Disposition` has one row for every v0 behaviour of the preview, editor, clipboard and LaTeX files read from `origin/lts/v0`, with its disposition (preserved, changed, dropped, added), the reason and the requirements that realize it.

## Offline and host verification

Offline journeys (J-PV-01 to J-PV-23) run in the gate image with fake tools and need no engine, network or TeX. Host journeys (J-PV-30 to J-PV-38) run on a disposable linux/amd64 Docker host and record booleans, digests and counts only.
