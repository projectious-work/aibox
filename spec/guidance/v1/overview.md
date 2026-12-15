# Guidance: overview (version 1)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is **frozen** (2026-12-15) for roadmap phase V1-16. Its companion is `doctor@v1`, whose remediation texts point at the guides defined here.

## Goal

Give a user or a project agent the shortest correct route from "this is what I want to change" to "it works and I can check it". Each guide answers one task, in six fixed sections, within 16 KiB and at most 12 steps. The same text is a public page, an MCP resource and the answer of `get_guide`, so a client without MCP loses nothing.

## What it delivers

- **A catalog of 14 guides and 4 templates.** The five guides of the earlier phases stay as they are. Nine are new: `doctor`, `features`, `adapt-feature`, `tools`, `themes`, `tmux-header`, `terminal-title`, `audio` and `harnesses`. Two new templates, `feature` and `local-feature`, give a project a working Feature skeleton. The guides `sidebar`, `review`, `migration`, `latex` and `previews` stay reserved for the phases that build those features (V1-17, V1-18, V1-20 and V1-13).
- **Generation and staleness rules.** A guide page is the only source. The generator builds the index and bodies, two runs are byte-identical, and a lint fails the build on a missing section, a size breach, hidden content, an injection phrase, a secret shape, a stale claim (a v0 command or file), an unknown command, flag or URI, or a broken link. Examples that name a project of `examples/` are run against the binary.
- **Retrieval by task.** A fixed set of 22 task queries (14 written with the titles in view and 8 held-out phrasings) must rank the expected guide first with a plain lexical ranker, which guards against a manual-style guide hiding the recipe.
- **Adapt a Feature.** A generic recipe of eight steps for copying a Feature of the Tool Feature interface into a project, adding a version with its pinned digests and building without the `aibox` binary. The acceptance test applies the recipe to the live `kubernetes/k9s` source, installs the copy in the Feature harness with a fake downloader, and proves the failure modes. The host journey repeats it with the pinned Dev Container CLI and a real upstream version.

## Gaps against frozen specifications

`interfaces.json` `baseline.gaps` lists them. The main one is GG1: `operator-interface@v3` fixes the shipped and reserved sets of guides and templates. `operator-interface@v4`, drafted on this branch and co-frozen, adopts the catalog here. Nothing frozen is edited.

## v0 inventory

v0 had no guide store, only public pages. `interfaces.json` `v0Disposition` maps each v0 page that taught one of these tasks to its guide or drops it.

## Unverified premises

A real upstream release publishes per-architecture checksums, and the pinned Dev Container CLI resolves `./` keys in `dependsOn`. Host journeys record both results instead of assuming them.

## Trade-offs worth knowing

- **Two Feature guides, not one.** Creating a Feature and adapting a copy are different tasks with different files. Chapter 10 names one guide; Q3 records the divergence.
- **The recipe is generic.** `kubernetes/k9s` is the worked example, never part of the rules.
- **Limits are new.** 16 KiB and 12 steps are tighter than the store limits; they keep a guide to one task (Q8).

## Owner questions

All questions were answered A by the owner on 2026-12-15; the contract is written on that option. The text below records the questions and options.

### Q3. One Feature guide or two?

Chapter 10 lists one guide `features`. Creating a Feature from the template and adapting a copy of an existing Feature are different tasks with different files.

- **A (recommended).** Two guides: `features` (create) and `adapt-feature` (adapt a copy). Reason: one guide answers one task, and the retrieval test finds each.
- B. One guide with both tasks. Cost: longer, harder to retrieve, and it exceeds the task size more easily.

Owner answer 2026-12-15: A (accepted as recommended). Marker `(Q3)` in GD-002.

### Q4. Guides for features that are built later

Five guides describe features that other roadmap phases build: `sidebar` (V1-17), `review` (V1-18), `migration` (V1-20), and `previews` and `latex` (V1-13, still planned and not a prerequisite of V1-16). The earlier interface version reserved some of these ids for V1-16.

- **A (recommended).** All five stay reserved and absent. The phase that builds each feature adds its guide. Reason: a guide for a feature that does not exist is false, and its examples cannot be run against the binary.
- B. Make V1-13 a prerequisite of V1-16 and ship `previews` and `latex` now. Cost: V1-16 waits for V1-13; this is a roadmap change.
- C. Ship placeholder guides. Cost: untrue or empty content in the store.

Owner answer 2026-12-15: A (accepted as recommended). Marker `(Q4)` in GD-003.

### Q8. How big may a guide be?

The store allows 64 KiB per guide, which is not a task. All existing guides fit in 6 KiB.

- **A (recommended).** At most 16384 bytes and at most 12 procedure steps per guide (the guide `processkit` has no step rule). Reason: one task per guide and a small context for an agent.
- B. Keep only the store limits. Cost: the lint cannot keep guides task-sized.
- C. Other numbers. Please give them.

Owner answer 2026-12-15: A (accepted as recommended). Marker `(Q8)` in GD-011.

### Decisions taken without a question

- **D-credential.** `credential.source` is part of the operator doctor: chapter 17 requires it. It examines the host sources of credential mounts by stat and access only, never opens them, and reports a source that exists but cannot be read as a fault (`failed`, exit 6). (`doctor@v1` DR-076.)
- **D-generic.** The Adapt a Feature recipe is generic; `kubernetes/k9s` is only the worked example and the acceptance exemplar. aibox stays standalone. (`guidance@v1` GD-050, GD-051.)
- **D-oi4 (was Q9, information only).** `operator-interface@v4` is co-frozen with `doctor@v1` and `guidance@v1`. Its only changes register the command `doctor` and its two tools, adopt the new guide set and state two supersessions for doctor only (the first exit rule of `operation-core@v1` and the fail-fast settings rule CFG-006). Decided by the coordinator under the owner's delegated approval; see `spec/operator-interface/v4/CHANGES.md`.

## Approval

- Frozen 2026-12-15 for V1-16 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `a58c46a3`. Owner answers of 2026-12-15 are recorded in SPEC.toml `decisions`. Co-frozen with operator-interface@v4, doctor@v1 and guidance@v1 in one commit (V1-16). Owner answers of 2026-12-15, all A.
