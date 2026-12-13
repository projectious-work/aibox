# Guidance: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-16. Its companion is `doctor@v1`, whose remediation texts point at the guides defined here.

## Goal

Give a user or a project agent the shortest correct route from "this is what I want to change" to "it works and I can check it". Each guide answers one task, in six fixed sections, within 16 KiB and at most 12 steps. The same text is a public page, an MCP resource and the answer of `get_guide`, so a client without MCP loses nothing.

## What it delivers

- **A catalog of 16 guides and 4 templates.** The five guides of the earlier phases stay as they are. Eleven are new: `doctor`, `features`, `adapt-feature`, `tools`, `themes`, `tmux-header`, `terminal-title`, `audio`, `previews`, `harnesses` and `latex`. Two new templates, `feature` and `local-feature`, give a project a working Feature skeleton. The guides `sidebar`, `review` and `migration` stay reserved for the phases that build those features.
- **Generation and staleness rules.** A guide page is the only source. The generator builds the index and bodies, two runs are byte-identical, and a lint fails the build on a missing section, a size breach, hidden content, an injection phrase, a secret shape, a stale claim (a v0 command or file), an unknown command, flag or URI, or a broken link. Examples that name a project of `examples/` are run against the binary.
- **Retrieval by task.** A fixed set of 16 task queries must rank the expected guide first with a plain lexical ranker, which guards against a manual-style guide hiding the recipe.
- **Adapt a Feature.** A generic recipe of eight steps for copying a Feature of the Tool Feature interface into a project, adding a version with its pinned digests and building without the `aibox` binary. The acceptance test applies the recipe to the live `kubernetes/k9s` source, installs the copy in the Feature harness with a fake downloader, and proves the failure modes. The host journey repeats it with the pinned Dev Container CLI and a real upstream version.

## Gaps against frozen specifications

`interfaces.json` `baseline.gaps` lists them. The main one is GG1: `operator-interface@v3` fixes the shipped and reserved sets of guides and templates. A successor adopts the catalog here. Nothing frozen is edited.

## v0 inventory

v0 had no guide store, only public pages. `interfaces.json` `v0Disposition` maps each v0 page that taught one of these tasks to its guide or drops it.

## Unverified premises

A real upstream release publishes per-architecture checksums, and the pinned Dev Container CLI resolves `./` keys in `dependsOn`. Host journeys record both results instead of assuming them.

## Trade-offs worth knowing

- **Two Feature guides, not one.** Creating a Feature and adapting a copy are different tasks with different files. Chapter 10 names one guide; Q3 records the divergence.
- **The recipe is generic.** `kubernetes/k9s` is the worked example, never part of the rules.
- **Limits are new.** 16 KiB and 12 steps are tighter than the store limits; they keep a guide to one task (Q8).
