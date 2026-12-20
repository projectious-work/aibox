# Harness state: requirements (version 2)

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go
executable (`aibox inspect` and `mcp serve`). "`aibox-harness`" means the
container-local executable of `interfaces.json` `launcher`. "Native tool"
means the upstream Dev Container CLI, Docker, Compose, a harness itself or the
Feature installers of `tool-catalog@v1`, which aibox never wraps in V1-10.
Names in `code` refer to `interfaces.json` unless a file is named. IDs are
never reused.

## Precedence and reading rules

- `interfaces.json` and the schemas prevail over this file and over
  `journeys.md`. A difference is a specification defect fixed in
  the next version of this specification.
- Column **Source** names the part of the v1 product description (or the
  ledger) that a requirement restates or tightens: **11** is
  `docs/product/v1/11-workspace-experience.md` "Harnesses and durable user
  state"; **12** is `12-migration-and-state.md` "Named environments and
  persistence"; **19** is `19-configuration-realization.md`; **08** is
  `08-native-artifacts.md`; **13** is `13-security.md`; **AC-HARNESS** is
  `05-acceptance.md`; **F12**, **F14**, **F15**, **F16** are rows of
  `feature-trace.md`; **CFG** names rows of `ledger/v0-parity/configuration.json`;
  **v0** names the `lts/v0` implementation (`cli/src/config.rs`,
  `runtime_home.rs`, `mcp_registration.rs`, `hook_registration.rs`,
  `tmux/layouts.rs`). **Owner** means a decision of this version's owner
  questions (`overview.md`, "Owner questions"), applied as recommended.
- Column **Verified by** names a journey of `journeys.md`. **C** means a
  component test only; the reason is given.
- This version applies the recommended option of every owner question OQ-1 to
  OQ-12. A requirement marked *(OQ-n)* changes if the owner picks another
  option; `overview.md` lists what changes.
- Qualification covers `linux/amd64` with Docker only (`targets.qualified`,
  OQ-3). Every other target is untested until V1-22.
- V1-08 (lifecycle commands) is not available. No requirement of this version
  needs `build`, `up`, `exec`, `stop`, `remove` or `rebuild` of aibox; host
  journeys use the pinned Dev Container CLI and native `docker` (HS-119).
- Frozen contracts that this version builds on and never contradicts:
  `workspace-customization@v1` (the `harnesses` section keeps exactly
  `order` and `launch.<name>.enabled`), `native-starters@v1` (user, home,
  home mount, pinned CLI), `tool-catalog@v1` (Features, pins),
  `credential-transfer@v2` (logins are private state, never a host credential
  copy), `settings-and-logging@v1` (inspect result and redaction) and
  `operation-core@v1` (operations and envelope; none added).

## Catalog and identity

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-001 | aibox and `aibox-harness` shall recognise exactly the twelve harness identities of `harnesses.identities` (`claude`, `codex`, `gemini`, `aider`, `continue`, `cursor`, `copilot`, `opencode`, `hermes`, `tau`, `vibe`, `pi`), each with the kind, Feature id, executable name and state directories listed there. | 11 ("existing eleven harness identities, including host-only Cursor"; `pi` added by the owner on 2026-12-05); F14; Owner OQ-1 | J-HS-01, J-HS-03 |
| HS-002 | The pinned version of each container harness shall be the default and only enum value of the `version` option of its Feature in `tool-catalog@v1` `catalog/v1-05-features.json` (for `pi`, which that frozen catalog lacks, of the Feature in `interfaces.json` `ownedFeatures`); this version shall follow no "latest" tag. | 08 (install/version is native); 19 (`ai.harness.<id>.install/version`) | J-HS-01 |
| HS-003 | `cursor` shall be a host-only identity: it shall have no Feature, no executable in the container, no pane and no pinned version, and no document or output shall claim an in-container Cursor CLI. | 11 ("host-only Cursor"; "no fictional in-container CLI") | J-HS-03, J-HS-08 |
| HS-004 | The v0 identity `mistral` shall not be a v1 identity; the v0 alias `openai` shall map to `codex`; `vibe` shall be a v1 identity that no v0 value is converted to by inference. | 19; CFG `ai.harnesses[].harness`; Owner OQ-1 | J-HS-01 |
| HS-005 | Every row of `ledger/v0-parity/configuration.json` that is listed in `v0Mapping.rowGroups` shall exist, shall appear in exactly one group, and its group shall name the owning phase; the rows of the groups `selection`, `retention`, `mcpServers` and `authorityRequests` shall cover every `CFG:ai.harness*`, `CFG:ai.providers`, `CFG:ai.model_providers`, `CFG:apply.*harness*`, `CFG:*mcp.servers[]*` and harness or MCP `execution`/`permissions` row. | F12; F14; F15; F16; CFG rows | J-HS-01 |
| HS-006 | `harnesses.identities[].stateDirs` shall list, for each container harness, the home-relative paths in which its provider keeps login, configuration and state, and shall list none for `cursor`. | 11 ("Preserve each provider's own login/config/state directory"); v0 `config_dir()` | J-HS-01, J-HS-11 |
| HS-007 | aibox shall add no member to `customizations.aibox` and to the process settings of `settings-and-logging@v1`, and no Feature option, for harness selection, launch, state, MCP, hooks or permissions beyond `harnesses.order` and `harnesses.launch.<name>.enabled` of `workspace-customization@v1`, and no `AIBOX_*` environment name beyond the registered `AIBOX_AGENT_HARNESS` (the v0 `ENV` row; CFG-040 of `settings-and-logging@v1` rejects unregistered names). | 08 ("Never duplicate an authoritative value"); WC-003, WC-013 | J-HS-02 |

## Installation versus launch

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-010 | A harness shall be installed if and only if the `features` member of the merged `devcontainer.json` holds a key that matches `selection.installed.featureKeyPattern` for its id; installation shall not depend on `customizations.aibox`. | 11 ("Never equate installed with enabled"); 08 (one owner for each setting) | J-HS-03 |
| HS-011 | Launch intent shall come only from `customizations.aibox.harnesses`, and shall be computed by rules R1 to R9 of `selection.launch.rules`. | 19 (`ai.harness_order`, enabled list); WC-013 | J-HS-03 |
| HS-012 | Where `customizations.aibox.harnesses` is absent, aibox shall start no harness: no named harness, no pane and no launch; installing a Feature shall not make a harness launch. *(OQ-2)* | 11; F14 ("Harness enable without install, ordered launch"); Owner OQ-2 | J-HS-03, J-HS-07 |
| HS-013 | While a harness is named with `launch.<id>.enabled` false, aibox shall never put it in `panes`, even when it is in `order`, and shall report `order_entry_disabled` when it is in `order`. | F14; R3 | J-HS-03 |
| HS-014 | Where a harness is requested and its Feature is not selected, aibox shall keep its pane position, shall give it status `requested_not_installed`, and shall report `launch_requested_not_installed`; it shall not install the harness. | 11 ("reports a scoped warning; it must not silently install"); F14 | J-HS-03, J-HS-07 |
| HS-015 | Where a Feature is selected with a `version` option other than the pin, aibox shall report `version_unsupported` and set `selectedVersion` to null, and shall echo no other Feature option. | 19 (per-tool rule); `tool-catalog@v1` `inspection` | J-HS-03 |
| HS-016 | Where `harnesses` does not match the schema of `workspace-customization@v1`, aibox shall ignore the whole section, report `launch_config_invalid` and neither repair nor rewrite the file. | WC-011, WC-015 | J-HS-03 |
| HS-017 | Where an id of `order` or `launch` fails `harnesses.idPattern` or is not in the catalog, aibox shall ignore it and report `harness_invalid_id` or `harness_not_in_catalog` once, without echoing the id. | 13 (bounded, sanitized rendering); settings-and-logging redaction | J-HS-03, J-HS-04 |
| HS-018 | aibox and `aibox-harness` shall not install, download, update, authenticate or configure a harness as a side effect of `inspect`, `plan`, `launch`, `merge` or `mcp serve`. | 11 ("must not silently install, authenticate or grant host access") | J-HS-07, J-HS-09 |

## Launch plan and ordered panes

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-020 | The harness state projection shall validate against `schemas/harness-state.schema.json` and shall hold, for every installed or named harness in catalog order, the status of `selection.statuses`, the Feature selection, the launch fields (`enabled`, `ordered`, `requested`, `position`) and `stateDirs`, and, for the project, `panes`, `home`, `authority` and `findings`. | F14; AC-HARNESS | J-HS-02, J-HS-03 |
| HS-021 | `panes` shall list the requested container harnesses: those of `order` in `order` sequence, then the remaining requested ones in catalog order, without a duplicate and never `cursor`; each entry's `launch.position` shall be its 1-based index in `panes`. | F14; F18 ("ordered harnesses"); 11 | J-HS-03 |
| HS-022 | `aibox-harness plan --format json` without `--probe` shall print a document equal, after canonical re-serialization (RFC 8785 JSON Canonicalization Scheme), to `data.harnessState` of `aibox inspect --context local --project DIR --format json` for the same definition. | F14 | J-HS-03 |
| HS-023 | `aibox-harness launch ID --dry-run --format json` shall print a document that validates against `schemas/launch-decision.schema.json` and applies the `launchSemantics.decision` list in order. | 11 ("A harness launcher checks binary presence and configuration") | J-HS-07 |
| HS-024 | When the decision is `exec`, `aibox-harness launch` shall run the single path `binDir/<binary>` as a child with no argument, the inherited environment plus `AIBOX_AGENT_HARNESS=<id>`, inherited standard streams and the current directory, and shall afterwards start the fallback shell. | v0 `tool_or_shell`; 11 | J-HS-07, J-HS-14 |
| HS-025 | When the decision is `shell_fallback`, `aibox-harness launch` shall print the warning line of the reason and replace itself with the shell of `launchSemantics.shellFallback`; the container shall start and the other panes shall be unaffected. | 11 ("restores a normal shell when no harness is selected or a selected harness fails") | J-HS-07, J-HS-14 |
| HS-026 | A warning line shall have the format of `launcher.warningLine`, shall be at most 300 characters, and shall hold no path, environment value, file content or credential. | 11; 13 (redaction) | J-HS-07 |
| HS-027 | `aibox-harness` shall not do any of `launchSemantics.neverDoes`, and in particular shall run no harness with an argument and shall search no directory other than `binDir`. | 11; 13 | J-HS-07 |
| HS-028 | Where `--probe` is given, `aibox-harness plan` shall set `probed` true, add the `probe` object and, for each included container harness only (never for the host-only `cursor`), `binaryPresent` and `binaryVersionMatches`, and add only the probe findings; the probe shall be read-only apart from running `--version` once per present harness under the limits of `launcher.commands.plan.probe`. | AC-HARNESS (startup) | J-HS-07, J-HS-10 |
| HS-029 | `aibox-harness launch` shall depend on no tmux server, no Yazi and no status plugin; a missing tmux shall not change any decision. | 11 ("Recovery entry bypasses tmux"); F05 (path only) | J-HS-07 |
| HS-123 | The shipped `aibox-harness` shall read no directory, home or shell override from its environment or its flags: it shall ignore every `AIBOX_HARNESS_*` name and reject `--test-bin-dir`, `--test-home` and `--test-shell` as unknown options with exit 2. Offline journeys shall use the separate executable `aibox-harness-test` (build tag `harnesstest`), which adds exactly those three flags and is never shipped, installed or published (`launcher.testSeams`). | CFG-040 of `settings-and-logging@v1` (registered `AIBOX_*` names only); 13 (project input is untrusted) | J-HS-07, J-HS-14 |

## Hooks

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-030 | `aibox-harness merge --kind hooks` shall write hook entries only into the project files of `hooks.supported` (`claude`, `codex`, `gemini`, `cursor`) in their shapes, accept only the events listed for the harness, and skip any other event with reason `unsupported_event`. | F14; v0 `hook_registration.rs`; 11 ("Per-harness hooks ... merged only through each provider's supported file format") | J-HS-05 |
| HS-031 | Where a selected harness has no hook target (`hooks.unsupported`), the merge shall report one file element with action `unsupported` and reason `no_native_target`, shall exit 0 unless the harness was named with `--harness` (then 2), and shall create no file. | AC-HARNESS ("never claimed uniform"; "fails visibly") | J-HS-06 |
| HS-032 | Each hook entry written shall carry the ownership marker of `hooks.shapes` with the owner, the entry name and the SHA-256 of the entry without the marker. | 11 ("with ownership markers") | J-HS-05 |
| HS-033 | The merge shall preserve every hook entry, event key, empty array and other member that it does not own, in value and order. | 11 ("a preserved personal section"); 19 | J-HS-05, J-HS-13 |
| HS-034 | The merge shall not write a hook whose command contains a line break, and shall not write the attention-signal hooks of V1-11; their wiring is out of scope. | F24 (V1-11) | J-HS-05 (C: schema), J-HS-08 |

## MCP files

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-040 | `aibox-harness merge --kind mcp` shall read managed entries only from the source documents given with `--source`, each validated against `schemas/managed-entries.schema.json`, and shall carry no server definition of its own. | 19 (`ai.mcp.servers[]`); Owner OQ-5 | J-HS-05, J-HS-06 |
| HS-041 | This version shall ship no managed MCP entry and no managed hook; without `--source` the merge shall exit 2 and write nothing. | 11 ("Processkit-owned MCP configs and personal MCP entries must not be overwritten") | J-HS-06 |
| HS-042 | The merge shall write MCP entries only into the project files of `mcp.supported` in the formats listed there (`claude`, `cursor`, `gemini`, `pi` JSON; `codex` TOML; `continue` one JSON file per server), and shall report every other selected harness as `unsupported`. *(OQ-4)* | F15; v0 `mcp_registration.rs`; Owner OQ-4 | J-HS-05, J-HS-06 |
| HS-043 | Where a target file is not strict JSON, or its container has the wrong type, or it is not a regular file, the merge shall refuse that file with reason `native_file_unparseable`, `native_shape_mismatch` or `not_regular_file`, leave it byte-identical, continue with the other files and exit 3. | 19 ("disable collisions rather than replacing"); 13 | J-HS-06 |
| HS-044 | For each wanted entry the merge shall apply rule M5 of `mcp.algorithm`: add when absent, update or leave an unedited entry of the same owner, and skip with `user_edited`, `foreign_owner` or `name_collision` otherwise, never replacing the existing entry in the skipped cases. A marker counts only when its `name` equals the key of the entry (for a per-file target, the file stem); an entry whose marker name differs is the user's, is a `name_collision` for a wanted name and is never removed. | 19 ("Preserve argv/env references, disable collisions rather than replacing personal entries"); F15 ("managed-entry preservation") | J-HS-05 |
| HS-045 | The merge shall remove an entry that its owner wrote earlier, that is unedited and that the source no longer lists, and shall never remove an entry of another owner, without a marker or with a marker name that differs from its key. A managed hook whose `event` changed shall be removed from the old event when unedited and added to the new one. | F15 | J-HS-05 |
| HS-046 | The merge shall preserve everything that it does not own: JSON members, entries and elements keep their parsed value and order, and TOML bytes outside the fences are byte-identical. | 11; 19 | J-HS-05, J-HS-13 |
| HS-047 | The merge shall write a file only when it adds, updates or removes an entry; otherwise the file shall not be opened for writing and its bytes and modification time shall not change, so that a second identical run is a no-op. | F15; idempotence | J-HS-05, J-HS-06 |
| HS-048 | A written file shall be serialized as rule M9 states and written through a temporary file and rename in the same directory, keeping the mode (and, where permitted, owner and group) of the replaced file. | 13 (race safety, V1-21) | J-HS-06, J-HS-13 |
| HS-049 | With `--dry-run` the merge shall return the same result with `dryRun` true, shall write no file and shall create no directory. | 11 | J-HS-06 |
| HS-050 | The merge result shall validate against `schemas/merge-result.schema.json`, list entries in name order and files in the order of rule M11, and hold `counts` equal to the sum of the entry and file actions. | AC-CONTRACTS (structured output) | J-HS-05, J-HS-06 |
| HS-051 | A merge run shall touch only entries of its own owner: entries of `processkit`, of `migration` and of the user shall be untouched by a run with owner `aibox`, and conversely. | 11 ("Processkit-owned MCP configs and personal MCP entries must not be overwritten by aibox refresh"); F15 | J-HS-05, J-HS-13 |
| HS-052 | The merge shall write a harness file only for a selected harness (installed or named) or one given with `--harness`, shall create no file or directory for any other harness and shall report it `not_selected`. | 19 ("Each selected harness's native MCP config entries") | J-HS-06 |
| HS-053 | The merge shall write only below the project directory; it shall refuse a target whose path or parent directory is a symbolic link that resolves outside it, with reason `path_escape`, shall refuse a target or parent that is a symbolic link resolving inside it, or an existing target that is not a regular file, with reason `not_regular_file` (a link is never rewritten as a regular file), and shall write nothing into the home volume (HS-126). | 13 (symlink escape; project input is untrusted) | J-HS-06 |
| HS-054 | A managed entry shall carry environment variable names only (`envPassthrough`); the merge shall write them in the reference syntax of `mcp.supported[<h>].envReference`, and shall skip the entry with `env_reference_unsupported` for a harness that has none. | 19 ("Secrets are references under chapter 17"); 17 | J-HS-05 |
| HS-055 | The merge shall skip, with reason `operator_endpoint`, an entry whose command has the basename `aibox`; this is an intent guard and not a boundary (`mcp.operatorEndpoint`). | 11 ("operator MCP endpoint"); 13 | J-HS-05, J-HS-09 |
| HS-056 | `aibox-harness merge` shall exit with the code of `launcher.exitCodes`. | AC-CONTRACTS | J-HS-06 |
| HS-057 | The merge shall write no allow, deny, ask, permission, approval, sandbox, trust or network member, no widening flag, and shall not edit any such existing member. *(OQ-7)* | 19 (`ai.mcp.permissions.*`: "project values never authorize host operations"); AC-HARNESS ("fails visibly rather than silently broadening"); Owner OQ-7 | J-HS-05, J-HS-09 |
| HS-058 | For the per-file target the merge shall apply the same rules to each server file, and shall delete a server file only when it is the owner's (marker name equal to the file stem), unedited and no longer wanted. | v0 (Continue per-file) | J-HS-05 |
| HS-059 | For TOML the merge shall write each managed table inside the fence of `mcp.markers.toml`, shall verify the fence checksum before it replaces or removes the table, and shall treat a table of the same name outside the fences as a `name_collision` whatever its syntax (HS-124). | v0 `toml_edit` merge | J-HS-05 |
| HS-124 | For TOML the merge shall parse the whole file with the pinned TOML 1.0 parser of `aibox-harness` before the merge and the result after it, and shall refuse the file with `native_file_unparseable`, changing nothing, when either does not parse. It shall decide a collision on the parsed key `mcp_servers.<name>` (quoted key, inline table, dotted key and a header with a trailing comment all count), shall refuse with `native_shape_mismatch` a file in which a key or sub-table of a managed table lies outside its fence (for example a key after the end line), and shall keep a key that the user added inside a fence by treating the block as `user_edited`, so that no user key is orphaned by an update or a removal (rules M2, M3, M5, M7). | v0 `toml_edit` merge; 13 (untrusted project input) | J-HS-05, J-HS-06 |
| HS-125 | The ownership hash shall cover the whole managed entry, every member, in every format (the JSON entry, the hook group, the per-file document, the TOML fence body and the whole Cursor hook item with its suffix removed), so that a member added by the user is an edit. When two or more entries of the run owner in one file carry the same marker name, the merge shall refuse the file with `duplicate_marker` and change nothing (rules M5, M14). Duplicates are counted within one container, the `mcpServers` map or all hook arrays of the file; the same name as an MCP server and as a hook in one file (`.gemini/settings.json`) is no duplicate. | 19 ("disable collisions rather than replacing personal entries"); F15 | J-HS-05, J-HS-06 |
| HS-126 | The merge shall resolve the project directory and the home directory with symbolic links followed and shall refuse every target with `path_escape` and exit 3 when the project directory equals a home, contains it or lies inside it (rule M13; the homes are `$HOME` and the passwd home of the effective user, and an unset `HOME` refuses), so that no private user-scope file is written through `--project $HOME` or a `workspaceFolder` below the home. | 13 (home is private state); 12 | J-HS-06 |

## Persistent login, home and cache state

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-060 | All private state shall live in the single home mount of `native-starters@v1` (named volume or bind); aibox shall add no volume, no per-harness mount, no per-directory mount and no reconciler. | 12 ("Persistent home defaults to a project-scoped named volume"); 08 ("aibox adds no volume schema"); NS-021 | J-HS-02, J-HS-11 |
| HS-061 | No harness login, configuration or cache file shall be stored in an image layer, a generated project file or project Git by aibox. | 11 ("not in an image layer, generated file or project Git"); 08 (user authentication/home/cache) | J-HS-11 |
| HS-062 | A file under the home of the container user shall survive container stop, container removal and an image rebuild that produces a new image ID, with content hash, owner and mode unchanged. | 11 ("Home persistence is explicit and portable across rebuild"); 12 ("Rebuild/remove retain the volume"); F12; NS-022 | J-HS-11, J-HS-12 |
| HS-063 | State of a harness shall survive disabling the harness (`enabled` false or removal from `order`), removing its Feature from the definition with a rebuild, and editing `customizations.aibox`. | 11 ("Disabled harnesses retain their state"); 12 ("Disabling a harness or changing a theme leaves home untouched"); CFG `apply.preserve_disabled_harness_state` | J-HS-11 |
| HS-064 | aibox shall provide no command, operation, option, script or hook that deletes, empties, chowns or rewrites the home volume, a bind home or a `stateDirs` path; `apply.purge_disabled_harness_state` shall have no v1 equivalent. Removing a path that the script or Feature itself created or owns (its build temporary directory, the package lists it filled, a path it registered for cleanup, its private install prefix) is not a removal of state, provided that the path is no home, mount or `stateDirs` path. | 12 ("Purge is a separately specified future operation"); 19 (`apply.*`) | J-HS-09, J-HS-17 |
| HS-065 | aibox shall not copy, seed or move a host file into the home as a side effect of any operation of this version. | CT-004; 12; 08 | J-HS-04, J-HS-09 |
| HS-066 | The home path shall be resolved by `state.userHomeRule` and the home mount by `state.mountRule`, for `aibox` (`/home/aibox`), a custom user such as `dev` (`/home/dev`) and `root` (`/root`); the projection shall never assume `/home/aibox` for another user. | 12 ("never assume `/home/aibox` when that user is absent"); NS-024 | J-HS-03, J-HS-12 |
| HS-067 | The projection shall report `home.persistent` true only when a volume, bind or other mount targets the resolved home and is not read-only, and shall report `home_not_persistent`, `home_not_inspected`, `home_read_only` or `home_user_unknown` as `findings` states, only when a harness is installed or named. | 12 ("The preview names the chosen persistence mode") | J-HS-03 |
| HS-068 | The projection shall not echo a mount source, a host path or a volume name. | 13; CT `credentialDelivery` rule (no source path) | J-HS-03, J-HS-04 |
| HS-069 | aibox shall not read, copy, print, log, hash or transfer the content of a file below `stateDirs`; `inspect`, `plan`, `launch` and `merge` shall succeed when every such file is unreadable. | 11; 17 (logins are private state) | J-HS-04, J-HS-07 |
| HS-070 | Harness executables shall be in the image at `harnesses.binDir` and not in the home; after a rebuild the executables shall be those of the new image regardless of the home content. | 12 ("A mount may mask image-baked home contents"); 08 | J-HS-10, J-HS-11 |
| HS-071 | A surrogate login canary shall be present in no scanned location other than `home_volume`. | CT canary/scan vocabulary; AC-HARNESS ("not copied into fixtures or logs") | J-HS-11, J-HS-15 |
| HS-072 | The `bind-home` and `custom-user` examples, with the harness Features, shall pass HS-062 and HS-063 against their own home path. | 12; NS-023, NS-024 | J-HS-12 |
| HS-073 | The state shown by the projection shall be the declared state (`stateDirs` and the home mount) and shall not claim that a login exists. | 11; CT-014 | J-HS-03, J-HS-17 |

## No host authority

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-080 | The example `harnesses`, the Features it uses and every other artifact of this version shall have `authority.sensitiveRequestCount` 0: no runtime socket, privileged mode, host namespace, host hook or broad host mount. | 11 ("No agent inside the container receives a runtime socket, unrestricted host filesystem mount ..."); 13; CT-003, CT-033 | J-HS-09 |
| HS-081 | The projection shall report `sensitive_request_present` and the kinds of `authority.kinds` when the definition holds an entry classified by `credential-transfer@v2` as one of `authority.sensitiveKinds`, and shall not block or alter the definition. | 13; CT-090 | J-HS-03 |
| HS-082 | A harness started by `aibox-harness launch` shall receive no environment variable from aibox other than `AIBOX_AGENT_HARNESS`, and aibox shall set no `DOCKER_HOST`, `CONTAINER_HOST`, `DOCKER_CONFIG` or credential variable. | 11 | J-HS-07, J-HS-14 |
| HS-083 | In a container built from the example, the mounts shall be the project and the home only; no runtime socket file, no `docker`, `podman` or `nerdctl` executable, no `DOCKER_HOST` or `CONTAINER_HOST`, no operator MCP configuration, no aibox operator policy and no host-management credential shall exist because of this version. | 11; CT-033, CT-034; V1-21 (proof) | J-HS-15 |
| HS-084 | `aibox-harness` shall open no network connection and shall start no process other than the harness and one `--version` probe per harness. | 11 ("never ... grant host access") | J-HS-09 |
| HS-085 | The documentation and the projection shall state that aibox never transfers a host credential to a harness; credential delivery remains the explicit, reviewed paths of `credential-transfer@v2`. | CT overview; 13 | J-HS-08 |
| HS-086 | A local agent running as the container user shall be able to read the projection, run `aibox-harness` and edit project files, and shall have no aibox operation that starts, stops, rebuilds or removes the container. | 11 ("capability to start/stop/rebuild"); 13 | J-HS-15 |

## Inspection

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-090 | Every successful `inspect` and `inspect_workspace` result shall hold `data.harnessState`, with or without `--effective-config`. *(OQ-9)* | roadmap V1-10 demo; Owner OQ-9 | J-HS-03, J-HS-17 |
| HS-091 | The result shall validate against `schemas/operation-result.schema.json` of this version, which replaces that of `credential-transfer@v2` for `inspect` and `inspect_workspace` and differs from it only by the optional member `data.harnessState`. Because `data.harnessState` is always present (HS-090), the equality of CT-093 with the `settings-and-logging@v1` result holds for `data` without `harnessState`, not for `data` as a whole. | CFG-068; CT D11/D20 | J-HS-02, J-HS-03 |
| HS-092 | The CLI result and the MCP result for the same project shall hold an identical `data.harnessState`. | roadmap V1-10 MCP demo; CT-090 | J-HS-04 |
| HS-093 | `data.harnessState` shall depend only on the text of the definition: the same definition shall give the same bytes. | AC-CONTRACTS | J-HS-04 |
| HS-094 | `data.harnessState` shall hold only the closed values of the schema and catalog ids; it shall echo no project string, secret, path or value (see HS-017, HS-068). | 13 | J-HS-04 |
| HS-095 | The finding codes, severities and order shall be those of `findings`. | AC-DOCTOR (stable codes) | J-HS-03 |
| HS-096 | This version shall add no operation, no error code and no MCP tool; `inspect` of a project that is not a harness project shall return `harnesses` `[]`, `panes` `[]` and no finding. | operation-core `noNewOperations` | J-HS-03, J-HS-04 |
| HS-097 | `aibox inspect` and `aibox-harness plan` and `launch` shall each read at most 2 MiB of the definition (the limit of OPC-110 of `operation-core@v1`), `aibox-harness` at most 256 KiB of a source document and 4 MiB of a native file; larger input shall be refused (exit 2 or file refused) without partial effect. | 13 (bounds); R-LIMITS | J-HS-06 |

## Upstream change and unavailability

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-100 | The pinned version of a harness shall change only through a new `tool-catalog` version and a new version of this specification; a harness shall run at its pin after any rebuild. | 08; AC-TOOLS | J-HS-01, J-HS-10 |
| HS-101 | When a Feature download, verification or version selection fails, the build shall fail with the error line of `tool-catalog@v1`, no image shall be produced, and the home volume and its content shall be unchanged. | tool-catalog `errors`; 12 | J-HS-16 |
| HS-102 | When the executable of a requested harness is missing or not executable, the container shall start, the pane shall show the warning line and a shell, and no other pane shall be affected. | 11; v0 | J-HS-14, J-HS-16 |
| HS-103 | `aibox-harness` shall never run a copy of a harness from the home or `PATH`; with `--probe` it shall report such a copy as `home_copy_present`. | 11; 12 (masking) | J-HS-07, J-HS-16 |
| HS-104 | With `--probe`, a harness whose `--version` output lacks its pin shall be reported `binary_version_mismatch`; nothing shall be changed. | AC-HARNESS | J-HS-07, J-HS-16 |
| HS-105 | When a native file of a harness has a shape that rule M3 does not accept, the merge shall refuse that file without change. | 19 (unsupported conversion never silently reported) | J-HS-06 |
| HS-106 | aibox shall set no environment variable that enables or disables a harness self-update; the documentation shall list the upstream self-update switch of each harness as upstream information, or state `none documented` for a harness without one. | 11 (no silent change) | J-HS-08 |

## Targets, documentation and evidence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| HS-110 | Qualification shall cover `linux/amd64` with Docker only; the documentation shall mark every other target untested until V1-22. *(OQ-3)* | 14; Owner OQ-3 | J-HS-08 |
| HS-111 | Host journeys shall use the pinned Dev Container CLI 0.89.0 (`read-configuration`, `build`, `up`, `exec`) and native `docker` for stop and removal by exact container ID, and shall not use an aibox lifecycle command. | 09; native-starters@v1; V1-08 not available | J-HS-10 to J-HS-17 |
| HS-112 | The documentation site shall contain the pages and level-2 sections of `docs.pages`, and the build of the v1 site shall succeed. | roadmap V1-10 `docs` | J-HS-08 |
| HS-113 | The pages shall contain each statement of `docs.requiredStatements`, and shall list for each harness the stateDirs, the Feature id, the pin and the native command forms that delete state. | 11; 12; CT-014 | J-HS-08 |
| HS-114 | The example `examples/harnesses` shall exist as `example` states, shall pass the examples checks of `native-starters@v1`, and its `inspect` result shall give the panes `claude`, `opencode` and the statuses of `example.expectedStatuses`. The example shall select the Features of `example.features`, including `node/node`, which `ai/codex` and `ai/pi` require, and its starter Dockerfile shall set the build argument `HARNESS=none` (`example.buildArgs`). | roadmap V1-10 demo; Owner OQ-8 | J-HS-08, J-HS-17 |
| HS-115 | `roadmap.yaml` V1-10 shall name `harness-state@v2` in `specs`, and the demo `run` shall inspect `examples/harnesses`; the specification shall be registered in `scripts/spec/spec_paths.py` and `scripts/spec/paths.mjs`. | spec lifecycle standard | J-HS-08 |
| HS-116 | The host run shall write `evidence/v1/V1-10-<commit>/host-run.json` that validates against `schemas/host-evidence.schema.json` and holds only booleans, counts, SHA-256 digests, journey and check ids and the closed fields that `evidence.recordedValues` lists: `run.commit`, the constants `run.target`, `run.engineKind` and `run.devcontainerCliVersion`, `run.engineVersion`, the integers `run.hostUid` and `run.containerUid`, the scan locations and `checks[].names` from the closed list `evidence.allowedNames` (others counted in `otherCount`). | CT `evidence`; standard (evidence) | J-HS-10 to J-HS-17 |
| HS-117 | Host journeys shall run under `hostIsolation`, with canaries and the scanner self-test of `credential-transfer@v2`, and the docker recorder shall show none of the deleting calls of `hostIsolation.reuse` before the final cleanup step, which removes exactly the run's own container, image and home volume by ID or name. | CT-070 to CT-075 | J-HS-11, J-HS-17 |
| HS-118 | `aibox-harness` shall be installed at `/usr/local/bin/aibox-harness` in the image of the example by the Feature `workspace/runtime` at major tag `1`, and the Feature shall install nothing else in V1-10. "Nothing else" does not count the marker file `/var/lib/aibox-features/<id>/version` that the shared Feature library writes for every Feature. The Feature shall be as `ownedFeatures[workspace/runtime]` specifies: version and targets, the binary built from this repository with `-trimpath` and a reproducible command (two builds give one SHA-256 per architecture), shipped inside the Feature package with a `SHA256SUMS` file that the installer verifies, a release provenance attestation, and none of the forbidden metadata. The version it prints is a source constant and the installer selects the binary with `dpkg --print-architecture`. It is the only route that installs the binary; `aibox-harness --version` shall print its version. *(OQ-6)* | 08 (Feature packages the interpreter); 19 (new Feature needs an owner decision); Owner OQ-6 | J-HS-10 |
| HS-119 | No requirement of this version shall need aibox `build`, `up`, `exec`, `stop`, `remove`, `rebuild`, `doctor`, `logs` or `refresh`; `interfaces.json` `noNewOperations` shall hold. | 09 (V1-08); command-disposition | J-HS-17 |
| HS-121 | The Feature `ai/pi` shall be as `ownedFeatures` specifies (npm `@earendil-works/pi-coding-agent` pinned at `1.8.0` with the registry integrity, `requires` `node/node`, executable `pi` in `/usr/local/bin`, no forbidden metadata); its whole dependency tree shall be frozen by a committed `package-lock.json` with a sha512 integrity for every package, installed with `npm ci --ignore-scripts` and no `--before` date into the private tree `/usr/local/lib/aibox-pi/` (nothing else under `/usr/local/lib/node_modules` changes; `/usr/local/bin/pi` links to the `cli.js` inside it) (the lockfile is `features/src/ai/pi/package-lock.json`; the date rule of the other npm Features cannot resolve pi, whose exact-pinned dependencies were published on 2026-12-03), and the npm SLSA provenance of the 1.8.0 tarball shall be recorded; every Node version that `node/node` offers shall satisfy its engines range `>=22.19.0`; selecting no `ai/pi` shall leave no `pi` executable; the old package `@mariozechner/pi-coding-agent` shall not be used. Until the next `tool-catalog` version takes the row over, this version owns it. | Owner OQ-1 (2026-12-05); 19 (new owned Feature); tool-catalog Feature conventions | J-HS-01, J-HS-10, J-HS-16 |
| HS-122 | For `pi` the merge shall write MCP entries to `.pi/mcp.json` and shall report hooks as `unsupported` with `no_native_target`, because pi hooks are executable TypeScript extensions and not a mergeable file; the documentation shall say that pi loads `.pi/mcp.json` only after the user grants project trust (granting it also loads `.pi/extensions`, which is executable code) and that aibox never grants it, that a project entry replaces a user-level entry of the same name, and that pi ignores `mcp.json` when `pi-mcp-adapter` or `-builtin:mcp` is installed. The merge shall treat names of pi that are equal after replacing `-` by `_` as one name (`name_collision`). | `packages/coding-agent/docs/mcp.md`, `security.md`, `extensions.md` of earendil-works/pi | J-HS-05, J-HS-06, J-HS-08 |
| HS-120 | A project definition, source document or native file is untrusted input: aibox and `aibox-harness` shall treat it as data, shall execute nothing from it and shall never follow a symlink out of the project. | 13 (untrusted project input) | J-HS-06, J-HS-09 |
| HS-127 | An offline journey step that needs a permission failure (a read-only directory, a file of mode 000) shall run as the unprivileged uid and gid 65534 (`setpriv`) in a directory owned by it, and shall fail, not skip, when that is unavailable (`targets.offlinePermissionSteps`). | 13; verification standard (a root-run gate ignores mode bits) | J-HS-04, J-HS-06, J-HS-07 |
| HS-128 | The documentation shall state that `.cursor/mcp.json` and `.cursor/hooks.json` are executed on the host by Cursor, that a merged Cursor entry therefore runs on the host, and that an entry in the project MCP file of pi or Claude Code overrides an entry of the same name at user scope. | 11 (host-only Cursor); 13 | J-HS-08 |

## Coverage of the product description

| Product statement | Requirements |
|---|---|
| Twelve identities (eleven container harnesses), host-only Cursor | HS-001 to HS-006, HS-121, HS-122 |
| Feature selection installs; aibox namespace selects enablement, order and launch | HS-010 to HS-018, HS-020, HS-021 |
| Never equate installed with enabled | HS-010, HS-012, HS-014 |
| Provider login/config/state on a scoped persistent home mount, not in an image layer, generated file or Git | HS-060, HS-061, HS-064, HS-069, HS-070 |
| Disabled harnesses retain state | HS-063, HS-064 |
| Launcher checks binary and configuration, scoped warning, no silent install, authenticate or host access | HS-014, HS-018, HS-023 to HS-029 |
| Hooks and MCP merged through the provider file format, ownership markers, preserved personal section | HS-030 to HS-059, HS-123 to HS-126 |
| Processkit and personal MCP entries not overwritten | HS-041, HS-044, HS-051 |
| Normal shell when no harness or a harness fails | HS-025, HS-029, HS-102 |
| Home portable across rebuild; no purge in remove | HS-062, HS-064 |
| No runtime socket, host mount, operator MCP, host credential, start/stop/rebuild | HS-080 to HS-086 |
| Behaviour when a harness is unavailable or upstream changes | HS-100 to HS-106 |
