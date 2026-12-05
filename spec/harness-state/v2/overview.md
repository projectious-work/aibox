# Harness state: overview (version 2)

This file is not normative. The contract is `requirements.md`,
`interfaces.json`, `journeys.md`, the schemas and the fixtures. This version is
frozen for roadmap phase V1-10, "Preserve harnesses and private state".
It applies the recommended option of every owner question (OQ-1 to OQ-12,
below); it was reviewed in two independent rounds (2026-12-05).

## Version 2

This version supersedes `harness-state@v1` (frozen; see `CHANGES.md`). On
2026-12-05 the owner decided "harness-state@v2 now" to fix the contract
defects that the implementation and the independent verification of V1-10
found (SD-1 to SD-4, SD-6 and SD-7), with "2 MiB everywhere" for SD-3. SD-7
(the wording of HS-064 for removals of self-created paths) was found in the same
verification and is included on the integration owner's decision; the owner is
informed and may veto it. Nothing else changed. Requirement IDs are stable and no ID is added. Decisions:

| # | Decision | Effect |
|---|---|---|
| V2-1 (SD-1) | The merge result may hold rows for every one of the twelve identities. | `merge-result.schema.json` `files[].harness` lists all twelve; `fixtures/merge/unsupported-rows.json`. |
| V2-2 (SD-2) | `binaryPresent` and `binaryVersionMatches` are absent for the host-only `cursor`, because the container has no Cursor executable to probe (HS-003) and a `false` would claim one is expected. | The probed branch of `harness-state.schema.json` and of `operation-result.schema.json` requires `binaryPresent` only for `kind` `container`. |
| V2-3 (SD-3) | One definition limit, 2 MiB, as OPC-110 of `operation-core@v1`. | HS-097, J-HS-06 (f). |
| V2-4 (SD-4) | The forbidden package families of J-HS-09 (b) stay forbidden; the integrity digest `crypto/sha256` and the standard-library packages it imports are allowed. | J-HS-09 (b). |
| V2-5 (SD-6) | The example selects `node/node` and the starter sets `HARNESS=none`. | `example.features`, `example.buildArgs`, HS-114, the host journeys. |
| V2-6 (SD-7, R33) | A removal of a path that the script or Feature created or owns is no state deletion. | HS-064, J-HS-09 (d). |

## Goal

Restore, in the v1 architecture of native Dev Container files, what v0
did with AI harnesses: every harness identity, the choice between installing a
harness and launching it, ordered panes, hooks, MCP files, and login, home and
cache state that survives a rebuild, all without giving any harness authority
over the host. The roadmap demo is "a running disposable workspace shows
selected harnesses and persistent private state without replacing user-owned
files".

Three facts shape the design.

1. **Installation is native.** A harness is installed by selecting its
   Feature (`ai/<id>` of `tool-catalog@v1`). The pinned version is the
   Feature's `version` option. aibox adds no installer.
2. **Launch intent is the only aibox-owned input.** `workspace-customization@v1`
   froze `customizations.aibox.harnesses` at `order` and
   `launch.<name>.enabled`. This version adds no key; it gives those two
   members an exact meaning and an exact result (the plan and the panes).
3. **State is one mount.** A project-scoped home mount (`native-starters@v1`)
   holds every login, configuration and cache. v0 mounted one directory per
   harness from `.aibox-home`; v1 mounts the whole home once, so a harness
   that is disabled, removed or reinstalled finds its state where it left it.

## What V1-10 makes observable

| Observable | How |
|---|---|
| Which harnesses are selected, which are launched, in which pane order | `data.harnessState` of `aibox inspect` / `inspect_workspace` (static, from the definition), and `aibox-harness plan` (same document, plus a probe inside the container) |
| What a pane does for a harness that is requested but missing, not executable or failing | `aibox-harness launch` and its `--dry-run` decision document; the warning line; the fallback shell |
| Hooks and MCP entries of a harness, with owners | `aibox-harness merge` result and the marked entries in the project-scope native files |
| Private state across stop, remove, rebuild, disable | surrogate login files in the home, compared by hash, owner and mode in host journeys |
| No host authority | `authority` in the projection; the container scans of J-HS-15 |

No new operation, error code or MCP tool is added. aibox gets one additive
member in the `inspect` result. The container-local helper `aibox-harness` is
not an operation of `operation-core@v1`.

## Scope

In scope:

- the catalog of twelve identities (eleven container harnesses and host-only Cursor) and the pin source of each (D1, D18);
- install versus launch, the rules that compute panes (D2, D3, D4);
- the launcher: decisions, fallback shell, no silent install (D5, D6);
- hook and MCP files: ownership markers, merge, preservation, refusals (D7 to D10);
- login, home and cache state, retention, no purge (D11, D12);
- no host authority (D13);
- behaviour when a harness is unavailable or upstream changes (D14);
- the example `examples/harnesses`, four documentation pages, the evidence
  format and the host journeys.

## Non-goals

- tmux layouts, status, titles, attention signals and notifications (V1-11);
  this version outputs the ordered `panes` that V1-11 consumes.
- the harness-status sidebar and provider quota (V1-12 to V1-17 as scheduled).
- processkit installation and its MCP and hook entries (V1-15); they use the
  merge of this version with owner `processkit`.
- conversion of v0 configuration and copying v0 state (V1-20); this version
  fixes the target identities and what is retained.
- `emergency` entry (V1-08), doctor findings (V1-16), denial proofs (V1-21),
  target qualification beyond linux/amd64+Docker (V1-22).
- real provider logins, provider quotas and model behaviour.
- credential delivery from the host; that stays `credential-transfer@v2`.
- a package resolver, an installer, a purge command, a volume manager.

## Decisions

Decisions D1 to D17 are the author's design decisions; each can be questioned
in review. Decisions that belong to the owner are OQ-1 to OQ-12 and are
applied as recommended.

| # | Decision | Rationale | Where |
|---|---|---|---|
| D1 | Twelve identities: eleven container harnesses (the nine v0 active ones except `cursor`, plus new `vibe` and new `pi`) and host-only `cursor`. `mistral` is not an identity (converter alias, manual); `openai` maps to `codex`. The pin source is the `version` default of the Feature in `tool-catalog@v1`, except `pi`, whose Feature this version owns (D18); this file keeps a copy that a test compares. | v0 had eleven enum variants with `mistral` but no CLI; the catalog already removed `ai-mistral` and added `ai/vibe`; the owner added `pi` on 2026-12-05. A copy plus a test shows drift. | HS-001 to HS-005, `harnesses` |
| D2 | Installed means "the Feature key is in `features`". It is decided by a pattern that accepts the real registry and the local test registry. | The project definition is the single owner of installation (08); no aibox input duplicates it. | HS-010, `selection.installed` |
| D3 | Launch rules R1 to R9: named, explicit, requested, ordered panes; explicit `enabled` wins over `order`; an unrequested installed harness never launches; an invalid section is ignored whole and reported. | Gives the closed schema a deterministic meaning without a new key; the "ignored whole" rule avoids half-applied partial configuration. | HS-011 to HS-016 |
| D4 | A requested but not installed harness keeps its pane position and starts a shell with a warning. | Pane positions stay stable when one harness is absent; v0 `tool_or_shell` did the same; nothing installs silently. | HS-014, HS-025 |
| D5 | The pane glue is one container-local executable, `aibox-harness`, with three commands (`plan`, `launch`, `merge`). It is not an MCP tool and not an operation. | The harness state needs logic that an agent in the container must be able to run and that must not reach the host; the product keeps no new operations. | `launcher` |
| D6 | The launcher runs a harness only from `/usr/local/bin/<binary>` with no argument and one added variable, then falls back to a shell. | A self-updated copy in the persistent home must not shadow the pinned image version after a rebuild; no argument means no permission-widening flag. | HS-024, HS-027, HS-103 |
| D7 | Merge is project-scope only; it never writes into the home. | Provider login and personal configuration live in the home and are private; project files are the shared, reviewable surface. | `hooks.scope`, `mcp.scope` |
| D8 | Managed entries come from explicit source documents with an owner; V1-10 ships none. | v1 has no `ai.mcp.servers[]` input; processkit (V1-15) and migration (V1-20) need the same mechanism; shipping nothing keeps this phase from owning content it does not own. | HS-040, HS-041 |
| D9 | Ownership is an in-file marker with a SHA-256 of the entry; JSON uses a member, TOML a comment fence, hooks of Cursor a command suffix. A collision, a foreign entry and a user-edited managed entry are skipped, never replaced. | A marker travels with a committed file to teammates; the hash tells "unchanged since written" from "edited by the user" without a side ledger that the home volume might lose. | HS-032, HS-044, `mcp.markers` |
| D10 | Merge supports exactly the v0 targets (MCP: Claude, Cursor, Gemini, Codex, Continue; hooks: Claude, Codex, Gemini, Cursor). Others are reported `unsupported`, visibly. The merge never writes permissions and never registers `aibox`. | v0 parity without inventing unverified provider formats; "an unsupported permission control fails visibly" (AC-HARNESS). | HS-031, HS-042, HS-055, HS-057 |
| D11 | One home mount, no per-harness mount. The state a harness keeps is whatever it writes below the home; `stateDirs` is the declared, documented set. | Simpler than v0 and portable; a mount at the home masks image content, so executables are never in the home. | HS-060, HS-070 |
| D12 | Nothing in aibox deletes state. Disable, Feature removal, rebuild, remove all keep it. There is no purge; the documentation gives the native commands. | 12: "Purge is a separately specified future operation"; v0's `purge_disabled_harness_state` is not carried over; the converter reports it manual. | HS-063, HS-064 |
| D13 | Host journeys use surrogate login canaries, not real credentials. | The journeys must run unattended on a disposable host; a canary also proves that no copy leaks into image, Git, logs or evidence. A real login is an optional human step (OQ-12). | `state.surrogates`, J-HS-11 |
| D14 | Upstream change is handled by exact pins, native build failure, a missing-binary fallback, and a read-only probe that reports shadowing and version drift. | Nothing silently updates; every deviation is visible and none is repaired. | `upstreamChange` |
| D15 | Evidence holds booleans, counts, digests, ids and a short closed list of other fields (commit, engine version, constants, the two UIDs, allowlisted directory names), in `host-run.json`, validated by a schema. | Same discipline as V1-07. | HS-116, `evidence` |
| D16 | `inspect` shows `harnessState` statically; runtime facts come from `aibox-harness plan --probe` in the container. | `inspect` stays read-only and never looks at a running container (V1-06); the local helper may look at its own filesystem. | HS-022, HS-028, HS-090 |
| D17 | The result schema of this version copies that of `credential-transfer@v2` and adds the optional member. | Same supersession mechanism as V1-07 D11 and D20; no `settings-and-logging@v2`. | HS-091 |
| D18 | `ai/pi` is specified here, in `ownedFeatures`, following the conventions of `tool-catalog@v1`, because that catalog is frozen. The next tool-catalog version takes the row over (owned follow-up); this block then becomes informative and the validator test that asserts that the newest registered `tool-catalog` version has no `ai/pi` row is removed with it (it fires when a newer version adds the row). | Keeps the owner decision implementable without unfreezing a spec. The Feature is not a copy of the `ai/codex` pattern: it freezes the whole dependency tree with a committed lockfile and `npm ci --ignore-scripts`, because the date cut-off of the other npm Features (2026-10-29) cannot resolve pi's dependencies, which were published on 2026-12-03. | HS-121, `ownedFeatures` |
| D19 | `inspect_workspace` result chain: this version (credential-transfer@v2 result schema plus `harnessState`) stays the owner of the `inspect_workspace` result. `environment-lifecycle@v1` (V1-08, PR #537), drafted in parallel, adds only the result schemas of its own lifecycle operations. Host journeys here keep using the pinned Dev Container CLI directly, not V1-08 commands. | Avoids two specs owning one result; V1-08 is not a dependency of V1-10. | HS-091, HS-111, HS-119 |
| D20 | `ARG:Commands.Emergency.harness` goes to V1-08 together with `CMD:Commands.Emergency`; this version specifies only the launch path `aibox-harness launch <id>` that the entry reuses (HS-029, no tmux) and adds no requirement for the argument. `environment-lifecycle@v1` assigns the argument to V1-08 as well (its D34, LC-358). | One owner for the recovery entry; the parallel `environment-lifecycle@v1` draft listed the argument under V1-10 without a requirement, which is withdrawn here. | `v0Mapping.commandRows` |
| D21 | A state migration across major versions with a backup and a provider-compatibility check (chapter 12) is out of scope and belongs to V1-20, which has no `specs` entry yet and takes it into its first specification. This version only guarantees that it never deletes or rewrites state. | Migration needs the v0 converter and the interruption-recovery design of V1-20. | `v0Mapping.crossMajorMigration` |
| D22 | v0 re-registered MCP and hooks automatically on sync and start. v1 does not: the merge is explicit (`aibox-harness merge --source`), and V1-10 ships no managed source (HS-041); V1-15 and V1-20 supply sources. | No hidden writes into user-owned files; the deviation from v0 is deliberate (D8). | HS-041, `v0Mapping` |
| D23 | Test seams are not environment names: the shipped `aibox-harness` honours no directory, home or shell override from the environment or flags; offline journeys use a separate `aibox-harness-test` built with a build tag. The only `AIBOX_*` name used is the registered v0 name `AIBOX_AGENT_HARNESS`. | CFG-040 rejects unregistered `AIBOX_*` names, and a production seam would let a project definition redirect the pinned launcher. | HS-007, HS-123 |
| D24 | `workspace/runtime` is specified in `ownedFeatures`: the binary is built from this repository with `-trimpath`, shipped inside the Feature package with `SHA256SUMS` and a release attestation; there is one delivery route for the host journeys. | The Feature is the only owner of the executable (OQ-6); a route that differs between spec text and journeys cannot be tested. | HS-118, `ownedFeatures` |
| D25 | Merge hardening: TOML is parsed as a whole before and after, collisions are decided on the parsed key, the ownership hash covers the whole entry, the marker name must equal the entry key, duplicate markers and a project directory at or below the home refuse the run, and a symbolic link target is never rewritten. | Review round 1 (B4 to B6, N7): the merge must not corrupt or take over user-owned content. | HS-053, HS-124 to HS-126 |

## The projection in one example

For `examples/harnesses` (Features `ai/claude`, `ai/opencode`, `ai/codex`, `ai/pi` and `workspace/runtime`;
`order` `["claude", "opencode"]`; `codex` `enabled` false) the projection
reads: `claude` and `opencode` `launchable` at positions 1 and 2, `codex`
`installed_not_launched` (finding `installed_not_launched`, info), `pi` likewise, `panes`
`["claude", "opencode"]`, `home` `/home/aibox` with a `named_volume` mount and
`persistent` true, `authority` 0. Changing only the Feature list never changes
`panes`; changing only `customizations.aibox.harnesses` never changes the
installed set.

## Boundaries with other phases

| Phase | Boundary |
|---|---|
| V1-04 / V1-05 | provide the home mount, the user, the Features and the pins; V1-10 reads them and does not change them |
| V1-06 | the `inspect` result and its schema chain; this version adds one member |
| V1-07 | credentials are explicit and reviewed; a login is private state; the scan vocabulary is reused |
| V1-08 | not available; host journeys use the pinned CLI and native `docker`; `emergency` is V1-08 |
| V1-11 | consumes `panes`; owns tmux layouts, attention signals and titles |
| V1-15 | processkit uses the merge with owner `processkit` and owns its entries and its hooks |
| V1-17 | the sidebar reads session state; not specified here |
| V1-20 | converts v0 configuration (`ai.*`, `local.mcp`) into Features, `harnesses` and a managed-entries document; copies home state with consent |
| V1-21 | proves denial of host authority by attack; this version only shows absence |
| V1-22 | qualifies further targets |

## Unverified premises (to be settled by the first host run)

Listed in `interfaces.json` `unverifiedPremises`. The two with the most
consequence: the state directories of `opencode` (three XDG paths) and `vibe`
(`~/.vibe`) are taken from vendor documentation, not observed, and the
`_aibox_managed` marker member inside a harness's own file is assumed to be
tolerated. Neither blocks the contract: the first is data that the next
version can correct (the journeys only record what exists); for the second,
a harness that rejects the marker moves to the unsupported list.

## User-facing behaviour and chosen alternatives

- **No harness section, no launch.** A developer who adds `ai/claude` gets a
  `claude` executable and nothing else; the projection says
  `installed_not_launched` with an info finding. Adding
  `"harnesses": {"order": ["claude"]}` starts a pane. (OQ-2 alternatives:
  launch every installed harness; launch the first.)
- **A missing harness never blocks.** A pane that cannot start its harness
  prints one warning line and gives a shell. The container always starts.
- **A personal MCP entry is never replaced.** If the project and a person both
  define `docs-search` in the same file, the person's wins and the merge says so. Across scopes the order is the harness's own: in pi and Claude Code an entry in the project file overrides one of the same name at user scope, and the documentation says so.
- **State is private and sticky.** Disabling a harness does not touch its
  login; deleting state is a native command with a warning, documented, never
  an aibox command.

## Sources

- `docs/product/v1/11-workspace-experience.md`, "Harnesses and durable user
  state (V1-10)"; `12-migration-and-state.md`, "Named environments and
  persistence"; `19-configuration-realization.md`, mapping rows
  `ai.harness*`, `ai.mcp.*`, `apply.*harness*`; `08-native-artifacts.md`,
  "One owner for each setting"; `13-security.md`; `05-acceptance.md`
  AC-HARNESS; `command-disposition.md` (`emergency`); `feature-trace.md`
  F05, F12, F14, F15, F16, F24, F46.
- `ledger/v0-parity/configuration.json` (rows named in `v0Mapping`).
- v0 (`lts/v0`): `cli/src/config.rs` (`AiHarness`, `config_dir`,
  `binary_name`), `runtime_home.rs`, `mcp_registration.rs`,
  `hook_registration.rs`, `harness_commands.rs`, `tmux/layouts.rs`
  (`tool_or_shell`).
- Frozen specifications: `workspace-customization@v1`, `native-starters@v1`,
  `tool-catalog@v1`, `credential-transfer@v2`, `settings-and-logging@v1`,
  `operation-core@v1`.

## Owner decisions (2026-12-05)

The owner decided the twelve questions below on 2026-12-05 and the integration
owner recorded them here.

- OQ-1 accepted with one change: **`pi` is added as an eleventh container
  harness.** It is the pi coding agent, verified by the integration owner on
  2026-12-05: repository https://github.com/earendil-works/pi (formerly
  badlogic/pi-mono); npm package `@earendil-works/pi-coding-agent`, latest
  `1.8.0` (published 2026-12-03), MIT; binary `pi` (`dist/bundle/cli.js`);
  engines `node >=22.19.0`. The old `@mariozechner/pi-coding-agent` stopped at
  0.73.1 and is not used.
- OQ-2 to OQ-12 accepted as recommended (option A), including OQ-6 (the new
  aibox-owned Feature `workspace/runtime`, catalog addition approved) and the
  refusal of merged MCP entries whose command basename is `aibox`
  (HS-055, `operator_endpoint`).
- Because `tool-catalog@v1` is frozen and has no `ai/pi`, this version
  specifies the Feature (`interfaces.json` `ownedFeatures`); the next
  tool-catalog version takes the row over as an owned follow-up (D18).
- Cross-spec: `environment-lifecycle@v1` (V1-08, PR #537) is drafted in
  parallel and adds the result schemas of its own lifecycle operations. The
  `inspect` result chain of this version (credential-transfer@v2 plus
  `harnessState`) stays the owner of the `inspect_workspace` result (D19).

### Facts about pi (from its own repository, at `main`, package 1.8.0)

| Question | Finding | Source |
|---|---|---|
| State and login | Agent directory `~/.pi/agent` (override `PI_CODING_AGENT_DIR`): `auth.json` (API keys and OAuth credentials), `settings.json`, `keybindings.json`, `mcp.json`, `models.json`, `sessions/`, `extensions/`, `skills/`, `prompts/`, `themes/`, `mcp.log`. Project directory `.pi/`. `stateDirs` is therefore `.pi`. | `packages/coding-agent/docs/configuration.md`, `sessions.md`, `mcp.md`; `package.json` `piConfig.configDir` is `.pi` |
| Native MCP | **Yes (differs from the integration owner's expectation).** pi connects to MCP servers natively (stdio and streamable HTTP). User file `~/.pi/agent/mcp.json`, project file `.pi/mcp.json`, the `mcpServers` shape of other clients, `${VAR}` references in `env`/`headers`, unknown members kept at load. Project entries load only after project trust is granted. So `pi` is a supported MCP merge target (project scope, `.pi/mcp.json`). The extension `pi-mcp-adapter` is not needed for 1.8.0. | `docs/mcp.md`, `docs/security.md` ("Resources protected by project trust"); monorepo package `packages/mcp` |
| Hooks | **No hook configuration file.** Lifecycle behaviour is written as TypeScript extensions (`~/.pi/agent/extensions/`, `.pi/extensions/`) that run in the pi process; they are code, not data a merge can own. `pi` is `unsupported` for hooks (visible `no_native_target`). | `docs/extensions.md`, `docs/settings.md` |
| Install | npm global, `engines node >=22.19.0`; the `node/node` Feature offers 22.23.4, 24.22.2 and 26.13.0, all sufficient. | `package.json`; `tool-catalog@v1` `node/node` |

## Owner questions

Every decision that belongs to the owner. The specification is written with
the recommended option applied (marked). "Changes" lists what the other
options would change.

| # | Question | Options | Recommendation and why | Changes per option |
|---|---|---|---|---|
| OQ-1 | Which harnesses are in v1, and which are dropped (v0 parity rows `CFG:ai.harness*`, `CFG:ai.providers`)? | **A.** Ten container harnesses (claude, codex, gemini, aider, continue, copilot, opencode, hermes, tau, vibe) plus host-only cursor (11 at the time of the question; the owner added `pi`, so the applied set is 12 identities: eleven container and host-only cursor); `mistral` dropped as an identity (converter manual), `openai` is an alias. **B.** As A without the new `vibe` (10 identities). **C.** A plus `mistral` kept as a parse-only identity mapped to `vibe`. | **A** (applied). It matches the catalog the owner already decided (`ai/vibe` NEW, `ai-mistral` removed) and the "eleven identities" of chapter 11. | B: remove `vibe` from the identity table, the plan fixtures and HS-001; C: add an alias row, HS-004 changes to "maps to vibe" and the converter must infer a product from another, which A forbids. |
| OQ-2 | Auto-launch default: what starts when a harness is installed and no `harnesses` section exists? | **A.** Nothing; launch is opt-in through `order` or `enabled`. **B.** Every installed harness (v0: default `[claude]`). **C.** The first installed harness. | **A** (applied). "Never equate installed with enabled"; an unauthenticated CLI would otherwise start in every session after a Feature is added; the starters carry no harness Feature by default. | B: rule R3 becomes `requested = explicit, else ordered or installed`, HS-012 and the statuses lose `installed_not_launched`; C: add "first installed in catalog order" to R4, HS-012 changes. |
| OQ-3 | Host targets for the host journeys. | **A.** `linux/amd64` with Docker only (as V1-07). **B.** A plus macOS arm64 Docker Desktop/OrbStack. **C.** A plus Podman. | **A** (applied). Consistent with V1-07 and with V1-22 qualification; the three real Features are amd64-proven; adding targets before V1-22 duplicates its work. | B: add a second row in `targets.hostRuns`, the `host-evidence` `target` enum and the amd64-only premises; C: add engine kind `podman` and rootless variants to `host-evidence`. |
| OQ-4 | Which harness files does the merge support? | **A.** The v0 set: MCP for Claude, Cursor, Gemini, Codex, Continue; hooks for Claude, Codex, Gemini, Cursor; others reported `unsupported`. **B.** A plus MCP for opencode, Copilot, Vibe, Hermes (formats taken from vendor documentation). **C.** MCP only, no hooks. | **A** (applied). Parity without unverified formats; "unsupported" is visible, not silent. | B: add targets and fixtures after verifying each upstream format; C: remove HS-030 to HS-034 and `hooks`. |
| OQ-5 | How are MCP and hook files merged without replacing user-owned files? | **A.** In-file marker with owner and SHA-256; a collision, a foreign entry and an edited managed entry are skipped; unedited managed entries update and are removed with the source. **B.** A side ledger in the home volume. **C.** v0 behaviour: replace the entry of the same name. | **A** (applied). The marker travels with committed files, the hash separates "stale" from "user edited", and it needs no state outside the project; C contradicts "disable collisions rather than replacing personal entries" (chapter 19). | B: markers vanish with a lost home and teammates cannot tell managed from personal; HS-032, HS-044 and the fixtures change; C: M5 becomes "replace", HS-044 and `mcp-claude-collision` change. |
| OQ-6 | How is the local launcher and merge helper delivered? | **A.** A new aibox-owned Feature `workspace/runtime` (catalog addition, shared with V1-11 to V1-14) installing `/usr/local/bin/aibox-harness`. **B.** Local-only subcommands of the `aibox` binary (`aibox harness ...`). **C.** Shell scripts copied by each template. | **A** (applied). Chapter 8: "A Feature packages the local interpreter and assets"; it keeps `aibox` free of new commands and operations; a Feature is the unit that V1-11 will extend. A new owned Feature outside the catalog needs this decision (chapter 19). | B: change command grammar of chapter 3 and `command-disposition`, add `harness` verbs to the CLI, HS-118 and the `launcher.delivery`; C: duplicate logic per template, merge becomes shell and JSON/TOML handling is unreliable. |
| OQ-7 | Does aibox write MCP permissions or approval settings (v0 wrote allow lists)? | **A.** Never; it writes no allow, deny, ask, approval or sandbox member and never widens. **B.** Deny entries only. **C.** v0 parity: allow lists from `[mcp.permissions]`. | **A** (applied). Chapter 19: project values "never authorize host operations"; an unsupported control must fail visibly rather than broaden. The user sets permissions in the harness's own file. | B: add a `deny` list to `managed-entries.schema.json` and per-harness deny shapes; C: needs a project-owned permission input and a grant path that V1-21 would have to defend. |
| OQ-8 | The demo project for V1-10. | **A.** A new example `examples/harnesses`; the roadmap demo `run` changes to it (as V1-07 did). **B.** Extend `examples/customized` through `native-starters@v2`. **C.** Keep `examples/customized`; the demo shows no harness. | **A** (applied). `customized` is bound to `tool-catalog` `selected` by NS-044 and frozen; a new example needs no new version of a frozen spec. | B: a `native-starters@v2` and a `tool-catalog` fixture change; C: the demo expectation cannot be met. |
| OQ-9 | Is `data.harnessState` always present or only with `--effective-config`? | **A.** Always. **B.** Only with `--effective-config`. | **A** (applied). The roadmap demo command has no flag; the member is small and static. | B: change the demo run, HS-090 and J-HS-04; the schema gains `dependentRequired` as V1-07 has. |
| OQ-10 | Cursor. | **A.** Host-only identity: no Feature, no pane; project-scope `.cursor/*` files may be merged. **B.** Drop Cursor. | **A** (applied). Chapter 11 requires host-only Cursor; its project files are ordinary project files. | B: 10 identities, remove `cursor` from `mcp`, `hooks`, HS-003; the v0 row `Cursor` is dropped with owner consent. |
| OQ-11 | Feature publication status of the example references. | **A.** The committed example uses the registry of `tool-catalog@v1`, marked unpublished; host journeys rewrite the prefix to the test registry. **B.** Block the example until V1-05 publication evidence exists. **C.** Use local `./` Features. | **A** (applied). It lets V1-10 proceed; the example is honest about publication. NS-044 ("shall not invent a published reference") is met by the unpublished mark; V1-05 publication, when done, removes it. | B: V1-10 cannot freeze before publication; C: the example no longer shows the catalog Features. |
| OQ-12 | Real login in host journeys. | **A.** Surrogate canaries only. **B.** A human step per harness (as J-CT-14) logs in with an owner-provided account. | **A** (applied). Unattended, no credential handling, and it still proves persistence and absence of leaks. A real login is an optional manual check recorded in evidence as a boolean. | B: add a `Host, human` journey, a human authorization record and a provider-dependent flake risk; AC-HARNESS wording "owner-provided in the correct authority context" would then be met literally. |

## Remaining open points

- **Hook shapes of Codex and Gemini and the Continue per-file document** follow
  v0 and vendor documentation; J-HS-13 checks that the files are well formed
  and merged, and records, but does not assert, that the harness loads them.
- **A read-only mount of `~/.claude.json` (a file, not a directory)**: the
  `claude` stateDirs holds one file entry; a bind mount of a single file is
  not a home mount and is not supported by this version.
- **`/usr/local/bin` ownership**: it is root-owned in the image; a harness
  that tries to self-update there fails; documentation lists the upstream
  switch as information (HS-106).
- **Processkit hook scripts** under `context/`: V1-15 supplies the source
  documents; this version only guarantees the mechanism.

## Review fixes (round 1, 2026-12-05)

Applied from `v110-spec-r1`: B1 `AIBOX_AGENT_HARNESS` and test-only seams
(D23); B2 lockfile install of `ai/pi` with provenance recorded (D18); B3
`workspace/runtime` specified (D24); B4 to B6 merge hardening (D25); B7 closed
evidence fields; B8 permission steps as uid 65534; B9 D20 and D21; B10
`harness_not_in_catalog` reads "not one of `harnesses.order`"; N1/N2 pi facts
in clash detection and docs; N4 newest `tool-catalog` version; N5 Cursor runs
on the host; N7 symlink targets refused; N9 hook event change; N10 RFC 8785;
N11 `none documented`; N12 to N15 journey and text fixes (D22).

## Review

Not reviewed. Reviewers should run the test-ready check of the
specification lifecycle standard: derive every acceptance test from this
version alone, without reading code and without inventing an identifier,
option, default, result field, error code or supported target.

## Approval

Pending owner approval of OQ-1 to OQ-12 (or alternatives) and freeze.
