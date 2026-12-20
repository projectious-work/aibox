# Architecture: requirements

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable `aibox`, the container-local helper executables and the Features that deliver them. Names in `code` refer to `interfaces.json` unless a path is given. IDs are never reused. This specification describes what the product chapters, the ADRs, the frozen specifications and the code already decide; it adds no rule of its own.

## Precedence and reading rules

- `interfaces.json` prevails over this file for names, paths and lists. This file prevails over `journeys.md` and `overview.md`. `overview.md` is not normative.
- Column **Source** names what a requirement restates. A number such as `07` is a chapter of `docs/product/v1/`; `ADR-NNNN` is `docs/adrs/NNNN-*.md`; `slug@vN ID` is a requirement or member of a frozen specification; `ARC-nnn` and `SDC-015` are company standards. Chapters are provenance, not contract, where a frozen specification covers the topic.
- Column **Verified by** names journeys of `journeys.md`. Every requirement is verified by at least one journey, and a journey lists the requirements it covers.
- `docs/architecture/catalog.json` is a live file, not part of the frozen version; the specification owns its schema.
- Rules `C01` to `C17` of `interfaces.json` `checks` are run by `scripts/spec/check-architecture.py` with no Go toolchain. The Go tests of `internal/architecture` (rules A1 to A5) stay in force.
- Where a source and the code differ, this version states the code's name and lists the difference as an open point in `overview.md`.
- Frozen feature specifications keep their own requirements. A feature specification states the module it adds or changes and cites this one in `basis`.

## Concept

*arc42 section 1; this section replaces a separate `concept` specification (SPL-005).*

### Problem

Reproducible, AI-ready development containers are slow and risky to set up by hand. A developer must combine a base image, many tools, a terminal workspace, harness state and credentials, and must keep them current. An AI agent that may run the container lifecycle on the host adds a risk: a repository file or a prompt could make it widen its own authority. Version 0 solved the first problem with one Rust CLI that generated every file. Version 1 keeps the outcomes and builds on native Dev Container artifacts, so that the workspace stays valid without aibox.

### Users

| Persona | Needs from aibox | Source |
|---|---|---|
| P1 independent developer | A fast first start, chosen tools, persistent personal state, no second configuration language | 20 P1 |
| P2 workspace or platform operator | Review before a host build, recovery after an interrupted operation, a rebuild of one identified environment | 20 P2 |
| P3 repository or workspace agent (AI, in the container) | Explain the workspace, refresh a local presentation choice, hand off a lifecycle request without host authority | 20 P3 |
| P4 external management agent (AI, operator context) | Inspect an authorized target, request only what is granted, reconcile a disconnected request | 20 P4 |

### Scope

aibox is one Go module that builds the executable `aibox` (command line and stdio MCP server), container-local helper executables, opt-in Dev Container Features, Dev Container Templates, an embedded knowledge store and the documentation. `scope.inScope` lists the parts.

### Non-goals

aibox is not a host daemon, a container registry, a scheduler, a desired-state database, a Dev Container compiler, a plugin SDK, a secret broker, an AI planner, a configuration editor, an addon package manager or a generic host shell. It does not own processkit entities, infrastructure provisioning, the agent loop or cross-product orchestration. `scope.outOfScope` lists them.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-001 | aibox shall be a curated, reproducible AI development workspace distribution built on the Dev Container CLI, and a standard workspace shall remain usable without processkit, ainfra, Airunner or Kaits. | 01 R-PRODUCT, R-INDEPENDENCE | J-AR-01, J-AR-15 |
| AR-002 | aibox shall consist only of the parts listed in `scope.inScope`. | 01 R-CORE; 07 Applications and processes | J-AR-01 |
| AR-003 | aibox shall contain none of the things listed in `scope.outOfScope`. | 01 R-CORE, R-BOUNDARY; 03 (no config setter, no generic host exec); 07 (no daemon) | J-AR-01 |
| AR-004 | Where aibox works with ainfra, Harness or Airunner, Kaits or processkit, aibox shall use their documented interfaces and shall not copy their implementation; a missing interface shall be recorded as an integration gap. | 01 R-BOUNDARY; processkit-integration@v1 PK-151 | J-AR-01 |
| AR-005 | aibox shall preserve every supported user-facing v0.35.0 outcome or record its removal with a reason. | 01 R-PARITY; 11 | J-AR-01 |

## Quality goals

*arc42 section 10, ranked under ARC-069 as ISO/IEC 25010 characteristics with a quality attribute scenario each. The ranking is an editorial reading of chapters 1, 3, 13 and 18; the product chapters do not rank. This order is a proposal; the owner may change it.*

| Rank | Characteristic | Scenario (stimulus, environment, response, measure) | Requirements |
|---|---|---|---|
| 1 | Security (confidentiality, authenticity) | A process in the container or a repository file asks for a host lifecycle effect or a host credential. The request is refused before any side effect, and no host socket, credential or operator endpoint is in the container. | AR-006, AR-020, AR-022, AR-040 |
| 2 | Compatibility (interoperability, co-existence) | A project uses the upstream Dev Container CLI without the aibox executable. The workspace builds and starts, and removing aibox destroys no definition or data. | AR-009, AR-010, AR-038 |
| 3 | Reliability (recoverability, fault tolerance) | A mutating operation is interrupted or a child fails. The record names the last confirmed step and every completed or unknown effect, and no destructive step repeats blindly. | AR-030, AR-031, AR-032 |

## Context and scope

arc42 section 3. Diagrams are in `overview.md` section 3.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-006 | aibox shall keep the repository or workspace agent (in the container) apart from the external operator agent (on the host); authority shall come from process placement, OS permissions, mounted resources and reachable endpoints, and never from a flag or from hiding a tool. | 01 R-AUTHORITY; 13 Actors, assets and boundaries | J-AR-04, J-AR-09 |
| AR-007 | When `mcp serve` or a command starts, aibox shall run in exactly one context, `knowledge`, `local` or `operator`; the default shall be `knowledge`, the context `operator` shall need `--policy`, and the context `local` shall have no runtime client and no policy. | operator-interface@v4 OI-002, OI-030, OI-031, OI-032 | J-AR-09 |
| AR-008 | The executable `aibox` shall offer one command line and one stdio MCP server over the same use cases and shall open no network listener; a helper may accept connections only where a frozen feature specification allows it and the catalogue declares it (AR-021). | 01 R-CORE; 03 R-INTERFACES; operator-interface@v4 OI-170; workspace-preview@v2 PV-009 | J-AR-06 |
| AR-009 | aibox shall delegate Dev Container processing, build, up and exec to the public Dev Container CLI at the pinned version, and shall make native container-runtime calls only for stop, remove and inspect. | 01 R-CORE; 07 internal/runtime; environment-lifecycle@v2 `delegation` | J-AR-07, J-AR-15 |
| AR-010 | A standard workspace shall build and start with the upstream Dev Container CLI and no aibox executable on the host, and removing the aibox executable shall destroy neither the workspace definition nor stored user data. | 01 R-INDEPENDENCE | J-AR-15 |
| AR-011 | aibox shall read the fields it needs from native Dev Container files and shall never write a transformed replacement of them during normal operation. | 07 Applications and processes; 08 Managed output and refresh | J-AR-15 |
| AR-012 | aibox shall use only the external systems listed in `externalSystems`, and only the operator context shall call the Dev Container CLI and the container engine. | 07; docs-site architecture context page; environment-lifecycle@v2 `delegation` | J-AR-04 |

## Building blocks

arc42 section 5. The rules, roles and machine interfaces are in `interfaces.json`; today's packages, executables, dependencies and state locations are in the live catalogue `docs/architecture/catalog.json` (schema `schemas/catalog.schema.json`). A new package or executable needs only a catalogue entry in the same pull request; a new role, a changed role matrix or a new kind of external system needs a new version of this specification. The rules C01 to C17 are checked by `scripts/spec/check-architecture.py`.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-013 | Every Go package under `cmd/` and `internal/` shall be listed in the live catalogue `docs/architecture/catalog.json` with one role of `roles`, and every listed package shall exist. | 07 Proposed source tree (as realized, see Open points); operation-core@v1 `packages`; ARC-070 | J-AR-02, J-AR-14 |
| AR-014 | Where the catalogue limits a package with `mayImport`, the package shall import only what it lists. | 07 Direction of dependencies; ARC-008, ARC-070 | J-AR-02, J-AR-14 |
| AR-015 | A package shall import only packages whose role its role allows (`roleMayImport`), whatever the catalogue lists; `contract` shall import no package of the module, and no core package shall import an adapter. | 07 Direction of dependencies (`contract` has no adapter dependency); operator-interface@v4 `architecture` A3; ARC-008 | J-AR-02, J-AR-14 |
| AR-016 | The import graph of the module shall have no cycle. | ARC-016 | J-AR-02, J-AR-14 |
| AR-017 | Only the MCP adapter shall import the MCP SDK. | operator-interface@v4 OI-008, `architecture` A1; 07 Build and dependency discipline | J-AR-02, J-AR-14 |
| AR-018 | The MCP adapter shall import neither a `cmd` package nor `internal/output`, and only `cmd/aibox` shall import the MCP adapter. | operator-interface@v4 OI-008, `architecture` A2 | J-AR-02, J-AR-14 |
| AR-019 | `package main` shall exist only in a composition root (`entry-root`, `entry-helper`) or a build tool (`tool`). | 07 (`cmd/aibox`: process entry, adapter selection); ARC-009 | J-AR-02, J-AR-14 |
| AR-020 | The import closure of a container helper shall contain none of `internal/mcpserver`, `internal/lifecycle`, `internal/usecase`, `internal/operation` and the MCP SDK. | 01 R-AUTHORITY; 13 Container process; harness-state@v2 HS-084; terminal-workspace@v3 TW-003 | J-AR-03, J-AR-14 |
| AR-021 | Where a package or an executable reaches a network package, the catalogue shall declare it with `allowedBy`, the ID of a requirement of a frozen feature specification that allows it; an undeclared network package, or an `allowedBy` that the named version does not define, shall be a defect. | 13 (no outbound call without opt-in); terminal-workspace@v3 TW-003, TW-119; workspace-theme@v1 TH-105 | J-AR-03, J-AR-14 |
| AR-022 | Host effects shall stay in the operator path: only `cmd/aibox` and `internal/mcpserver` shall import `internal/lifecycle`; `internal/lifecycle` shall start children only through `internal/process`; and no source shall start a shell with `-c` or name a container runtime socket except the files that the catalogue lists in `hostEffects`, each with an `allowedBy` of the same kind. | 01 R-AUTHORITY; 03 R-EXECUTION; 07 (no import into `runtime` from a local workspace package); operation-core@v1 OPC-070 | J-AR-04, J-AR-14 |
| AR-023 | Every `cmd` directory shall be an executable of the catalogue, and the one specification named as its owner shall declare it, and no other specification shall. | 07 (one owner per module, ARC-014); terminal-workspace@v3 TW-003; workspace-review@v2 RV-002 | J-AR-05, J-AR-14 |
| AR-024 | Each operation of `operator-interface` `operations` shall have one use-case entry point that both adapters call, and each knowledge resource shall have one entry point that only the MCP adapter calls. | operator-interface@v4 OI-009, `architecture` A4 | J-AR-06 |
| AR-025 | Every Feature directory under `features/src` and every Template directory under `templates/src` shall have exactly one owner: `tool-catalog` for an aibox-owned catalog entry, `native-starters` for a Template, otherwise the one specification that declares the Feature. | 08 Feature composition contract; tool-catalog@v1 TOOL-001; native-starters@v1 NS-001; harness-state@v2 `ownedFeatures` | J-AR-05, J-AR-14 |
| AR-026 | Every machine interface of `machineInterfaces` shall have one id and one owning feature specification, and its evidence member shall exist in the latest version of the owner and be claimed by no other interface. | 03 R-INTERFACES, R-RESULT; ARC-014 | J-AR-05, J-AR-14 |
| AR-027 | For an equivalent logical request the CLI and the MCP server shall return equivalent result envelopes. | 03 R-INTERFACES; operator-interface@v4 `parity` | J-AR-06 |
| AR-028 | aibox shall register and expose an operation only when it is complete, and the registered operations shall be exactly those of `operations`. | 21 R-CODE; operator-interface@v4 OI-001, OI-006 | J-AR-06 |

## Runtime view

arc42 section 6.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-029 | A mutating operation shall run the steps `validated`, `authorized`, `locked`, `revalidated`, `executing`, `inspected`, `recorded` in this order, and no step shall start before the previous one has ended. | 07 Resource and operation state | J-AR-07 |
| AR-030 | aibox shall persist only non-secret operation records, with the states and forward-only transitions of `operation-core` `record`, and a record shall never hold a copied configuration file, a credential, raw child output or an authority grant. | 07 Resource and operation state; operation-core@v1 `record`; ARC-061 | J-AR-07 |
| AR-031 | When an earlier operation was interrupted, the next operation shall inspect the actual runtime and return recovery guidance before it retries any destructive step, and aibox shall not retry a rebuild or a removal blindly. | 03 R-EXECUTION; 07 Resource and operation state; 18 Environment membership and durable recovery | J-AR-07 |
| AR-032 | While a mutating operation runs for an environment, aibox shall hold the exclusive lock that is keyed by the canonical project root, the configuration path and the endpoint identity, and shall let conflicting operations wait for it. | 03 R-EXECUTION; operation-core@v1 OPC-060 | J-AR-07 |
| AR-033 | When an operation is cancelled or times out, aibox shall cancel the child process group, shall inspect the resulting state, and shall never report success after a child failed. | 03 R-EXECUTION; operator-interface@v4 OI-141, OI-146 | J-AR-07 |
| AR-034 | The CLI shall write only the result to standard output in JSON mode, the MCP server shall write only protocol messages to standard output, and human diagnostics shall go to standard error. | 03 Machine result and execution contract; operator-interface@v4 OI-170 | J-AR-08 |
| AR-035 | Every result shall be an envelope of the schema version `aibox.operation-result/v1` with a closed schema, and a receiver shall reject an unknown major version and unknown fields. | 03 R-RESULT; operation-core@v1 `schemas` | J-AR-08 |
| AR-036 | aibox shall map outcomes to the exit classes 0, 2, 3, 4, 5, 6, 124 and 130 of `operation-core` `exitCodes`. | 03 Machine result and execution contract; operation-core@v1 `exitCodes` | J-AR-08 |
| AR-037 | aibox shall start a child process only from an absolute executable with an argument vector, an explicit working directory and a bounded environment, and never through a shell built from repository strings. | 03 R-EXECUTION; operation-core@v1 OPC-070 | J-AR-04 |

## Deployment view

arc42 section 7.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-038 | aibox shall deliver its container-local code only through opt-in Dev Container Features, and a workspace that does not select a Feature shall contain none of its files. | 08 Feature composition contract; workspace-review@v2 RV-002; harness-sidebar@v1 SB-003; workspace-theme@v1 TH-002 | J-AR-15 |
| AR-039 | The aibox executable shall support Linux and macOS and shall fail closed on other platforms, and the Features shall support Debian 13 on amd64 and arm64. | operation-core@v1 OPC-065; tool-catalog@v1 `targets` | J-AR-15 |
| AR-040 | aibox shall mount no container-runtime socket, host home or broad host directory into a workspace in any starter or example. | 13 Boundaries; credential-transfer@v2 CT-003 | J-AR-09 |
| AR-041 | A Feature install shall verify each pinned input against its checksum or digest before it installs, and an unsupported version, base or architecture shall fail at build before any install. | 08 Feature composition contract; tool-catalog@v1; workspace-review@v2 RV-003 | J-AR-15 |

## Crosscutting concepts

arc42 section 8.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-042 | aibox shall resolve process settings from the layers built-in, system, user, project, environment file, environment and invocation in this order, and shall reject a value from a layer that the key does not allow instead of falling back. | 16 Configuration domains; settings-and-logging@v2 CFG-001, CFG-002, CFG-003 | J-AR-11 |
| AR-043 | aibox shall write persistent state only at the locations of the catalogue `state`, each with one owner, a data class and a retention, and shall keep no parallel desired-state store. | 07 Resource and operation state; 16 file hierarchy; 19 Local file ownership and recovery | J-AR-11, J-AR-14 |
| AR-044 | The operator policy shall live outside the project root and outside repository control; a repository setting may request a privilege and shall never grant it. | 13 Actors, assets and boundaries; environment-lifecycle@v2 LC-080, LC-081 | J-AR-09 |
| AR-045 | aibox shall keep logs apart from results and operation records, shall redact before it writes, and shall never write a log line to the MCP standard output. | 16 Semantic events, sinks and retention; 01 R-OBSERVABILITY; settings-and-logging@v2 `logging` | J-AR-11 |
| AR-046 | Authentication tokens, provider state, audio sockets and private MCP entries shall not reach image layers, Git, telemetry, guides, logs or records. | 13 Threats and negative controls; 17 | J-AR-13 |
| AR-047 | A destructive operation shall bind the runtime endpoint, the context, the native resource ID and the owned labels, shall never select a resource by display name or wildcard, and shall return `identity_changed` where the resource was replaced. | 03 R-RESULT, R-EXECUTION; 13 Threats and negative controls; environment-lifecycle@v2 `identity` | J-AR-07 |
| AR-048 | `refresh` shall write only declared managed files, shall refuse a symlink, a special file, an unexpected owner or unclaimed content, and shall keep the previous generation until the reload succeeds. | 08 Managed output and refresh; 13; terminal-workspace@v3 `files` | J-AR-11 |
| AR-049 | Every direct Go module of `go.mod` shall be listed in the catalogue `dependencies` with its purpose and its users, and the official Go MCP SDK shall be the only MCP protocol implementation. | 07 Build and dependency discipline; 13 Threats (dependency review) | J-AR-12, J-AR-14 |
| AR-050 | `gofmt` and `go vet` shall be authoritative, and the product code shall contain no placeholder implementation or dummy data. | 21 R-CODE; ARC-019 | J-AR-12 |
| AR-051 | aibox shall report a missing measurement as unknown and not as zero, and an error shall name the failed step, the affected resources, the completed effects and a safe next action. | 01 R-OBSERVABILITY; 03 R-RESULT | J-AR-08 |
| AR-052 | The maintainer architecture pages under `docs-site/content/docs/architecture` shall hold arc42 context, building blocks, crosscutting concepts, decisions and risks, and each phase shall update the sections it affects. | 21 R-CODE; ARC-046 | J-AR-10, J-AR-14 |

## Decisions

arc42 section 9. The decisions are ADR-0002, ADR-0003 and ADR-0005.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-053 | The command line shall follow style A: `aibox <command> [<subcommand>] [options]`, with `--name value` or `--name=value`, no short flag except `-h`, and a usage error for a repeated flag that is not repeatable. | ADR-0005; operator-interface@v4 `cli` | J-AR-12 |
| AR-054 | The command line shall be parsed by the parser that the flag table drives, and `cmd/aibox` shall not import the standard `flag` package. | ADR-0002; settings-and-logging@v2 CFG-056 | J-AR-12, J-AR-14 |
| AR-055 | The YAML form of a result shall be written by the encoder of `internal/output`, and that package shall import no YAML module. | ADR-0003; settings-and-logging@v2 OUT-003 | J-AR-12, J-AR-14 |

## Risks and technical debt

*arc42 section 11.* The risks and the differences between sources and code are listed in `overview.md` (section 11 and the decisions of the integration owner) and in `docs-site/content/docs/architecture/risks.md` (AR-052). They are not requirements.

## Security and data

*Satisfies SDC-015 and SPL-029. The threat model is a STRIDE reading of the trust boundaries in `interfaces.json` `trustBoundaries`; the table below states it per boundary.*

**External surfaces and trust boundaries.** The command line, the stdio MCP server, the helper executables, the files of the project, the Dev Container CLI and the container engine, the OCI registries and the tool sources. The five boundaries TB-1 to TB-5 are in `interfaces.json`.

| Boundary | Main STRIDE threats | Control | Checked by |
|---|---|---|---|
| TB-1 host operator to runtime | Spoofing a requester, tampering with a definition, elevation by a hook | Operator policy outside the repository, exact allowlist, frozen input digest | C10, J-AR-09 |
| TB-2 container process to workspace | Elevation to host authority, information disclosure | No host socket, operator endpoint or credential in the container; `local` context has no runtime client | C03, C08, C09, C10 |
| TB-3 workspace to host filesystem | Tampering through path or symlink | Native mounts only; real paths | C10, J-AR-09 |
| TB-4 image and Feature to supply chain | Tampering with a download | Pinned digests and checksums, verified before install | C12, C14 |
| TB-5 CLI and MCP to user and agent | Information disclosure, injection through child output or titles | Typed result, redaction, bounded output | C10, J-AR-13 |

**Data.** `docs/architecture/catalog.json` `state` lists every location that aibox creates, reads or stores, with its data class (user content, configuration, authorization, non-secret operational, diagnostic redacted, generated configuration, user preference, sensitive user data, build metadata, public product content), its writer, its owner and its retention. The persistent home is sensitive user data. aibox keeps it on `remove` and deletes it only with a confirmed `--purge-home` (AR-057).

**Secrets and credentials.** aibox needs none to run. A workspace receives a credential only through the opt-in native paths of `credential-transfer@v2`; aibox implements no cryptography, no secret provider and no broker (CT-005). A credential never reaches an image layer, Git, a log, a guide or a record (AR-046).

**Authentication and authorization.** There is no network authentication: the MCP server speaks stdio only (AR-008). Authorization is the process context plus, for the operator, a policy file and grants outside the repository (AR-007, AR-044). There are no tenants.

**Cryptography.** aibox implements none (CT-005). It uses SHA-256 digests for input binding and pinned artifacts, and relies on the Dev Container CLI, the registries and the tool producers for signatures.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| AR-056 | At each trust boundary of `trustBoundaries` aibox shall apply the control that the catalogue states, and each boundary shall name the rules that check it. | 13 Actors, assets and boundaries; SDC-015 | J-AR-13 |
| AR-057 | aibox shall give each state location of the catalogue `state` a data class and a retention, and shall delete no volume, image, network or file other than the one home volume of a confirmed `--purge-home`. | environment-lifecycle@v2 `retention`; SDC-015 | J-AR-13 |

**Rule IDs that do not apply, with reason.** `PRF-036` rules about performance targets: this specification sets none, the limits are in `operation-core@v1` `limits` and chapter 18. Rules about multi-tenant isolation do not apply: aibox is a single-user tool.
