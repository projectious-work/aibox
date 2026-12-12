# processkit integration: overview (version 1)

Non-normative. The requirements, `interfaces.json`, the schemas and the
journeys are the contract; this file gives context, the inventory of what v0
did and the owner questions. Status: **draft**; this version is not frozen.

## Goal

Roadmap phase V1-15 ("Restore optional processkit integration") asks that aibox
install and verify pinned processkit content through supported interfaces,
preserve forks and personal MCP entries, and keep harness-only workspaces
independent. Chapter 11 states the intent ("Processkit is optional ... never
copy its entity engine, write its `context/` directly or regenerate a user's
AGENTS instructions unasked"), chapter 12 the preservation rules, chapter 19 the
configuration mapping and `05-acceptance.md` AC-PK the acceptance outcome:

> Fresh harness-only environment has no mandatory processkit files/services/hooks.
> Enabled integration verifies pinned source/version/hash, compatible fork/source,
> content/user override preservation, custom MCP entries and processkit-owned
> migration/doctor workflows. Missing supported API is a blocking integration
> result. ... Include source changes and same-version manifest changes in tests.

processkit is a separate upstream product (process content: skills, agents,
`AGENTS.md`, MCP entries). Its interface to aibox is not settled upstream. This
version therefore specifies, as the smallest thing aibox needs, an
*upstream interface* (`interfaces.json` `upstreamInterface`: a manifest in the
release archive and a plan/apply installer protocol) and everything on the
aibox side of it. Whether upstream adopts it is owner question Q2 and an
unverified premise; when it does not, the product result is the blocking
`integration_interface_unavailable`, which AC-PK demands.

## What V1-15 makes observable

- A Dev Container Feature `process/processkit` whose presence is the opt-in and
  whose options are the pin (`source`, `version`, `archiveSha256`, an archive
  location, `packages`, `include`, `exclude`, `serving`).
- At image build, a verified, read-only copy of the pinned archive in the image
  and a `pin.json`; a failed verification stops the build.
- A container-local helper `aibox-processkit` (`stage`, `pin`, `plan`, `apply`,
  `entries`, `verify`, `detach`) that never deletes a project file and writes
  no harness file itself.
- A committed lock `.devcontainer/processkit.lock.json` with the pin, the
  selection and the SHA-256 of every installed file.
- Processkit MCP entries and hooks registered only through `aibox-harness
  merge` under owner `processkit`, beside personal entries that are never
  replaced.
- `data.processkit` in the `inspect` and `inspect_workspace` result (static).
- A harness-only workspace with no processkit trace, and a processkit workspace
  without harnesses; the two do not need each other.

## Scope

In: opt-in and independence; options and pins; staging and verification of an
archive; the consumed upstream interface; apply with ownership, preservation
and idempotence; entries and hooks; upgrade, fork and re-pin policy; detach;
verify; the static inspect projection; security reach; documentation and an
example; the v0 mapping and the hand-off to V1-20; offline fixtures and four
host journeys.

## Non-goals

- A processkit entity engine, schema validator, skill catalog, migration
  document writer, doctor or process vocabulary. Processkit owns its own
  `migration`, `doctor` and context-recovery workflows (CMD rows `apply
  migration`, `get/set/apply/delete migration`, `reset context`).
- A gateway daemon or HTTP gateway (v0 `[mcp.gateway]`), MCP permission files,
  per-harness permission generation (harness-state@v2 OQ-7).
- Conversion of v0 projects, v0 snapshots and named environments (V1-20; see
  `migrationHandoff`).
- Verification of signatures or attestations (owner question Q10).
- Doctor findings for processkit (V1-16); the sidebar (V1-17).
- Any new aibox CLI command, operation, MCP tool or error code.
- The aibox repository's own former use of processkit (removed on 2026-11-11);
  it is irrelevant to the product feature.

## What v0 did (inventory)

Read from `origin/lts/v0` (`interfaces.json` `v0Inventory` has the full text).

**Source and pin.** `[processkit]` held `source` (default
`https://github.com/projectious-work/processkit.git`), `version` (default
`unset`, sentinel `latest`), `src_path` (`src`), an optional `branch` that
tracked a moving branch, and `release_asset_url_template`. `[context] mode`
chose `processkit` (the default of `aibox init`) or `harness-only`.

**Fetch and verification.** Priority: branch (git clone), then the release
asset tarball, then the host auto-tarball, then a git clone of the tag. The
release asset was checked against a sibling `.sha256` file *when present*, and
the verified digest was recorded in `aibox.lock` as `release_asset_sha256`;
the auto-tarball and clone paths carried no digest. Fetches were anonymous
(git used the user's credential helper), cached in
`~/.cache/aibox/processkit/<host>/<org>/<name>/<version>/`, and a cache was
valid when `PROVENANCE.toml` was reachable.

**Install paths.** `content_install.rs` mapped the cache to the project:
`context/**` verbatim, `AGENTS.md` rendered with eleven aibox variables into the
project root, `INDEX.md` and `.gitignore.example` into `context/`, the MCP
manifest `context/.processkit-mcp-manifest.json`; it skipped `.processkit/`,
`PROVENANCE.toml`, `FORMAT.md` and `packages/`, and also mapped a legacy v0.7
layout.

**State written.** `aibox.lock [processkit]` (source, version, src_path,
`release_asset_sha256`, `installed_at`, a `v2:` install fingerprint), a verbatim
mirror `context/templates/processkit/<version>/`, and
`context/.processkit-provenance.toml`.

**Who owned what.** processkit-shipped files lived under `context/` as ordinary
project files that a user edits (agent-mutable `config/settings.toml` files were
excluded from the fingerprint); aibox owned `aibox.lock`, the mirror and the
harness files; `AGENTS.md` was rendered once and later reported through
migration documents.

**Upgrade.** `aibox apply` compared the mirror of the locked version, the new
cache and the live tree three ways (Unchanged, ChangedLocallyOnly,
ChangedUpstreamOnly, Conflict, NewUpstream, RemovedUpstream and a stale
variant), never overwrote, never deleted, and wrote Migration documents under
`context/migrations/`. An integrity check (Healthy, MismatchedVersion,
MissingTemplateMirror, MissingProvenance, Stale, NotInstalled) triggered
self-healing reinstalls.

**MCP.** `mcp_registration.rs` read each skill's `mcp/mcp-config.json`, chose a
serving mode (`auto`, `separate`, `stdio`, `daemon`, `aggregate`,
`lazy-aggregate` with host, port and path for the daemon) and merged the result
into `.mcp.json`, `.cursor/mcp.json`, `.gemini/settings.json`,
`.codex/config.toml` and `.continue/mcpServers/<name>.json`. The "managed set"
(processkit servers plus the `[mcp].servers` of `aibox.toml` and
`.aibox-local.toml`) was removed and re-added on each sync, so a personal entry
that carried a managed name was lost; other entries were preserved. aibox held
compile-time lists of mandatory and kernel skills, failed hard on a missing
script path, and generated MCP allow-lists for seven harnesses.

**Compliance, adapters and reset.** `compliance.rs` checked and fixed the
compliance-contract block of `AGENTS.md`, wrote a Cursor rules file and an
Aider `read:` entry; `harness_commands.rs` generated command adapters;
`processkit_deregistration.rs` removed processkit entries from harness files in
harness-only mode, only where aibox could prove it wrote them; `reset.rs`
backed up and then deleted a fixed list that included the whole `context/`,
`AGENTS.md` and `.mcp.json`.

## Preserved, changed, dropped

The table of `interfaces.json` `v0Mapping` has 35 rows, each with the reason.
In short:

| | Items |
|---|---|
| Preserved | `source` (forks), the exact version, package and skill selection (`exclude` wins), context schema version as a compatibility check, "never overwrite user edits", processkit hooks, processkit MCP servers beside personal ones |
| Changed | opt-in by presence of a Feature instead of `[context] mode`; the digest is a required project input checked first instead of a sidecar recorded afterwards; install mapping and rendering belong to the upstream installer; `AGENTS.md` is create-only with three variables; the three-way diff becomes a two-input rule (current, lock, plan) with no migration documents written by aibox; MCP and hook entries use the owner markers of harness-state@v2 and a name collision is skipped, not replaced; serving modes become manifest profiles; vocabulary lists belong to the manifest; a missing script drops one entry instead of failing the run; deregistration becomes `detach` |
| Dropped | `branch`, `latest`, `unset`, `src_path`, `release_asset_url_template`; git clone, auto-tarball and credential-helper fetch; the cache; `context/templates/processkit/` mirror and the provenance files; timestamps in the lock; legacy v0.7 layout; the gateway daemon, host, port, path and lazy-catalog; MCP allow-list generation; the compliance drift fix, Cursor rules and Aider conf writing; generated command adapters; self-healing reinstall; `aibox reset` of `context/`, `AGENTS.md` and `.mcp.json` |

## Decisions

- **D-PK-1 One writer per file class.** The upstream installer writes
  processkit files, `aibox-harness merge` writes harness files,
  `aibox-processkit` writes only the lock. The helper verifies the installer's
  writes (rule A8) instead of trusting them.
- **D-PK-2 The digest is the trust anchor.** v0 trusted a checksum served by the
  same host as the archive. v1 requires the digest in the project definition
  (`13-security.md`: pin and verify) and checks it before extraction.
- **D-PK-3 Staged payload in the image, content in the project.** The archive
  is verified at build and kept read-only in the image; `apply` is explicit and
  offline. This keeps the Feature free of project writes (no lifecycle hook,
  tool-catalog forbiddenMetadata) and makes `verify` and `apply` network-free.
- **D-PK-4 The lock lists digests, not a mirror.** The lock replaces the v0
  mirror of the installed version: it answers "was this file edited since
  install" without a second copy of the upstream tree.
- **D-PK-5 Never delete.** v0 never auto-deleted but `reset` deleted whole
  directories. v1 deletes no project file at all.
- **D-PK-6 Create-only for instruction files.** `AGENTS.md` and provider
  pointers are user instructions; they are created when absent and never
  touched again.
- **D-PK-7 Entries through the merge.** The marker (owner `processkit`, digest
  of the whole entry) of harness-state@v2 separates a stale entry from an
  edited one; V1-15 adds only the source document.
- **D-PK-8 Independence both ways.** The helper and the staged directory exist
  only with the Feature; aibox and `aibox-harness` never depend on them.
- **D-PK-9 Fixtures are synthetic.** The offline journeys use the small product
  `pkfix` and a stand-in installer, because a real processkit release has no
  integration manifest to test against. The real release is a record-only host
  journey (J-PK-15).
- **D-PK-10 Names.** Container-local executable `aibox-processkit`, lock
  `.devcontainer/processkit.lock.json`, staged directory
  `/usr/local/share/aibox/processkit`, owner `processkit` in markers.

## Boundaries with other phases

- **V1-05** (tool catalog): this version adds the Feature `process/processkit`
  as an owned addition and the next tool-catalog version takes the row over;
  Feature conventions and error lines are reused unchanged.
- **V1-10** (harness state): reuses `aibox-harness merge`, markers and
  `plan`; adds nothing to its frozen contract.
- **V1-16** (doctor): processkit doctor findings and effective-configuration
  provenance; this version supplies `verify` and the inspect projection.
- **V1-20** (migration): converts `[processkit]`, `[context]`, `[skills]` and
  personal MCP entries into Feature options and user entries
  (`migrationHandoff`).
- **V1-21** (trust boundary): attack-based proofs; this version states reach
  and the contract check.

## Unverified premises

See `interfaces.json` `unverifiedPremises`. The decisive one: that processkit
upstream publishes `integration.json` and a `processkit.installer/v1`
installer. If it does not, V1-15 can still be accepted with the blocking result
and the fixture-based journeys (owner questions Q12 and N3), which is exactly what
AC-PK describes for a missing supported API.

## Owner questions

Every decision that belongs to the owner. The specification is written with the
recommended option applied (marked) and each dependent requirement carries a
`(Qn)` or `(Nn)` marker. The full text, with plain-language terms and what the
aibox user would see under each option, is kept by the project owner outside the
specification. "Changes" lists what the other options would change.

| # | Question | Options | Recommendation and why | Changes per option |
|---|---|---|---|---|
| Q2 | Who defines the interface between aibox and processkit? (decide first) | **A.** aibox specifies the minimal consumed contract and proposes it upstream. **B.** Built-in mapping of the v0 layout. **C.** Do not freeze until processkit ships one. | **A** (applied). Chapter 11 forbids copying the engine or writing `context/`. Under A no current processkit release installs: every opt-in build fails with `integration_interface_unavailable` until processkit ships the interface. | B: PK-030 to PK-034, `upstreamInterface`, J-PK-04, J-PK-05 and fixtures change; C: the freeze waits. |
| N3 | Is V1-15 done before processkit ships the interface? | **A.** Freeze now; done only with a release that ships it. **B.** Done at the freeze with an announced gap. **C.** Processkit publishes a wrapper archive. | **A**. Otherwise no real release can use the mechanism; with B the docs and release notes announce the gap and V1-20 maps the keys manual. | B: docs, release notes, V1-20 mapping; C: none (a wrapper is another pinned archive). |
| Q1 | Default and scope of processkit. | **A.** Opt-in, off by default. **B.** On by default. **C.** Drop it from v1. | **A**. Chapters 1 and 11 and AC-PK. | B: PK-001, PK-002, PK-009, examples; C: withdrawn. |
| N1 | May the installer write harness skill and command files? | **A.** Namespaced paths in four adapter folders only. **B.** Drop them. **C.** Wait for harness-state v3. | **A**. Keeps AC-PK workflow access without touching merged files. | B/C: `ownedRoots`, PK-145, the v0 mapping row. |
| N2 | Installer authority. | **A.** No network; writes limited to the project and a private `HOME`; the post-run tree comparison. **B.** Full container-user authority. | **A**. The installer is code from the archive. | B: PK-113, PK-033, `installerSandbox`, `security`. |
| N4 | May the installer assume Python? | **A.** Yes, declared in manifest `requires`. **B.** Self-contained only. | **A**. processkit is Python-based. | B: PK-143, manifest `requires`, the example. |
| Q3 | Form of the pin. | **A.** Exact version plus required archive SHA-256. **B.** Version only (v0). **C.** Git commit. | **A**. The only trust anchor independent of the host. | B: PK-012, PK-020, S1; C: git client. |
| Q4 | Forks. | **A.** Another `source`, archive and digest; classified re-pin. **B.** SSH, git and branches (v0). **C.** Registry of forks. | **A**. Keeps forks without moving pins. | B: PK-011, PK-014; C: registry. |
| Q5 | How is the archive located? | **A.** `archiveUrl` or vendored `archive`. **B.** URL template (v0). | **A**. Explicit and verifiable. | B: PK-013, options. |
| Q6 | Upgrade policy. | **A.** Only by editing options and rebuilding. **B.** A resolving command. **C.** Automatic. | **A**. Chapter 13. | B: network command; C: PK-041. |
| Q7 | Edited files, `AGENTS.md`, `CLAUDE.md` and reset. | **A.** Keep edits; `--overwrite PATH`; `AGENTS.md` and `CLAUDE.md` always create-only; no deletion; `detach` deletes the lock only; no reset. **B.** v0 reset and migration documents. **C.** Overwrite with backup. | **A**. Chapter 11. | B: forbidden writes; C: PK-042 to PK-045, PK-081. |
| N5 | Files the user deleted. | **A.** Keep deleted; recreate with `--overwrite`. **B.** Recreate. | **A**. The user's deletion survives upgrades. | B: PK-045, PK-148, A6. |
| N6 | Packages when none is named. | **A.** Manifest `defaultPackages`. **B.** v0 `product`. **C.** None. | **A**. aibox holds no processkit vocabulary. | B: vocabulary in aibox; C: PK-047. |
| N7 | Dropped `AGENTS.md` variables. | **A.** Keep three. **B.** Keep eleven. | **A**. Reproducible output. | B: request variables, PK-005. |
| Q8 | MCP modes, gateway arguments and permissions. | **A-prime.** Stdio entries from profiles; gateway arguments through `servingArgs`; no daemon; no permissions. **A.** Same without `servingArgs`. **B.** Daemon management. **C.** Allow-lists. | **A-prime** (applied). Keeps chapter 19 gateway arguments; aibox starts nothing; HS-057. | A: PK-146 removed; B: processes; C: HS-057. |
| Q9 | Cursor. | **A.** Never write Cursor files. **B.** Explicit opt-in. | **A**. HS-128. | B: PK-065, PK-114. |
| Q10 | Signatures. | **A.** Digest only. **B.** Verify an attestation if present. **C.** Require one. | **A**. None is known. | B: tools in the Feature; C: blocks. |
| Q11 | What does the example install? | **A.** The test product `pkfix`, source set explicitly, docs say so. **B.** Real options, blocked. **C.** No example. | **A**. A working example now. | B: PK-130, J-PK-11, J-PK-12; C: demo unmet. |
| Q12 | Real-release qualification. | **A.** Record-only J-PK-15. **B.** Require a real install. **C.** Fixtures only. | **A**. | B: depends on Q2 and N3; C: PK-029. |
| Q13 | Where the helper lives. | **A.** Separate `aibox-processkit`. **B.** In `aibox-harness`. **C.** In `aibox`. | **A**. Independence both ways. | B: reopens harness-state; C: PK-006. |
| Q14 | Location of the lock. | **A.** `.devcontainer/processkit.lock.json`. **B.** Project root. **C.** Inside `context/`. | **A**. | B: PK-050; C: writes in processkit's tree. |

## Remaining open points

- Whether the package and skill selection should also be mirrored in processkit's
  own configuration file once upstream defines one (the options are the only
  carrier in this version).
- A Windows-style or archive format other than tar is not specified.
- The behaviour of a harness when it finds a `_aibox_managed` marker in a
  processkit-owned entry is the premise of harness-state@v2.

## Sources

`docs/product/v1/11-workspace-experience.md`, `12-migration-and-state.md`,
`19-configuration-realization.md`, `01-product.md` (R-BOUNDARY),
`08-native-artifacts.md`, `13-security.md`, `05-acceptance.md` (AC-PK),
`command-disposition.md`, `feature-trace.md` (F02, F07, F15, F17),
`20-personas-and-user-stories.md` (US-08); `ledger/v0-parity/configuration.json`;
`spec/harness-state/v2`, `spec/tool-catalog/v1`,
`spec/workspace-customization/v1`, `spec/settings-and-logging/v1`,
`spec/operation-core/v1`, `spec/credential-transfer/v2`; the `lts/v0` sources
listed in `interfaces.json` `v0Inventory`.
