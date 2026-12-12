# processkit integration: requirements (version 1)

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go
executable (`inspect`, `mcp serve`). "`aibox-harness`" is the container-local
executable of `harness-state@v2`. "`aibox-processkit`" is the container-local
executable of `interfaces.json` `helper`. "The Feature" is `process/processkit`
(`interfaces.json` `feature`). "Archive" is the release archive of a processkit
source or fork. "Installer" is the upstream executable named by the manifest
of the archive. "Owner" in a marker means the namespace of `harness-state@v2`.
Names in `code` refer to `interfaces.json` unless a file is named. IDs are
never reused.

## Precedence and reading rules

- `interfaces.json` and the schemas prevail over this file and over
  `journeys.md`. A difference is a specification defect fixed in the next
  version of this specification.
- Column **Source** names the part of the v1 product description (or the
  ledger) that a requirement restates or tightens: **11** is
  `docs/product/v1/11-workspace-experience.md` (Preview, editor, LaTeX, audio
  and processkit); **12** is `12-migration-and-state.md`; **19** is
  `19-configuration-realization.md`; **13** is `13-security.md`; **01** is
  `01-product.md` (R-BOUNDARY); **02** and **08** are chapters 2 and 8;
  **AC-PK** is `05-acceptance.md`; **CMD** is `command-disposition.md`;
  **F02**, **F07**, **F15**, **F17** are rows of `feature-trace.md`; **US-08**
  is `20-personas-and-user-stories.md`; **CFG** names rows of
  `ledger/v0-parity/configuration.json`; **v0** names the `lts/v0`
  implementation (`interfaces.json` `v0Inventory`). **Owner Qn** means a
  decision of this version's owner questions (`overview.md`), applied as
  recommended.
- Column **Verified by** names a journey of `journeys.md`. **C** means a
  component test only; the reason is given.
- This version applies the recommended option of every owner question Q1 to
  Q14. A requirement marked *(Qn)* changes if the owner picks another option;
  `overview.md` lists what changes.
- Qualification covers `linux/amd64` with Docker only (`targets.qualified`).
  Every other target is untested until V1-22.
- V1-08 (lifecycle commands) is not available. No requirement of this version
  needs `build`, `up`, `exec`, `stop`, `remove` or `rebuild` of aibox; host
  journeys use the pinned Dev Container CLI and native `docker`.
- Frozen contracts that this version builds on and never contradicts:
  `harness-state@v2` (the merge, owner markers, HS-057 no permissions, the
  harness selection), `workspace-customization@v1` (`customizations.aibox`
  gains no member), `tool-catalog@v1` (Feature conventions and error lines),
  `native-starters@v1`, `credential-transfer@v2`, `settings-and-logging@v1`,
  `operation-core@v1` (no operation added).

## Opt-in and independence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-001 | aibox and `aibox-processkit` shall treat processkit as integrated if and only if the `features` member of the merged `devcontainer.json` holds a key that matches `optIn`/`feature.keyPattern`, and shall read no other file, setting or variable to decide it. *(Q1)* | 11 ("Processkit is optional"); AC-PK; F02; v0 `[context] mode` | J-PK-02, J-PK-03 |
| PK-002 | Where no key matches, the workspace shall hold none of: the executable `aibox-processkit`, `/usr/local/share/aibox/processkit`, the lock, a harness-file entry or hook with owner `processkit`, a processkit process, mount or environment variable; `data.processkit.status` shall be `not_opted_in`. | AC-PK ("no mandatory processkit files/services/hooks"); 11 | J-PK-03, J-PK-13 |
| PK-003 | aibox and `aibox-harness` shall not import, run, read or require `aibox-processkit`, the staged directory or the lock; the results of `inspect`, `plan`, `launch` and `merge` for one definition shall not depend on their presence. *(Q13)* | 11 ("retains its harness and terminal functions"); R-BOUNDARY | J-PK-03 |
| PK-004 | Two definitions that differ only by the Feature (and its project-local directory) shall yield an identical `data.harnessState`. | AC-HARNESS ("must not prevent harness-only operation") | J-PK-03 |
| PK-005 | A workspace that selects the Feature and no harness Feature shall stage, verify and apply content, shall register no entry in any harness file, and shall report `entries.merge` `not_run`. | 11 (independent both ways) | J-PK-05, J-PK-07 |
| PK-006 | aibox shall add no CLI command, operation, MCP tool or error code to the catalog of `operation-core@v1`; processkit administration shall exist only as the container-local `aibox-processkit`. | CMD (`get/describe/set/delete skill/process/kit` delegate); 03 | J-PK-01, J-PK-10 |
| PK-007 | aibox shall contain no processkit entity engine, schema validator, state machine, skill content, skill-name list or mandatory-server list; every skill, package, server and hook name shall come from the manifest of the pinned archive. | 01 R-BOUNDARY; 11 ("never copy its entity engine"); v0 `processkit_vocab.rs` | J-PK-05, J-PK-07 |
| PK-008 | The definition shall hold every processkit setting in the options of the Feature and in the lock; `customizations.aibox` shall gain no member. | 08 ownership table; 19; workspace-customization@v1 | J-PK-01 |
| PK-009 | The v1 default shall be harness-only: no starter, template or example other than `examples/processkit` shall select the Feature. *(Q1)* | 11; 02 | J-PK-01, J-PK-11 |

## Feature, options and pins

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-010 | The Feature `process/processkit` shall have the options of `feature.options` and no other; a value that violates a pattern shall fail the build (PK-025) and shall be reported by `inspect` (PK-100 to PK-105). | 19 (`processkit.*`: "Feature options/source lock") | J-PK-01, J-PK-02 |
| PK-011 | The `version` option shall be an exact release version; `latest`, `unset`, a branch name, a range and the empty string shall be refused with `processkit_version_floating` or `processkit_option_invalid`, and the build shall fail with `AIBOX_FEATURE_UNSUPPORTED_VERSION`. | 13 (pin); AC-PK ("verifies pinned source/version/hash"); CFG `processkit.version`, `processkit.branch` | J-PK-02, J-PK-04 |
| PK-012 | The `archiveSha256` option shall be required, 64 lowercase hexadecimal digits, without default. | 13 ("Pin, verify"); AC-PK; Owner Q3 | J-PK-02, J-PK-04 |
| PK-013 | Exactly one of `archiveUrl` (HTTPS) and `archive` (the bare name of a file in the Feature directory) shall be set. | 12 ("source fork"); 13; Owner Q5 | J-PK-02, J-PK-12 |
| PK-014 | The `source` option shall be an HTTPS URL without userinfo, query or fragment, default `https://github.com/projectious-work/processkit`; it shall identify the upstream or fork in pin, lock and installer variables and shall never be fetched by itself. *(Q4)* | 11 ("Preserve source forks"); 12; CFG `processkit.source` | J-PK-02, J-PK-08 |
| PK-015 | The options `packages`, `include` and `exclude` shall be comma-separated lists of at most 64 names matching `^[a-z0-9][a-z0-9-]{0,63}$`, and `serving` shall match `^[a-z][a-z0-9-]{0,31}$` or be empty. | 19 (`context.packages`, `skills.include/exclude`) | J-PK-02 |
| PK-016 | A fork shall use the same contract as the upstream: another `source`, `archiveUrl` or `archive` and `archiveSha256`; aibox shall contain no source-specific code path. *(Q4)* | 11; 12 ("processkit source fork"); F02 | J-PK-04, J-PK-08 |

## Staging and verification

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-020 | During the Feature install, `aibox-processkit stage` shall compute the SHA-256 of the archive bytes before any extraction and shall refuse a difference from `archiveSha256` with `archive_digest_mismatch` (exit 3); it shall consult no sibling checksum file, release metadata or remote digest. | 13 (digest, provenance); AC-PK; v0 `content_source.rs` (sibling `.sha256` when present) | J-PK-04, J-PK-12; the order (digest before extraction) by C: a unit test that the extraction function is not reached |
| PK-021 | `stage` shall refuse with `unsafe_archive_entry` an entry that is absolute, contains `..` or a backslash, repeats a name, is a hard link, is a link whose target leaves the archive root or is not a regular file, directory or such a link, and an archive that exceeds the limits of S3; it shall clear setuid, setgid and sticky bits. | 13 ("path safety", symlink escape) | J-PK-04 |
| PK-022 | `stage` shall require `integration.json` at the archive root that validates against `schemas/integration-manifest.schema.json`; an absent manifest shall give `integration_interface_unavailable` and an invalid one `integration_manifest_invalid`, both exit 4 and both blocking. | AC-PK ("Missing supported API is a blocking integration result"); 01 R-BOUNDARY | J-PK-04, J-PK-15 |
| PK-023 | `stage` shall refuse a manifest `version` that differs from the `version` option (`version_mismatch`) and shall verify that every regular file of the archive other than `integration.json` is listed in `files` with an equal SHA-256 (`payload_unlisted_file`, `payload_file_missing`, `payload_digest_mismatch`). | AC-PK ("same-version manifest changes"); 13 | J-PK-04, J-PK-08 |
| PK-024 | `stage` shall refuse an installer that is not a regular file inside the archive (`installer_not_regular_file`). | 13 | J-PK-04 |
| PK-025 | On any `stage` failure, nothing shall remain under `/usr/local/share/aibox/processkit` and no helper shall be installed; the Feature install shall fail with `AIBOX_FEATURE_VERIFICATION_FAILED` (download: `AIBOX_FEATURE_DOWNLOAD_FAILED`, version: `AIBOX_FEATURE_UNSUPPORTED_VERSION`), no image shall be produced and the home volume shall be unchanged. | tool-catalog@v1 errors; 13 | J-PK-04, J-PK-12 |
| PK-026 | On success `stage` shall write `pin.json` last and atomically with the fields of `schemas/pin.schema.json` (`manifestSha256`, `payloadTreeSha256` as defined in S8), and the staged directory shall not be writable by the container user. | 13 (provenance); 08 | J-PK-04, J-PK-12 |
| PK-027 | `stage` shall download only over HTTPS, follow redirects only to HTTPS, send no credential or cookie, and stop at 5 redirects, 256 MiB or 300 s. | 13 (supply chain); v0 (anonymous fetch) | C (HTTPS test server in the Go component tests: the offline gate has no TLS fixture; the real route is J-PK-15) |
| PK-028 | `verify`, `plan`, `apply`, `entries`, `detach` and `pin` shall make no network connection. | 13; 11 | J-PK-10 |
| PK-029 | The digest of the real v0.28.8 archive of `unverifiedPremises` shall be checked by a host journey that downloads it, records whether the digest matches and records whether `integration.json` exists; the expected result is `integration_interface_unavailable` and the journey shall not fail on it. *(Q2, Q12)* | 05 AC-PK ("real pinned processkit fixture"); G02 | J-PK-15 |

## The upstream interface

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-030 | aibox shall install processkit content only through the installer named by the manifest and the protocol of `upstreamInterface.installerProtocol`; `aibox-processkit` shall write no file of the plan itself. *(Q2)* | 11 ("never copy its entity engine, write its `context/` directly"); 19; v0 `content_install.rs` | J-PK-05, J-PK-10 |
| PK-031 | `aibox-processkit` shall run the installer with the request file of `schemas/installer-request.schema.json`, the scrubbed environment, `/dev/null` as stdin, the project directory as working directory, a 300 s limit and an 8 MiB stdout cap, and shall pass exactly the three variables `PROJECT_NAME`, `PROCESSKIT_SOURCE` and `PROCESSKIT_VERSION`. | 13; 11 ("regenerate a user's AGENTS instructions unasked") | J-PK-05, J-PK-10 |
| PK-032 | `aibox-processkit` shall validate the plan against `schemas/installer-plan.schema.json` and shall refuse with `installer_contract_violation` (exit 4) a plan path outside `ownedRoots`, absolute, with a `..` component or in a harness-native file location. | 13; HS-057 context | J-PK-05, J-PK-10 |
| PK-033 | After `apply` the helper shall verify that only paths of `request.write` were written, that no other project file (excluding `.git`) was added or changed, and that each written file has the digest of the plan; otherwise it shall end with status `blocked`, reason `installer_contract_violation`, exit 4, write no lock, register no entry and delete nothing. | 13 ("fails visibly"); AC-PK | J-PK-05 |
| PK-034 | When the interface is unavailable the result shall be blocking: aibox shall not fall back to a built-in mapping, a git clone, a branch or an emulated installer. | AC-PK; 01 R-BOUNDARY ("explicit integration gap") | J-PK-04, J-PK-15 |

## Apply, ownership and preservation

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-040 | The files of a workspace shall have the ownership of `ownership.classes`: processkit-owned (lock-listed), create-only, aibox-owned (lock, staged payload, `processkit`-owner entries) and user-owned (everything else); aibox shall write no user-owned file. | 08 ownership table; 11; US-08 | J-PK-05, J-PK-06 |
| PK-041 | Nothing shall run `plan`, `apply`, `detach` or the merge as a side effect of image build, container creation or start, `inspect`, `launch` or the Feature install; the Feature shall declare no lifecycle hook. | 11 ("never ... regenerate ... unasked"); tool-catalog@v1 forbiddenMetadata | J-PK-12, J-PK-10 |
| PK-042 | `apply` shall decide each non-create-only file by the rule A6: create when absent, unchanged or adopt when equal to the plan, update when the current digest equals the lock digest, otherwise keep it as `kept_user_modified`, or overwrite it when its exact path is named by `--overwrite`. | v0 `content_diff.rs` ("never overwrites"); 12 ("user override preservation"); AC-PK | J-PK-05, J-PK-06 |
| PK-043 | A create-only file (`AGENTS.md`, provider pointers) shall be created only when absent, shall never be replaced, shall not be recorded in the lock, and its absence of replacement shall be reported as `kept_create_only`. *(Q7)* | 08 (`AGENTS.md` "never silently replaced"); F17; 11 | J-PK-05, J-PK-06 |
| PK-044 | `--overwrite PATH` shall apply only to an exact project-relative path that the plan lists and that would otherwise be `kept_user_modified`; a path that does not satisfy this, a create-only file, a pattern or a directory shall be refused with exit 2 and nothing shall be written. | 12 | J-PK-06 |
| PK-045 | aibox-processkit shall delete no project file in any command; a file that the new plan no longer lists shall be kept, reported `removed_upstream_kept` and dropped from the lock. | v0 `content_diff.rs` ("suggests, never auto-deletes"); 12 | J-PK-06, J-PK-08 |
| PK-046 | A file that is neither in the plan nor in the lock shall be unchanged by `apply` (a user skill, a user note, a user-created entity); the project tree outside the plan paths and the lock shall have equal digests before and after. | 11 ("user skills"); 19 ("not delete-on-sync inventory") | J-PK-06 |
| PK-047 | The selection shall be passed to the installer unchanged (`packages`, `include`, `exclude`); a skill named by `exclude` shall not be installed even when a package or `include` lists it; the resolved selection shall be recorded in the lock. | 19 (`skills.include/exclude`: "exclude wins") | J-PK-06 |
| PK-048 | `plan` shall be identical to `apply --dry-run`; a dry run shall write no file and no directory and shall return the result that `apply` would return with `dryRun` true and status `planned` or `unchanged`. | 18; harness-state HS-049 | J-PK-05 |
| PK-049 | A second `apply` with the same inputs shall have status `unchanged`, shall write no file and shall not rewrite the lock or change any modification time. | idempotence; F15 | J-PK-05 |
| PK-050 | The lock, at `.devcontainer/processkit.lock.json`, shall validate against `schemas/lock.schema.json`, list files sorted by path, and hold no timestamp, host name, user name, absolute path, environment value or credential; it shall be written last, atomically, and only when its content changes. *(Q14)* | 12 ("checksums"); 13; v0 `aibox.lock` (`installed_at`) | J-PK-05 |
| PK-051 | The `apply` result shall validate against `schemas/apply-result.schema.json`, list files sorted by path, hold `counts` equal to the number of files per action, and be the only output on stdout with `--format json`. | AC-CONTRACTS | J-PK-05 |
| PK-052 | A failure before the lock is written shall leave the previous lock byte-identical. | 12 ("interrupt ... compare ... hashes") | J-PK-05, J-PK-08 |

## MCP entries and hooks

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-060 | `aibox-processkit` shall register processkit MCP entries and hooks only by running `aibox-harness merge` with a source document of owner `processkit`, and shall write no harness file itself. | 11 ("Per-harness hooks and MCP configuration are merged only through each provider's supported file format"); F15; harness-state D22 | J-PK-07 |
| PK-061 | The source document shall hold, from the manifest profile named by `serving` (else `defaultProfile`) and the manifest hooks, exactly the entries whose `skills` are all selected; it shall validate against `schemas/managed-entries.schema.json` of `harness-state@v2` and shall hold names, commands, arguments and environment variable names only. | 19 (`ai.mcp.*`); HS-054 | J-PK-07 |
| PK-062 | A `serving` value that names no profile shall be refused with `serving_profile_unknown` (exit 2) before any write; aibox shall start no gateway daemon and shall write no host, port, path or lazy-catalog setting. *(Q8)* | 19 (`ai.mcp.gateway.*`: "do not add a gateway implementation"); CFG `mcp.gateway.*` | J-PK-07 |
| PK-063 | When the manifest `mcp.required` names a skill that the selection does not contain, `aibox-processkit` shall refuse with `required_skill_excluded` (exit 2) before any write. | v0 mandatory-skill warning | J-PK-06, J-PK-07 |
| PK-064 | A personal or team MCP entry and a user hook shall remain in the harness files with unchanged value and order; an entry of the same name as a processkit entry shall be skipped by the merge (`name_collision`) and never replaced. | 11 ("Processkit-owned MCP configs and personal MCP entries must not be overwritten"); US-08; 19 ("disable collisions rather than replacing"); v0 (managed-set removal lost it) | J-PK-07, J-PK-13 |
| PK-065 | The harness list given to the merge shall be the container harnesses that `aibox-harness plan` reports with a status other than `not_requested`, never `cursor`; with no such harness the merge shall not run (`no_included_harness`). *(Q9)* | harness-state HS-052; cursorHostNote | J-PK-07 |
| PK-066 | `aibox-processkit` shall write no allow, deny, ask, approval, sandbox, trust or network member and no sidecar key. *(Q8)* | harness-state HS-057; CFG `mcp.permissions.*` | J-PK-07 |
| PK-067 | An entry whose project-relative script path is neither a planned file nor an existing project file shall be dropped from the source document and reported in `entries.dropped` with `script_missing`; the other entries shall be registered. | v0 hard-failure rail | J-PK-07 |
| PK-068 | Entries and hooks registered earlier that the current document no longer lists shall be removed by the merge when unedited; an entry edited by the user shall be kept (`user_edited`). | harness-state HS-045; F15 | J-PK-07, J-PK-08 |
| PK-069 | When the merge refuses a native file, `entries.merge` shall be `refused` with reason `native_file_refused` and `apply` shall exit 6 after the files and the lock were handled; when `/usr/local/bin/aibox-harness` is absent `entries.merge` shall be `not_run` with reason `no_harness_helper` and the exit code shall be 0. | harness-state HS-043 | J-PK-07 |

## Upgrade, forks and re-pinning

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-070 | A version, source or digest shall change only by an edit of the Feature options followed by a rebuild; `apply`, `verify` and `plan` shall fetch nothing, and there shall be no update command that resolves a newer release. *(Q6)* | 13 ("Pin"); 11; CMD | J-PK-08, J-PK-10 |
| PK-071 | `apply` shall classify the change from the lock as `none`, `upgrade`, `downgrade`, `same_version_repin` or `source_change` (rule A3) and shall end with status `blocked`, the classification as reason, exit 5 and no write for the last three unless `--accept-repin` is given. | AC-PK ("source changes and same-version manifest changes"); 12 | J-PK-08 |
| PK-072 | `--accept-repin` shall lift only the block of PK-071; it shall not lift the protection of edited files (PK-042), create-only files (PK-043) or the contract check (PK-033). | 12 | J-PK-08 |
| PK-073 | An upgrade shall keep edited files, update unedited ones, create new ones, keep and report files removed upstream, and leave user-owned files unchanged. | 12 ("content/user override preservation"); AC-PK | J-PK-06, J-PK-08 |
| PK-074 | A new archive for an unchanged version (a rebuilt release, a fork with the same version) shall be treated as a pin change by its digest, never as unchanged. | AC-PK ("same-version manifest changes") | J-PK-08 |

## Detach, reset and verify

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-080 | `detach` shall remove, by running the merge with an empty source of owner `processkit`, the unedited processkit entries and hooks, and shall remove the lock; it shall keep every other file, including `context/`, `AGENTS.md` and edited entries, and shall list the files left. | CMD (`reset context` delegate); F07; 12 ("Processkit context reset delegates") | J-PK-09 |
| PK-081 | aibox shall provide no command that resets, restores, deletes or backs up `context/`, `AGENTS.md` or a shared harness file; the documentation shall direct to the supported processkit workflow. *(Q7)* | CMD; F07; 12; v0 `reset.rs` (deleted `context` and `.mcp.json`) | J-PK-09, J-PK-11 |
| PK-090 | `verify` shall be read-only and shall return one status of `verify.statusPrecedence` by that precedence, with the findings of `schemas/verify-result.schema.json`. | 12 ("doctor validates"); v0 `integrity.rs` | J-PK-09 |
| PK-091 | `verify` shall report an edited lock-listed file as the info finding `file_modified` without changing the status, a missing one as the warning `file_missing` with status `files_missing`, and shall exit 0 for `healthy` and `not_opted_in` and 5 otherwise. | 12 | J-PK-09 |
| PK-092 | `verify` shall re-check the staged payload against the manifest digests (S6) and report `payload_tampered` on a difference, and shall report `pin_mismatch` when the definition options differ from the staged pin. | 13 ("same-version manifest changes") | J-PK-09 |

## Inspection

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-100 | Every successful `inspect` and `inspect_workspace` result shall hold `data.processkit`, with or without `--effective-config`. | roadmap V1-15 demo; harness-state HS-090 | J-PK-02 |
| PK-101 | The result shall validate against `schemas/operation-result.schema.json` of this version, which differs from that of `harness-state@v2` only by the optional member `data.processkit`; `data.harnessState` shall remain present. | CFG-068; HS-091 | J-PK-01, J-PK-02 |
| PK-102 | The CLI result and the MCP result for the same project shall hold an identical `data.processkit`, and one definition shall give the same bytes. | CT-090; AC-CONTRACTS | J-PK-02 |
| PK-103 | `data.processkit` shall hold only closed values and values that match the patterns of `feature.options`; an invalid value shall never be echoed, and the archive URL and vendored file name shall not be echoed. | 13 (redaction); 16 | J-PK-02 |
| PK-104 | `inspect` shall read only the merged definition: it shall not read the staged directory, the lock or any processkit file, run an executable or open a network connection. | HS-018 pattern; 11 | J-PK-02, J-PK-10 |
| PK-105 | `inspect` shall report the findings of `inspect.findings` with severity and, where applicable, the option name from the closed list. | AC-CONTRACTS | J-PK-02 |

## Security and authority

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-110 | `aibox-processkit` shall have the reach of `helper.reach`: no Docker or runtime call, no host path, no MCP tool, no operation, no network except `stage`'s download at image build. | 13 (two actors); F02 | J-PK-10 |
| PK-111 | Options, pin, lock, results, logs and evidence shall hold no environment value, token or credential; an option URL with userinfo shall be invalid. | 13; 17 | J-PK-02, J-PK-10, J-PK-12 |
| PK-112 | Nothing of this version shall mount a runtime socket, set `privileged`, `capAdd`, `securityOpt` or a host namespace, or run a host hook; `data.harnessState.authority.sensitiveRequestCount` shall be 0 for `examples/processkit`. | 13 | J-PK-10, J-PK-12 |
| PK-113 | The installer shall run as the container user with no aibox credential and no authority beyond the project directory; the documentation shall state that trusting an archive means trusting its digest. | 13 ("untrusted project input", supply chain) | J-PK-10, J-PK-11 |
| PK-114 | Processkit hooks and servers shall run in the container as the container user; the documentation shall state that processkit entries are not written to Cursor files because Cursor runs on the host. *(Q9)* | harness-state HS-128; 13 | J-PK-07, J-PK-11 |
| PK-115 | Pin and lock shall record source, version, `archiveSha256`, `manifestSha256` and `payloadTreeSha256`; verification of an upstream signature or attestation is out of this version and the documentation shall say so and how to compare digests out of band. *(Q10)* | 13 ("provenance") | J-PK-04, J-PK-11 |

## Persistence

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-120 | The lock, applied files and registered entries shall be project files and shall survive stop, removal and recreation of the container and a rebuild; the staged payload shall exist only in the image and shall be recreated by the rebuild from the options. | 12 (persistence); 11 | J-PK-14 |
| PK-121 | Removing the Feature and rebuilding shall remove the helper and the staged payload and shall leave project files, the lock and entries untouched. | 11; 12 | J-PK-14 |

## Documentation, example and migration

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-130 | `examples/processkit` shall have the shape of `example`, validate with the examples checks of `native-starters@v1`, and yield `data.processkit.status` `configured` and a `data.harnessState` equal to that of `examples/harnesses` apart from the Feature. *(Q11)* | roadmap V1-15 demo; 08; Owner Q11 | J-PK-11 |
| PK-131 | The documentation site shall publish the pages of `docs` with their sections and the `requiredStatements`, and shall build with the pinned Hugo of the gate image. | roadmap V1-15 docs | J-PK-11 |
| PK-132 | The pages shall hold the v0-to-v1 table of `v0Mapping` with the preserved, changed and dropped items, and shall state that conversion of v0 projects is V1-20. | 12; 02 | J-PK-01, J-PK-11 |
| PK-133 | Every row of `ledger/v0-parity/configuration.json` whose id is in the processkit scope of `v0MappingCoverage` shall be covered by a `v0Mapping` row. | CFG; F02, F15, F17 | J-PK-01 |
| PK-134 | `migrationHandoff` shall hold: the converter cannot invent `archiveSha256`; a v0 `context/`, `AGENTS.md` and mirror stay untouched; the first `apply` adopts equal files and keeps the others. | 12; 19 | J-PK-01, J-PK-06 |

## Fixtures and host qualification

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| PK-140 | The fixtures shall reproduce: the archives rebuild byte-for-byte, their digests equal `fixtures/archives/DIGESTS.json`, the goldens equal the output of the reference model and every `valid` document validates and every `invalid` document is rejected by its schema. | AC-PK ("real pinned fixture and a no-processkit fixture") | J-PK-01 |
| PK-141 | The host journeys shall run on `linux/amd64` with Docker only, under host isolation, and write `host-run.json` that validates against `schemas/host-evidence.schema.json`. | 14; harness-state HS-119 | J-PK-12, J-PK-13, J-PK-14, J-PK-15 |
| PK-142 | The host journeys shall run the opted-in workspace and the harness-only workspace from one project with and without the Feature, and shall show that each runs without the other's parts. | AC-PK; roadmap V1-15 demo | J-PK-12, J-PK-13 |
