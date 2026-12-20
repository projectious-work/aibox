# Workspace preview: overview (version 3)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is **frozen** (2026-12-20) and supersedes `workspace-preview@v2` in full (a complete copy with the corrections of `CHANGES.md`; v1 and v2 stay frozen and tagged) for roadmap phase V1-13, "Restore previews and LaTeX". The owner answered every question (Q1 to Q15) on 2026-12-13, all as recommended and Q5 with option C (table below); requirements that depend on one carry a `(Qn)` marker.

## Goal

Restore, in the v1 architecture of native Dev Container files, what v0 offered for reading and writing documents in the terminal workspace: previews of every media, data and archive format in Yazi, a Vim and clipboard workflow, standalone viewers, multi-document LaTeX build and watch, and a read-only browser preview of the built PDFs. The roadmap demo is "a disposable workspace previews a supported file and runs a LaTeX task with bounded fallback behavior".

Four facts shape the design.

1. **Tools are already a Feature.** `tool-catalog@v1` delivers glow, bat, chafa, resvg, poppler, ffmpeg, 7z, csvkit, sqlite3, TeX Live and the rest. This version adds one opt-in Feature, `workspace/preview`, that delivers wiring only: four executables, Yazi files and Vim defaults.
2. **One safe renderer.** Yazi calls one plugin that calls `aibox-preview render` by argument vector. Every format passes the same size, magic, timeout, no-network and output-sanitizing rules, so safety is verified in one place.
3. **LaTeX builds are bounded.** `aibox-tex` validates the project's `customizations.aibox.latex`, builds each document into a private staging directory, publishes atomically and keeps the last good PDF. Without TeX it exits with a fixed code and names the Features to select.
4. **The browser preview is a read-only sidecar.** A static Go server in a scratch image mounts only the cache directory read-only, listens on loopback by default, checks the Host header and loads nothing from the network.

## Frozen contracts

Built on, not changed: operator-interface@v4, workspace-theme@v1, tool-catalog@v1, workspace-customization@v1, environment-lifecycle@v2 and, as the dependency that replaces terminal-workspace@v1, terminal-workspace@v3 (frozen). The Yazi files of this phase are verified Feature assets that the preview part of terminal-workspace@v3 copies into the managed generation through `refresh`; nothing here writes below `~/.config/yazi`, as TW-290 to TW-292 of terminal-workspace@v3 define it (`interfaces.json` `terminalWorkspaceV2`). `interfaces.json` `gaps` lists what they leave open (the preview part, the unverified Yazi pin, looser latex schema, missing catalog entries, unclassified port publication).

## v0 inventory and disposition

`interfaces.json` `v0Disposition` has one row for every v0 behaviour of the preview, editor, clipboard and LaTeX files read from `origin/lts/v0`, with its disposition (preserved, changed, dropped, added), the reason and the requirements that realize it.

## Offline and host verification

Offline journeys (J-PV-01 to J-PV-23) run in the gate image with fake tools and need no engine, network or TeX. Host journeys (J-PV-30 to J-PV-38) run on a disposable linux/amd64 Docker host and record booleans, digests and counts only.

## Trade-offs worth knowing

- **No `security_opt` on the sidecar.** environment-lifecycle@v2 classifies `cap_add`, `security_opt` and `devices` as privileged and refuses the operation outright (LC-074), so the recipe omits `no-new-privileges`. The scratch image has no setuid binary and runs as user 65532 with all capabilities dropped, so little is lost. The cache bind mount still needs one host approval per build, up or rebuild (LC-076, LC-082).
- **Network isolation is a socket filter.** Renderers are started through a re-exec that installs a seccomp filter refusing every socket family but AF_UNIX; it works unprivileged under Docker's default profile. Where it cannot be installed the render still runs and says so.
- **The sidecar image.** The gate builds it and pushes it to the test registry; the recipe always refers to it by digest. Signing and the published `ghcr.io` image arrive with V1-23 (Q5).
- **Port publication is not reviewed by the lifecycle.** Only `aibox-tex check` reports a non-loopback publication (gap G9), and loopback is reachable by every local user of the engine host.

## Owner decisions (2026-12-13)

| Q | Decision | Answer |
|---|---|---|
| Q1 | one Feature `workspace/preview` for the whole phase | A |
| Q2 | browser preview published on host loopback only by default | A |
| Q3 | no authentication (loopback, Host and cross-site checks) | A |
| Q4 | the browser's own PDF viewer in an iframe | A |
| Q5 | test-registry digest built in V1-13; `ghcr.io` publication and signing in V1-23 | C |
| Q6 | `-no-shell-escape` unless the project enables escape; bypass options forbidden | A |
| Q7 | host journeys on a disposable linux/amd64 Docker host only | A |
| Q8 | no TeX Live beyond the catalog Features | A |
| Q9 | tmux buffer, else one OSC 52 write; no desktop clipboard program | A |
| Q10 | new `examples/preview` and the demo path changes to it | A |
| Q11 | Yazi files are the preview part of terminal-workspace@v3 | A |
| Q12 | `examples/preview` is the first Compose example (no `security_opt`, one approval per build, up or rebuild) | A |
| Q13 | published host port chosen per project, default 8765 | A |
| Q14 | `xdg-open` shim and `inputrc` bindings dropped as a recorded decision | A |
| Q15 | tectonic downloads nothing (`--only-cached`) | A |
| R1 | V1-13 delivers the follow-the-theme part handed over by workspace-theme@v1 TH-038: Vim `background` from `theme/selection.json` (dark fallback) and bat previews with `--theme=ansi`; no colour scheme file (decided under the owner's delegated approval after review round 2, 2026-12-13) | (a) |

## Approval

- **Version 3:** frozen 2026-12-20 for V1-13 under the owner's delegated approval (2026-12-04) after the independent verification round 2 (`reviews/v113-verify-r2.md`). The corrections are decisions of the integration owner, not answers of the owner (list in `CHANGES.md` and in the section Decisions); the owner may veto. The owner answers of version 1 and the decision R1 stand unchanged.

- **Version 2:** frozen 2026-12-20 for V1-13 under the owner's delegated approval (2026-12-04) after the independent verification round 1 (`reviews/v113-verify-r1.md`). The corrections are decisions of the integration owner, not answers of the owner (list in `CHANGES.md` and `SPEC.toml` `decisions`); the owner may veto. Version 1's owner answers Q1 to Q15 and the decision R1 stand unchanged.

- Frozen 2026-12-13 for V1-13 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `3944b0e1`. Owner answers of 2026-12-13 are recorded in SPEC.toml `decisions`. Built on the frozen terminal-workspace@v3 preview part (TW-290 to TW-292). Owner answers Q1-Q15 of 2026-12-13 (Q5 option C); integration-owner decision R1 (Vim background and bat --theme=ansi follow the theme).

## Decisions

The decisions of the owner (Q1 to Q15, R1) and of the integration owner under the owner's delegated approval of 2026-12-04 (not answers of the owner) that this version rests on:

- Q1 (A), owner answer 2026-12-13: one Feature workspace/preview, no separate tex/latex Feature
- Q2 (A), owner answer 2026-12-13: the browser preview is published on host loopback only by default
- Q3 (A), owner answer 2026-12-13: no authentication; loopback, Host and cross-site checks, read-only cache mount
- Q4 (A), owner answer 2026-12-13: the viewer page frames the browser's own PDF viewer
- Q5 (C), owner answer 2026-12-13: a test-registry digest in V1-13; ghcr.io publication and signing in V1-23
- Q6 (A), owner answer 2026-12-13: -no-shell-escape unless the project enables escape; bypass options forbidden
- Q7 (A), owner answer 2026-12-13: host journeys on a disposable linux/amd64 Docker host only
- Q8 (A), owner answer 2026-12-13: no TeX Live beyond the tool-catalog@v1 latex Features
- Q9 (A), owner answer 2026-12-13: tmux buffer, else one OSC 52 write; no desktop clipboard program
- Q10 (A), owner answer 2026-12-13: new example examples/preview; the roadmap demo path changes to it
- Q11 (A), owner answer 2026-12-13: the Yazi files are the preview part of terminal-workspace@v2
- Q12 (A), owner answer 2026-12-13: examples/preview is the first Compose example
- Q13 (A), owner answer 2026-12-13: published host port chosen per project, default 8765
- Q14 (A), owner answer 2026-12-13: xdg-open shim and inputrc bindings dropped as a recorded decision
- Q15 (A), owner answer 2026-12-13: tectonic downloads nothing (--only-cached)
- R1 (a), delegated approval 2026-12-13 after review round 2: Vim background follows theme/selection.json and bat previews use --theme=ansi; no colour scheme file
- decision of the integration owner under the owner's delegated approval (2026-12-04), 2026-12-20, not an answer of the owner: B1, no preview, status bar, linemode or key of the Yazi configuration may run a program that a repository's own configuration names; the risk is not accepted, also not because v0 has it; one helper `aibox-preview git-status` with a configuration allowlist, no git where the repository cannot be read safely, and a visible one-line reason (PV-231, gitSafety)
- decision of the integration owner under the owner's delegated approval, 2026-12-20, not an answer of the owner: M3, tmp/<renderId> unique per render and atomic publication of the cache entry, so that parallel renders of one file all succeed (PV-233, sandbox.renderId, goldens)
- decision of the integration owner under the owner's delegated approval, 2026-12-20, not an answer of the owner: B3 and M4, a time limit ends the run at the limit although a descendant holds the pipe, no descendant survives where the kernel allows it, children die with their parent (PV-234, sandbox.processes)
- decision of the integration owner under the owner's delegated approval, 2026-12-20, not an answer of the owner: M9, an allowlist of latexmk and tectonic options replaces the denylist (PV-235, latex.validation.allowedOptions)
- decision of the integration owner under the owner's delegated approval, 2026-12-20, not an answer of the owner: m6 `build b a` builds in the given order; M11 a path is printed sanitized in text output and escaped in JSON (PV-122, PV-232, PV-035 against PV-059); M10 an unknown pixel size gives the card (PV-041); M13 the exact Yazi version rule of this contract (PV-237)
- decision of the integration owner under the owner's delegated approval, 2026-12-20, not an answer of the owner: SD-6 and SD-10, pins.json holds the digests of the commit that contains it, the gate rebuilds and compares, the build and push of the sidecar image belong to the gate and not to a journey, the host journey corrupts a pins digest, an architecture is verified only where the run checked it (PV-007, feature.pinsRule, checkedArchitectures)
- decision of the integration owner under the owner's delegated approval of 2026-12-04, 2026-12-20, not an answer of the owner: F7, this contract has no Yazi version rule of its own; the observed version is the one of terminal-workspace@v3 TW-290; PV-237 keeps its ID and says so; known limit: `26.9.1-nightly` counts as 26.9.1; `aibox-preview check` compares no yaziPin
- decision of the integration owner under the owner's delegated approval of 2026-12-04, 2026-12-20, not an answer of the owner: F8, ordinary repositories must work: the allowlist grows by keys and families that cannot name a program that git status runs, core.fsmonitor and core.hooksPath stand because the command line overrides them (marker test), linked worktrees and submodule directories are resolved by lstat with owner checks and the same allowlist for the common configuration and config.worktree, and git runs with --git-dir and --work-tree; unknown keys, filter, include, diff, textconv, credential and alias keys stay refused
- decision of the integration owner under the owner's delegated approval of 2026-12-04, 2026-12-20, not an answer of the owner: F1 and F16, the cleanup never signals a process that existed before the command started its first child nor a descendant of one, a process is identified by id and start time, and where /proc is not the own PID namespace nothing is scanned
- decision of the integration owner under the owner's delegated approval of 2026-12-04, 2026-12-20, not an answer of the owner: F15, the wait for a document lock counts against --timeout, a wait of more than 2 seconds shows one line, clean takes the same lock
- decision of the integration owner under the owner's delegated approval of 2026-12-04, 2026-12-20, not an answer of the owner: text corrections of the open points of V1-13 (baseline versions, git prefix, difference to workspace-review about filter drivers, chafa pixel check, Containerfile path, tectonic without a catalog Feature, index digest, vim architecture)
