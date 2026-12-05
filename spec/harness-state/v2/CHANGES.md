# harness-state@v2: changes from v1

Version 2 corrects the contract defects that the implementation and the
independent verification of V1-10 found in `harness-state@v1` (frozen). Owner
decision of 2026-12-05: "harness-state@v2 now", and for SD-3 "2 MiB
everywhere". This version supersedes v1 in full: it is a complete copy, not a
delta. Requirement and journey IDs are stable; no ID is added, retired or
reused. Wire-format constants (`aibox.harness-state/v1`,
`aibox.harness-merge/v1`) are unchanged, because the formats are unchanged
apart from what is listed here. Six defects are corrected (SD-1 to SD-4, SD-6 and SD-7). SD-5 (the fifteen `.mcp.json` fixtures hidden by `.gitignore`) was fixed after v1's freeze by #538, with the tag moved on the owner's approval. Status is `frozen` after two independent review rounds (2026-12-05); `FREEZE.sha256` lists every file.

## Changes

| SD | Change | Requirements | Journeys | Files |
|---|---|---|---|---|
| SD-1 | `merge-result.schema.json` `files[].harness` lists all twelve identities (adds `aider`, `copilot`, `opencode`, `hermes`, `tau`, `vibe`), so every row that HS-031, `hooks.unsupported` and `mcp.unsupported` require validates. New fixture `fixtures/merge/unsupported-rows.json`, a real run of the product with 24 rows. M11 now orders the `pi` mcp row and the `unsupported` rows. | HS-031, HS-050 | J-HS-02 (b), J-HS-06 (g) | `schemas/merge-result.schema.json`, `fixtures/merge/unsupported-rows.json` (new), `interfaces.json` (M11, `fixtures`), `journeys.md` |
| SD-2 | **Chosen: absent.** For the host-only `cursor`, `binaryPresent` and `binaryVersionMatches` are never present, also with `--probe`. HS-003 (no executable in the container) and the `probe` text ("for each included container harness") confine them to container harnesses, and HS-028 now says so too; a value `false` would claim that a Cursor executable is expected. The probed branch of both schemas requires `binaryPresent` only when `kind` is `container` and forbids both members otherwise. New fixture `fixtures/probe/probed-host-only.json`, indexed in `interfaces.json` `fixtures`. J-HS-02 (b) validates it and (e) rejects a probed `cursor` row with either member and a probed container row without `binaryPresent`; J-HS-07 probes `not-installed-cursor-unknown` and expects no member on the `cursor` row. | HS-003, HS-028 | J-HS-02 (b), (e), J-HS-07 | `schemas/harness-state.schema.json`, `schemas/operation-result.schema.json`, `interfaces.json` (`launcher.commands.plan.probe`, `fixtures`), `requirements.md` (HS-028), `fixtures/probe/probed-host-only.json` (new), `journeys.md` |
| SD-3 | The definition limit is 2 MiB (OPC-110 of `operation-core@v1`), not 1 MiB, for `aibox inspect`, `aibox-harness plan` and `aibox-harness launch`, which read the same definition. The other limits (256 KiB source, 4 MiB native file) are unchanged. J-HS-06 (f) probes a definition of 3 MiB (refused) and one of exactly 2 MiB (accepted). The limit was stated only in HS-097 and J-HS-06 (f); `interfaces.json` and the schemas state none. | HS-097 | J-HS-06 (f) | `requirements.md`, `journeys.md` |
| SD-4 | J-HS-09 (b) names the forbidden package families (as the V1-10 test does: `net`, `net/(http|rpc|smtp|mail|textproto)`, `crypto/(tls|x509|rsa|ecdsa|ed25519|ecdh|dsa)`, `golang.org/x/crypto`, `golang.org/x/net`, docker, moby, containerd, tmux, podman) instead of "cryptography". `crypto/sha256` (HS-032, M5) and the standard-library packages it imports are not forbidden. | HS-032, HS-084 | J-HS-09 (b) | `journeys.md` |
| SD-6 | `example.features` gains `ghcr.io/projectious-work/aibox-features/node/node:1`, before `ai/pi` (`ai/codex` and `ai/pi` require it). The starter's build argument `HARNESS=none` is recorded (`example.buildArgs`) wherever the example is described: HS-114, `interfaces.json` and J-HS-08, which now checks the Feature keys and the Dockerfile. The host journeys publish `node/node` and the copy of the example has six Feature keys. | HS-114, HS-121 | J-HS-08, J-HS-10 (Features paragraph of the host journeys), `hostRun` | `interfaces.json` `example`, `hostRun`, `requirements.md`, `journeys.md` |
| SD-7 (was R33) | Found in V1-10 verification: HS-064's text search (`rm -rf`) forbids a Feature's removal of paths it created, registered or owns. A removal of a path that the script or Feature itself created or owns (build temporary directory, package lists it filled, a path it registered for cleanup, its private install prefix) is not a deletion of state, provided it is no home, mount or `stateDirs` path. J-HS-09 (d) says so, searches also `rm -r -f` and `rm -fr`, and records each allowed line by file and exact text, never by pattern. Included on the integration owner's decision; the owner may veto. | HS-064 | J-HS-09 (d) | `requirements.md`, `journeys.md` |

## Clarifications of existing behaviour (one sentence each)

- **M6, empty array across runs.** "An array that was empty before the run"
  means the state at the start of that run; the merge keeps no record across
  runs, so an array that aibox filled and now empties again is deleted. HS-033
  and M7 concern what is not owned by the run. Touches M6 (`interfaces.json`),
  HS-045, HS-033.
- **M5, pi `-`/`_` rename.** Names are processed in code-point order: when the
  new name sorts before the old one (`a_b` to `a-b`) the first run skips it as
  `name_collision` and removes the old name and the second run adds it; when the
  old name sorts first (`a-b` to `a_b`) one run completes the rename. Touches
  M5 (`interfaces.json`), HS-044, HS-045.
- **HS-091 / CT-093.** Because `data.harnessState` is always present (HS-090),
  the equality of CT-093 with the `settings-and-logging@v1` result holds for
  `data` without `harnessState`. Touches HS-091.
- **HS-118, marker file.** "Nothing else" does not count the marker file
  `/var/lib/aibox-features/<id>/version` that the shared Feature library writes
  for every Feature. Touches HS-118.
- **HS-115 and the version name.** The roadmap names `harness-state@v2` in
  `specs`, and J-HS-08 expects `harness-state@v2` and `harness-state/v2` in the
  path files. This follows from supersession, not from a defect. Touches HS-115,
  J-HS-08.

Text that only says where defects are fixed ("a specification defect fixed in
`harness-state@v2`") now says "the next version of this specification".
Headers, `catalogVersion` and `supersedes` name v2. The `$id` of all six schemas
names v2; the titles of `harness-state` and `operation-result` (the only ones
that carried a version) name v2. The result schema chain is unchanged:
`operation-result.schema.json` = `credential-transfer@v2` plus the optional
`data.harnessState`.

## Deferred (not in v2)

- Placeholder values of `path` and `format` of `unsupported` rows in the merge
  result are still not specified as requirements; the pattern of `path` forbids
  an empty string. The fixture shows `none`, as the product prints, which is an
  observed value. (The row order is specified in M11.)
- Preserving a user's empty array across a fill-and-empty cycle (it would need
  a record that the array pre-existed). v2 only states the present behaviour.
- Fixed texts for warnings, `owners` order and `unsupported` row placeholders
  (implementation readings) remain open.
- `scripts/spec/spec_paths.py`, `scripts/spec/paths.mjs`, the validators and the
  roadmap still name `spec/harness-state/v1`; moving them to v2 belongs to the
  phase after the review and freeze.
- Product and test changes that v2 implies (not part of this specification):
  `internal/harnessstate/probe.go` omits `binaryPresent` and
  `binaryVersionMatches` for host-only identities (SD-2);
  `internal/harnessstate/state.go` `MaxDefinitionBytes` goes from `1 << 20` to
  `2 << 20` and the J-HS-06 (f) test moves from a 2 MiB to a 3 MiB definition
  (SD-3); `tests/acceptance/v1-10/hs10/j_authority.py` searches `rm -r -f` and
  `rm -fr` and keeps its named-family check (SD-4, SD-7); the J-HS-02,
  J-HS-07 and J-HS-08 tests follow the new clauses; the example and the
  roadmap name the v2 paths; the pi rename behaviour already conforms to the M5
  wording (reverse direction verified on the product).
- `find -delete` and other ways to remove files are not searched by J-HS-09 (d);
  the ownership rule limits removals instead.

## Files that differ from v1

- New: `CHANGES.md`, `fixtures/merge/unsupported-rows.json`,
  `fixtures/probe/probed-host-only.json`. Not copied: `FREEZE.sha256`.
- Changed: `SPEC.toml`, `requirements.md`, `interfaces.json`, `journeys.md`,
  `overview.md`, and all six files of `schemas/` (`$id`, title; content for
  `merge-result`, `harness-state` and `operation-result`).

Every other file is byte-identical to v1.
