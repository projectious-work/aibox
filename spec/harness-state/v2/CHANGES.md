# harness-state@v2: changes from v1

Version 2 corrects the contract defects that the implementation and the
independent verification of V1-10 found in `harness-state@v1` (frozen). Owner
decision of 2026-12-05: "harness-state@v2 now", and for SD-3 "2 MiB
everywhere". This version supersedes v1 in full: it is a complete copy, not a
delta. Requirement and journey IDs are stable; no ID is added, retired or
reused. Wire-format constants (`aibox.harness-state/v1`,
`aibox.harness-merge/v1`) are unchanged, because the formats are unchanged
apart from what is listed here. Status is `draft`: not reviewed, not frozen,
no `FREEZE.sha256`.

## Changes

| SD | Change | Requirements | Journeys | Files |
|---|---|---|---|---|
| SD-1 | `merge-result.schema.json` `files[].harness` lists all twelve identities (adds `aider`, `copilot`, `opencode`, `hermes`, `tau`, `vibe`), so every row that HS-031, `hooks.unsupported` and `mcp.unsupported` require validates. New fixture. | HS-031, HS-050 | J-HS-02 (b), J-HS-06 (g) | `schemas/merge-result.schema.json`, `fixtures/merge/unsupported-rows.json` (new), `journeys.md` |
| SD-2 | **Chosen: absent.** For the host-only `cursor`, `binaryPresent` and `binaryVersionMatches` are never present, also with `--probe`. HS-003 (no executable in the container) and HS-028 and the `probe` text ("for each included container harness") already confine them to container harnesses; a value `false` would claim that a Cursor executable is expected. The probed branch of both schemas requires `binaryPresent` only when `kind` is `container` and forbids both members otherwise. New fixture. | HS-003, HS-028 | J-HS-07, J-HS-10 | `schemas/harness-state.schema.json`, `schemas/operation-result.schema.json`, `interfaces.json` `launcher.commands.plan.probe`, `fixtures/probe/probed-host-only.json` (new), `journeys.md` |
| SD-3 | The definition limit of `aibox inspect` is 2 MiB (OPC-110 of `operation-core@v1`), not 1 MiB. The other limits (256 KiB source, 4 MiB native file) are unchanged. J-HS-06 (f) probes a definition of 3 MiB and states that exactly 2 MiB is read. Every place that stated the limit (HS-097 and J-HS-06 (f)) is changed; `interfaces.json` and the schemas state none. | HS-097 | J-HS-06 | `requirements.md`, `journeys.md` |
| SD-4 | J-HS-09 (b) no longer forbids "cryptography" as such: the integrity digest `crypto/sha256` (HS-032, M5) is allowed, while secret handling and encryption packages stay forbidden. | HS-032, HS-084 | J-HS-09 (b) | `journeys.md` |
| SD-6 | `example.features` gains `ghcr.io/projectious-work/aibox-features/node/node:1`, before `ai/pi` (`ai/codex` and `ai/pi` require it). The starter's build argument `HARNESS=none` is recorded (`example.buildArgs`) wherever the example is described: HS-114 and `interfaces.json`. The host journeys publish `node/node` and the copy of the example has six Feature keys. | HS-114, HS-121 | J-HS-08, J-HS-10 to J-HS-17 (Features paragraph, `hostRun`) | `interfaces.json` `example`, `hostRun`, `requirements.md`, `journeys.md` |
| R33 | Wording: a removal of a path that the script or Feature itself created or owns (build temporary directory, package lists it filled, a path it registered for cleanup, its private install prefix) is not a deletion of state, provided it is no home, mount or `stateDirs` path. J-HS-09 (d) says so, searches also the respellings `rm -r -f` and `rm -fr`, and records each allowed line by file and exact text, never by pattern. | HS-064 | J-HS-09 (d) | `requirements.md`, `journeys.md` |

## Clarifications of existing behaviour (one sentence each)

- **M6, empty array across runs.** "An array that was empty before the run"
  means the state at the start of that run; the merge keeps no record across
  runs, so an array that aibox filled and now empties again is deleted. HS-033
  and M7 concern what is not owned by the run. Touches M6 (`interfaces.json`),
  HS-045, HS-033.
- **M5, pi `-`/`_` rename.** When a source renames an owned pi entry between
  `a_b` and `a-b`, the first run removes the old name and skips the new one as
  `name_collision`, and the second run adds it. Touches M5 (`interfaces.json`), HS-044, HS-045.
- **HS-091 / CT-093.** Because `data.harnessState` is always present (HS-090),
  the equality of CT-093 with the `settings-and-logging@v1` result holds for
  `data` without `harnessState`. Touches HS-091.
- **HS-118, marker file.** "Nothing else" does not count the marker file
  `/var/lib/aibox-features/<id>/version` that the shared Feature library writes
  for every Feature. Touches HS-118.
- **HS-115 and the version name.** The roadmap names `harness-state@v2` in
  `specs`. This follows from supersession, not from a defect. Touches HS-115.

Text that only says where defects are fixed ("a specification defect fixed in
`harness-state@v2`") now says "the next version of this specification".
Headers, `catalogVersion`, `supersedes`, and the `$id` and title of the six
schemas name v2; the result schema chain is unchanged:
`operation-result.schema.json` = `credential-transfer@v2` plus the optional
`data.harnessState`.

## Deferred (not in v2)

- Placeholder values of `path` and `format` of `unsupported` and `not_selected`
  rows in the merge result are still not specified; the pattern of `path`
  forbids an empty string. The new fixture shows `none` (as the implementation
  prints), which is a value of the pattern, not a requirement.
- Preserving a user's empty array across a fill-and-empty cycle (it would need
  a record that the array pre-existed). v2 only states the present behaviour.
- Fixed texts for warnings, `owners` order and `unsupported` row placeholders
  (implementation readings) remain open.
- `scripts/spec/spec_paths.py`, `scripts/spec/paths.mjs`, the validators and the
  roadmap still name `spec/harness-state/v1`; moving them to v2 belongs to the
  phase after the review and freeze.
- The product emits `binaryPresent: false` for `cursor`; after SD-2 that is an
  implementation change (omit both members for host-only identities).
- Journey wording widening for other respellings of `rm -rf` (`find -delete`)
  is not attempted; the new rule limits removals by ownership instead.

## Files that differ from v1

- New: `CHANGES.md`, `fixtures/merge/unsupported-rows.json`,
  `fixtures/probe/probed-host-only.json`. Not copied: `FREEZE.sha256`.
- Changed: `SPEC.toml`, `requirements.md`, `interfaces.json`, `journeys.md`,
  `overview.md`, and all six files of `schemas/` (`$id`, title; content for
  `merge-result`, `harness-state` and `operation-result`).

Every other file is byte-identical to v1.
