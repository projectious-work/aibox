# workspace-preview@v2: changes from v1

Version 2 corrects `workspace-preview@v1` (frozen 2026-12-13) after the independent verification round 1 of V1-13 (2026-12-20, `reviews/v113-verify-r1.md`, findings B1 to B4, M1 to M14, minor findings, and the specification defects SD-6 and SD-10 of `dev-notes/V1-13-previews-latex.md`). It supersedes v1 in full: it is a complete copy, not a delta. Requirement and journey IDs are stable; no ID is retired; PV-231 to PV-238 are new, no journey is new. The wire formats (`aibox.preview-*/v1`, `aibox.tex-*/v1`) do not change. The changes are decisions of the integration owner under the owner's delegated approval; they are not answers of the owner, who may veto them. `workspace-preview@v2` was neither merged nor tagged when this was written; `FREEZE.sha256` is recreated after every correction of the unmerged version.

## Changes

| ID | Change | Requirements | Journeys |
|---|---|---|---|
| C-1 | B1: no preview, status bar, linemode or key of the Yazi configuration runs a program that a repository's configuration names (the risk is not accepted, also not because v0 has it). New member `gitSafety` and the command `aibox-preview git-status`: repository discovery by `lstat`, a configuration allowlist (so `filter.*`, `include`, `includeIf`, `core.fsmonitor`, `core.hooksPath`, `core.worktree`, `diff.*`, `credential.*` and every unlisted key refuse), refusal of a `.git` link, a bare repository, `config.worktree`, a foreign owner, an unreadable configuration; git itself runs with the argument prefix of workspace-review@v2, `--ignore-submodules=all`, `GIT_NO_LAZY_FETCH=1`, `GIT_NO_REPLACE_OBJECTS=1` and an environment allowlist; the plugins `git`, `status-git`, `dir-preview` and the keys `g s` and `g c` use only this helper and show the reason of a refusal in one line. | PV-231 new; PV-079 changed | J-PV-08, J-PV-09, J-PV-31 |
| C-2 | M3: `<renderId>` is random per render; `{emptyDir}`, `{out}`, `{outBase}` and `TMPDIR` live in `tmp/<renderId>` and the cache entry is published by rename; the argv goldens carry the literal `<renderId>`. | PV-233 new | J-PV-04, J-PV-07 |
| C-3 | B3, M4: a limit ends the run although a descendant in a new session holds the pipe (closed pipes, `WaitDelay`), no descendant survives where the kernel allows it (child subreaper, scan of own descendants), children die with the parent (`Pdeathsig`), signals stop the tree; the guarantee that cannot be given is stated. | PV-234 new; PV-053, PV-125 changed | J-PV-06, J-PV-15, J-PV-35 |
| C-4 | M9: `latex.validation.allowedOptions` (exact names for latexmk and tectonic) replaces the denylist as the rule; the denylists grow and stay for the record; `optionNormalization` rewritten; 28 invalid and allowed cases. | PV-235 new; PV-129 changed | J-PV-14, J-PV-35 |
| C-5 | m6: `build b a` builds in the given order (one rule in `interfaces.json` and the journeys). | PV-122 changed | J-PV-15 |
| C-6 | M11, PV-035 against PV-059: a path is printed sanitized (class `data`, 1024 bytes) in text output and exact and escaped in JSON (`sandbox.sanitizer.paths`). | PV-232 new; PV-035, PV-059 changed | J-PV-05, J-PV-13, J-PV-18 |
| C-7 | M10: an unknown pixel size or an overflowing one gives `pixel_limit` and the next step of the chain (`limits.unknownPixels`); cases `r08b` to `r08d`. | PV-041 changed | J-PV-04 |
| C-8 | M13: `yaziVersion.rule` states which line of `yazi --version` is read and refuses suffixes and later tokens; terminal-workspace is not edited. | PV-237 new; PV-074 changed | J-PV-23 |
| C-9 | SD-6, SD-10: `feature.pinsRule` (the pins hold the digests of the commit that contains them; the gate rebuilds and compares; building and pushing the sidecar belong to the gate; the host journey corrupts a pins digest; an architecture is verified only where the run checked it); the pins schema gains `checkedArchitectures`. | PV-007 changed | J-PV-02, J-PV-30, J-PV-36 |
| C-10 | M1, M2, M5, M6, M12: regular files only without following links and without blocking, exclusive random temporary names, a lock per document, `EEXIST` accepted for the cache directory; M7, M8, m2: an explicit `--project` wins, a missing or unparsable Compose file is a finding, `cache_unavailable`. | PV-236, PV-238 new | J-PV-15, J-PV-16, J-PV-17, J-PV-19 |
| C-12 | m5: the Host value is exactly `<host>` or `<host>:<port>` with a numeric port (`[::1].evil.example` and `localhost:evil` are refused); five server cases. | none (interfaces.json `previewSite.server`) | J-PV-18 |
| C-11 | New fixtures: `fixtures/git/cases.json` (33 cases), `fixtures/hazards/cases.json` (34 attacks, each with its negative control), `fixtures/yazi/version-cases.json` (11 cases), three render cases, 28 option cases, three invalid pins. | none | J-PV-02, J-PV-04, J-PV-08, J-PV-14, J-PV-23 |

## Files

Outside this directory: `scripts/spec/workspace_preview_reference.py` (`git_decide`, `yazi_version`, the allowlist, `<renderId>`), `scripts/spec/check-preview-fixtures.py` (goldens, hazards check), `scripts/spec/spec_paths.py` (`WORKSPACE_PREVIEW` is version 2, `WORKSPACE_PREVIEW_V1` kept) and `roadmap.yaml` (`specs` of V1-13).

| File | Change |
|---|---|
| `SPEC.toml` | version, predecessor, decisions |
| `overview.md` | version, approval |
| `requirements.md` | PV-007, PV-035, PV-041, PV-053, PV-059, PV-074, PV-079, PV-122, PV-125, PV-129 changed; PV-231 to PV-238 new |
| `interfaces.json` | `gitSafety`, `yaziVersion`, `feature.pinsRule`, `limits.unknownPixels`, `sandbox.renderId`, `sandbox.placeholders`, `sandbox.processes`, `sandbox.sanitizer.paths`, `latex.validation.allowedOptions`, `latex.build.order`, the keys `g s` and `g c`, the plugins `git`, `status-git`, `dir-preview`, the synopsis and exit codes of `aibox-preview`, `findings.pixel_limit` |
| `journeys.md` | J-PV-02, 04, 05, 06, 08, 09, 14, 15, 16, 17, 23, 30, 36 and the Covers lines |
| `schemas/pins.schema.json` | `checkedArchitectures` |
| `fixtures/INDEX.json` | the file list |
| `fixtures/git/cases.json`, `fixtures/git/cases.golden.json` | new |
| `fixtures/hazards/cases.json` | new |
| `fixtures/yazi/version-cases.json`, `fixtures/yazi/version-cases.golden.json` | new |
| `fixtures/yazi/keymap.golden.json` | the keys `g s` and `g c` |
| `fixtures/matrix/render-cases.json`, `fixtures/matrix/render-cases.golden.json` | three cases; `<renderId>` in every argument vector that names `{out}`, `{outBase}` or `{emptyDir}` |
| `fixtures/latex/invalid-cases.json`, `fixtures/latex/invalid-cases.golden.json` | 28 cases |
| `fixtures/server/cases.json`, `fixtures/server/cases.golden.json` | five Host cases (C-12) |
| `fixtures/delivery/pins.verified-example.json` | `checkedArchitectures` for `vim` and the sidecar |
| `fixtures/delivery/invalid/pins-vim-empty-checked-architectures.json`, `fixtures/delivery/invalid/pins-sidecar-no-checked-architectures.json`, `fixtures/delivery/invalid/pins-vim-unknown-architecture.json` | new |
| `schemas/host-evidence.schema.json`, `schemas/latex-config.schema.json`, `schemas/preview-check.schema.json`, `schemas/preview-recipe.schema.json`, `schemas/preview-result.schema.json`, `schemas/preview-site.schema.json`, `schemas/tex-result.schema.json`, `schemas/tex-state.schema.json` | `$id` and title name version 2; no member changes |
| every other file | copied from v1; `workspace-preview@v1` in titles and comments reads `@v2` (`schemas/*.schema.json`, `fixtures/project/.devcontainer/devcontainer.json`, `fixtures/yazi/harness/yazi-stub.lua`) |
