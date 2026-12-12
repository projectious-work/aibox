---
title: "From aibox v0"
description: "Where each v0 processkit key goes in aibox v1: moved to the Feature, kept as a file, or dropped."
weight: 40
---

# From aibox v0

## Mapping table {#mapping-table}

The v0 keys of [processkit] are not read by aibox v1; the table lists each with its replacement. In v0, aibox fetched a pinned processkit release and installed it. In v1, processkit is a third-party Dev Container Feature that its publisher releases, and the Dev Container CLI installs it; see [Add processkit (or another content product) as a Dev Container Feature](../guides/processkit.md). A workspace without a content Feature is a complete harness-only workspace.

Dispositions: `moved` means the setting now lives in the Feature reference or in the options of the Feature, `kept` means the file or key is unchanged, and `dropped` means that v1 has no such setting.

| v0 | Disposition | In v1 | Why |
|---|---|---|---|
| [context].mode = processkit \| harness-only | dropped | none: harness-only is the only aibox state; processkit is present when its Feature is in the definition | aibox has no processkit mode |
| [processkit].source, version, branch, src_path, release_asset_url_template | moved | the reference of the processkit Feature in devcontainer.json, pinned by tag or digest | the publisher of the Feature owns what it installs and from where; the Dev Container CLI owns the pin |
| [context].schema_version, [context].packages, [process].packages, [skills].include/exclude, [agents].canonical/provider_mode | moved | options of the processkit Feature, defined by its publisher | selection and rendering are processkit knowledge (chapter 11) |
| aibox.lock [processkit] release_asset_sha256, installed_at, processkit_install_hash, cli_version | dropped | the digest of the Feature reference | aibox keeps no processkit lock |
| context/, AGENTS.md, context/templates/processkit/ mirror, .processkit-* files | kept | untouched project files | aibox v1 never writes them (PK-153) |
| content install mapping, legacy layout, rendering with 11 variables, three-way diff, Migration documents, never-overwrite rule, compliance check, command adapters | dropped | the processkit Feature and processkit's own tools | aibox writes no content product file |
| per-skill MCP merge into harness files, hooks, deregistration in harness-only mode, hard failure on a missing script | moved | the Feature calls aibox-harness merge under its owner; detach is the same call with an empty source | harness-state@v2 owner markers replace proof-based removal |
| [mcp].servers (team) and .aibox-local.toml [mcp].servers (personal) | kept | entries in the native harness files, preserved by the merge | harness-state@v2 |
| mcp gateway mode, host, port, path, lazy_catalog | moved | launch arguments of the entries that the Feature registers | aibox starts nothing and holds no gateway; the publisher chooses the arguments |
| mcp permissions allow/deny/ask generation | dropped | none; the user sets permissions in the harness | HS-057 |
| aibox apply self-heal, Reinstall, aibox reset | dropped | none | aibox does not manage content products |
| container.resource_thresholds.processkit_mcp_python_warn | kept | customizations.aibox.diagnostics.processkit_mcp_python_warn (workspace-customization@v1, V1-16 diagnostic) | a threshold, not an integration |
| fetch by cache, git clone, auto-tarball, credential helper | dropped | the Dev Container CLI fetch of the Feature | aibox fetches nothing |

## Dropped {#dropped}

6 rows of the table are dropped. aibox v1 has no processkit mode, no lock of processkit, no content install mapping, no rendering or three-way diff of content, no self-heal and no reset, and it fetches nothing itself. The permission lists that v0 generated for MCP servers are not generated: the user sets permissions in the harness, and no permission, allow-list or approval setting is written.

Your v0 `context/`, `AGENTS.md` and the `context/templates/processkit/` mirror stay untouched; aibox v1 never writes them.

## Migration is V1-20 {#migration-is-v1-20}

Conversion of v0 projects is V1-20. When it arrives, a v0 `[processkit]` configuration converts to a recommendation of a Feature reference and installs nothing: the report names the v0 source and version and shows the `devcontainer.json` snippet of the recipe with a placeholder for the reference. The converter does not invent a reference or a digest, and it leaves `context/`, `AGENTS.md` and the mirror untouched. Personal MCP entries stay as user entries.
