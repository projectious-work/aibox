# Architecture: overview

Not normative. `requirements.md`, `interfaces.json` and `journeys.md` are the contract. This is the first version (`architecture@v1`). It covers the concept as well (SPL-005) and has no `basis`. It follows *arc42* and draws *C4-Diagrams* as text (Mermaid). Every diagram names its question, its sources and a text alternative. The code was read at commit `6f891ee14` (main).

## Approval

Frozen 2026-12-20 by the integration owner under the owner's delegated approval of 2026-12-04. It is not an answer of the owner, who may veto it; the order of the quality goals in particular is a proposal.

## 1. Introduction and goals

aibox v1 is a curated Dev Container workspace distribution with a Go operation core, an MCP-first interface and a thin CLI. The concept (problem, users, scope, non-goals) is in `requirements.md`. The three top quality goals (security, compatibility, reliability) and their scenarios are in `requirements.md` and in section 10 below.

## 2. Constraints

- One Go module, `go 1.27.0`, one distributable `aibox` executable, plus helper executables in Features (07).
- Container semantics belong to the public Dev Container CLI 0.89.0, pinned and checksummed (01 R-CORE; `tools/vendor/`).
- The MCP server speaks stdio only and uses the official Go SDK (OI-170; 07).
- Company standards, vendored in `.standards/`. The modularization level is the default (`minimal`): `modules.toml` is not used, and the fitness functions are the checker of this specification and `internal/architecture`.
- Linux and macOS for the executable; Debian 13 on amd64 and arm64 for the Features.

## 3. Context and scope

**Question:** who and what is outside aibox, and which party may do what? **Level:** C4 context. **Sources:** 01 R-AUTHORITY; 13; `interfaces.json` `contexts`, `externalSystems`; docs-site `architecture/context.md`.

```mermaid
C4Context
  title aibox v1: system context (architecture@v1)
  Person(dev, "Developer (P1) and operator (P2)", "Edits the project, runs the workspace on an authorized host")
  Person(opagent, "Operator agent (P4)", "External management agent on the host, acting for the human")
  Person(wagent, "Workspace agent (P3)", "AI agent inside the container")
  System(aibox, "aibox", "Go executable, helper executables, Features, Templates, embedded knowledge")
  System_Ext(project, "Project repository", ".devcontainer files, user-owned")
  System_Ext(dccli, "Dev Container CLI 0.89.0", "Build, up, exec, Feature installation")
  System_Ext(engine, "Container engine", "Docker or Podman")
  System_Ext(registry, "OCI registries and tool sources", "Features, Templates, pinned release assets")
  Rel(dev, aibox, "runs commands (operator or local context)")
  Rel(opagent, aibox, "calls MCP tools over stdio (operator or knowledge context)")
  Rel(wagent, aibox, "calls local commands and MCP tools; no host authority")
  Rel(aibox, project, "reads; never rewrites")
  Rel(aibox, dccli, "delegates build, up, exec (operator context only)")
  Rel(aibox, engine, "stop, remove, inspect (operator context only)")
  Rel(dccli, engine, "builds and starts the container")
  Rel(dccli, registry, "pulls Features")
```

Legend: person, system and external system as in the C4 model; an arrow names who starts the action and the action. Text alternative: three kinds of person use aibox. Only the operator context reaches the Dev Container CLI and the engine; every actor in the container has no such path.

## 4. Solution strategy

- Native first: the workspace is a standard Dev Container; aibox adds Features, Templates and a typed interface (01 R-REUSE).
- Hexagonal: use cases in the core, two adapters (CLI, MCP), one composition root per executable (07; ARC-006 to ARC-009).
- Authority by placement: the same executable runs in three contexts; the process placement and the policy file decide (13).
- Small durable state: operation records only; no desired-state store (07).
- Fitness functions: dependency rules are checked by scripts, not by review (ARC-070).

## 5. Building blocks

**Question:** which executables and deployable parts exist, and who owns each? **Level:** C4 container. **Sources:** the catalogue `executables`, `interfaces.json` `features`; owners are the frozen specifications named there.

```mermaid
C4Container
  title aibox v1: containers (architecture@v1)
  Person(user, "Developer, operator or agent")
  System_Boundary(host, "host (operator and knowledge contexts)") {
    Container(aibox, "aibox executable", "Go; cmd/aibox", "CLI and stdio MCP server; contexts knowledge, local, operator")
    Container(audiohost, "aibox-audio (host copy)", "Go; cmd/aibox-audio", "Read-only host checks, prints a plan")
  }
  System_Boundary(ws, "Dev Container (local and knowledge contexts)") {
    Container(local, "aibox executable (local)", "Go; cmd/aibox", "Same binary; no policy, no runtime client")
    Container(term, "terminal helpers", "Go; aibox-tmux, aibox-agent-signal, aibox-status", "Feature workspace/terminal")
    Container(theme, "aibox-theme", "Go; cmd/aibox-theme", "Feature workspace/theme")
    Container(harness, "aibox-harness", "Go; cmd/aibox-harness", "Feature workspace/runtime")
    Container(review, "aibox-review", "Go; cmd/aibox-review", "Feature workspace/review")
    Container(audio, "aibox-audio (container)", "Go; cmd/aibox-audio", "Feature audio/diagnostics")
    Container(planned, "preview and sidebar helpers", "planned; aibox-preview, aibox-tex, aibox-copy, aibox-pdf-server, aibox-sidebar", "Features workspace/preview, workspace/sidebar")
  }
  ContainerDb(feat, "Tool Features and Templates", "features/src, templates/src", "Standard Dev Container packages")
  System_Ext(dccli, "Dev Container CLI")
  Rel(user, aibox, "commands, MCP over stdio")
  Rel(aibox, dccli, "build, up, exec (operator only)")
  Rel(dccli, feat, "installs Features at build")
  Rel(feat, term, "delivers")
  Rel(user, local, "refresh, inspect, logs")
```

Legend: dashed or solid boundaries mark the place; "planned" is a part of a frozen specification that the code does not contain yet. Text alternative: one `aibox` executable runs on the host and in the container. Helpers exist only in the container, delivered by opt-in Features. The host copy of `aibox-audio` only reads and prints.

**Question:** which Go package may import which? **Level:** C4 component of the Go module, by role. **Sources:** the catalogue `packages`, `interfaces.json` `roleMayImport`; imports read from the code at the commit named above.

```mermaid
flowchart LR
  subgraph entry["entries (composition roots)"]
    root["cmd/aibox"]
    helpers["cmd/aibox-tmux, aibox-agent-signal, aibox-status, aibox-theme, aibox-harness, aibox-review, aibox-audio"]
  end
  subgraph adapters["adapters"]
    mcp["internal/mcpserver"]
    out["internal/output"]
  end
  subgraph core["core: use cases and lifecycle"]
    uc["internal/usecase"]
    lc["internal/lifecycle"]
    kn["internal/knowledge"]
    lr["internal/logread"]
    ins["internal/inspection"]
    rf["internal/terminal/refresh"]
  end
  subgraph domain["domain"]
    hs["internal/harnessstate"]
    cd["internal/credentialdelivery"]
    th["internal/theme"]
    tp["internal/terminal/plan"]
  end
  subgraph found["foundation"]
    pr["internal/process"]
    op["internal/operation"]
    st["internal/settings"]
    lg["internal/logging"]
    rd["internal/redact"]
    pj["internal/project"]
  end
  ct["internal/contract"]
  hl["helper libraries: internal/terminal/session, internal/review, internal/audiodiag, internal/harnesslaunch, internal/harnessmerge"]
  root --> mcp
  root --> out
  root --> uc
  root --> lc
  root --> rf
  mcp --> uc
  mcp --> lc
  mcp --> kn
  mcp --> lr
  mcp --> rf
  uc --> ins
  lc --> pr
  lc --> op
  lc --> cd
  rf --> tp
  rf --> hs
  ins --> hs
  ins --> cd
  uc --> st
  uc --> lg
  op --> ct
  pr --> pj
  st --> pj
  lg --> rd
  helpers --> hl
  hl --> hs
  hl --> th
  hl --> lg
  uc --> ct
  out --> ct
```

Legend: an arrow `a --> b` means package `a` imports package `b`; the diagram shows the arrows that carry meaning for the rules, not every import (the complete rule is the role matrix). The package `contract` has no outgoing arrow. Text alternative: entries sit on top, adapters and core in the middle, foundation and the contract at the bottom; helpers use their own libraries and the domain packages, and never the core or the adapters.

The packages, with role and purpose, are listed in the live catalogue `docs/architecture/catalog.json`. The specification holds the roles and the role-to-role matrix; the catalogue holds today's packages. Chapter 7 proposes other package names; see Decisions of the integration owner.

## 6. Runtime view

**Question:** what happens in a mutating operation, and how does an interruption look? **Level:** sequence (flow across containers) and state (record lifecycle). **Sources:** 07 Resource and operation state; operation-core@v1 `record`; environment-lifecycle@v2 `record`, `lock`.

```mermaid
sequenceDiagram
  title Mutating operation, for example start_environment (operator context)
  participant C as client (CLI or MCP)
  participant A as adapter
  participant U as use case (lifecycle)
  participant L as lock and record
  participant D as Dev Container CLI
  C->>A: request (typed input, expected input digest)
  A->>U: normalized request
  U->>U: validate, then authorize against the operator policy
  U->>L: acquire exclusive lock (root, config, endpoint)
  U->>U: revalidate the input digest
  U->>L: save record: executing, one unknown effect
  U->>D: argument vector, bounded environment (process group)
  D-->>U: exit status and redacted output tail
  U->>U: inspect the runtime (never trust the exit code alone)
  U->>L: save record: inspected, then terminal state
  U-->>A: result envelope
  A-->>C: one envelope (JSON) or MCP result
```

Text alternative: the adapter hands a typed request to the use case. The use case validates, authorizes, locks, revalidates, writes a record before the child starts, runs the child, inspects the runtime and writes the final record. Nothing runs before authorization.

```mermaid
---
title: Operation record states (operation-core@v1 record.transitions)
---
stateDiagram-v2
  [*] --> validated
  validated --> authorized
  validated --> refused
  validated --> failed
  authorized --> executing
  authorized --> inspected
  authorized --> no_change
  authorized --> refused
  authorized --> failed
  executing --> inspected
  executing --> partial
  executing --> failed
  executing --> cancelled
  executing --> timed_out
  inspected --> succeeded
  inspected --> failed
  inspected --> partial
  inspected --> rebuild_required
```

Legend: terminal states are `succeeded`, `no_change`, `failed`, `cancelled`, `partial`, `timed_out`, `refused`, `rebuild_required`; `inspected` may lead to any of them, the diagram shows four. Text alternative: a record starts at `validated`, moves only forward, and ends in one terminal state.

## 7. Deployment view

**Question:** where does each part run and what can it reach? **Level:** deployment. **Sources:** 01 R-AUTHORITY; 13; `interfaces.json` `contexts`, `trustBoundaries`.

```mermaid
flowchart TB
  subgraph hostbox["host (human or operator agent)"]
    hexe["aibox: operator and knowledge contexts"]
    pol[("operator policy, outside the project")]
    st[("operation records and locks")]
    dc["Dev Container CLI 0.89.0"]
    eng["container engine"]
  end
  subgraph cont["Dev Container (container user)"]
    lexe["aibox: local and knowledge contexts"]
    hlp["helper executables from Features"]
    home[("persistent home volume")]
    proj[("project mount")]
  end
  hexe -->|"reads"| pol
  hexe -->|"writes"| st
  hexe -->|"build, up, exec"| dc
  dc --> eng
  eng -->|"starts"| cont
  lexe --> proj
  hlp --> home
  cont -. "no host socket, no operator endpoint, no host credential" .- hostbox
```

Legend: a dotted line marks the trust boundary TB-2; solid arrows say who starts the action. Text alternative: the operator context, the policy and the engine are on the host; the container holds the local context, the helpers and the user's data, and has no path back to the host.

## 8. Crosscutting concepts

Settings layers (AR-042); operator policy outside the repository (AR-044); logs apart from results (AR-045); redaction (AR-046); exact resource identity (AR-047); managed output (AR-048); no shell and bounded child environment (AR-037); closed, versioned result schemas (AR-035); explicit state machine for records (AR-030); pinned dependencies (AR-049). The detail is in the frozen feature specifications named as owners in `interfaces.json`.

## 9. Architecture decisions

| Decision | Where | Effect on this specification |
|---|---|---|
| ADR-0002 Replace the standard flag parser | `docs/adrs/0002-*.md` | AR-054 |
| ADR-0003 Hand-written YAML encoder | `docs/adrs/0003-*.md` | AR-055 |
| ADR-0005 CLI command grammar, style A | `docs/adrs/0005-*.md` | AR-053 |
| Go core, delegation to the Dev Container CLI, package boundaries | chapter 7 of the product description; no ADR | AR-009, AR-013 to AR-022 |
| Feature grouping and per-tool qualification | `DEC-20261002_0046-SmoothLotus`, `DEC-20261002_0054-AmberCompass` in `archive/processkit/decisions/` | AR-025, AR-041 |

ADR-0001 concerns the development setup, not the product, and ADR-0004 concerns two frozen specifications; neither is cited.

## 10. Quality requirements

The three scenarios are in `requirements.md` (Quality goals). Further qualities that the frozen specifications state with measures (limits, timeouts, output bounds) are in `operation-core@v1` `limits` and chapter 18; this version adds none.

## 11. Risks and technical debt

- **Names differ from chapter 7** (decision 1 below). The mapping is the catalogue `chapter7Mapping`.
- **Planned parts are in frozen specifications but not in the code:** the preview and sidebar helpers, `doctor`, the migration utility (roadmap V1-13, V1-16, V1-17, V1-20). They have no catalogue entry until they exist; the checker fails on a `cmd` directory or package without an entry.
- **Container helpers call `aibox`:** `aibox-theme choose` runs `aibox refresh --scope tmux`, and `internal/terminal/session` runs `aibox refresh` on reload. The frozen specifications state this; rule A5 concerns the adapters only.
- **Network-capable helpers:** `aibox-status` (provider status, opt-in) and `aibox-theme` (unix socket only). They are declared in the catalogue, each with the requirement that allows it, and nowhere else may a network package appear.
- **The local context is not a security boundary until V1-21** (OI-035): a host that starts it can read what the user can read.
- **A new package or executable needs a catalogue entry** in the same pull request. A new role, a changed role matrix or a new kind of external system needs a new version of this specification.

## 12. Glossary

Context: the authority under which a process runs (`knowledge`, `local`, `operator`). Operator: a human, or an agent on the host, acting under an operator policy. Helper: a container-local executable delivered by a Feature. Feature: a Dev Container Feature. Use case: one entry point of the application core. Adapter: CLI or MCP code that calls use cases.

## Decisions of the integration owner (delegated, not the owner's answers) and points still open

The integration owner decided the following on 2026-12-20 under the owner's delegated approval. They are not answers of the owner.

1. **Package names follow the code.** Chapter 7 (Proposed source tree) names `app`, `config`, `policy`, `identity`, `devcontainer`, `runtime`, `diagnostic`, `migration`, `workspace`, `guidance`, `mcp`, `cli`. The code has `usecase`, `lifecycle`, `settings`, `knowledge`, `mcpserver`, `terminal/refresh`. The catalogue `chapter7Mapping` maps the names.
2. **Stale risk page corrected.** `docs-site/content/docs/architecture/risks.md` no longer says that no import-boundary test exists.
3. **ADR-0003.** `go.yaml.in/yaml/v3` is in `go.mod` and is imported by `internal/lifecycle` to read Compose files; the result encoder in `internal/output` stays hand-written. ADR-0003 carries a dated note. Rule C17 checks that `internal/output` imports no YAML module.
4. **ADR path.** New files use `docs/adrs`. `operator-interface@v4` `cli.adr` and the docs-site decisions page name `docs/adr/`; the frozen text stays.
5. **"No daemon"** means no host daemon and no background service that aibox starts on its own. The opt-in preview sidecar `aibox-pdf-server` is covered by its feature specification (`workspace-preview`).
6. **Command mapping** is as in `operator-interface@v4` (`inspect` to `inspect_workspace`, `status` to `inspect_environment`, plus `check_workspace`), not as in the table of chapter 3.
7. **Concept** follows chapter 1. `AGENTS.md` (About) still describes the v0 scope.
8. **This specification is normative.** The docs-site architecture pages explain it and link to it by source file.
9. **Quality order** security, compatibility, reliability is a proposal. The owner may change it.
10. **Operation sequence.** This specification states an order of effects (AR-029). The state names belong to `operation-core@v1` `record` and to `environment-lifecycle@v2` `record.steps`; no specification maps them to the order, and none needs to.
11. **Helpers run `aibox`** (`aibox-theme choose`, `internal/terminal/session/reload.go`). The frozen specifications state this and rule A5 concerns the adapters only. Recorded, not a violation.
12. **Company standards check.** `python3 .standards/standards.py check` reports "generated views stale" for `.claude/skills/*` in a worktree that has no such directory; it is not caused by this specification.
13. **Rules corrected after checking the branches that merge next** (`feat/v1-13-previews-latex`, `feat/v1-16-impl`, read-only, with catalogue entries added in a scratch copy): AR-008 now limits "no network listener" to the executable `aibox` and lets a helper accept connections where a frozen feature specification allows it (`aibox-pdf-server`, PV-009); the external system EX-3 (OCI registries) names `doctor` online reads (DR-015) as a second caller. The package `internal/doctor` has the role `contract` because the CLI renderer imports it.
