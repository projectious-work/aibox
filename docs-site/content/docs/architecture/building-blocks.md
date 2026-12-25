---
title: Building blocks
description: "C4 container view, Go packages, Templates, tool Features and the acceptance harness of aibox v1."
weight: 20
---

# Building blocks

aibox v1 has two kinds of building block. The **Go executable** inspects a
project and, in later phases, operates on it. The **native artifacts**,
Templates and tool Features, are standard Dev Container packages that work
without the executable. Generators and tests keep both in step with the
specification.

## C4 container view

```mermaid
C4Container
  title aibox v1 containers (V1-06)
  Person(dev, "Developer or operator agent")
  System_Boundary(aibox, "aibox repository") {
    Container(exe, "aibox executable", "Go 1.27", "CLI and stdio MCP server; read-only inspect_workspace and doctor (check_workspace, check_environment); layered settings, events to stderr and a rotating log file")
    Container(tpl, "Templates", "Dev Container Templates", "templates/src/minimal, templates/src/curated; render.mjs")
    Container(feat, "Tool Features", "Dev Container Features, POSIX sh", "features/src: 117 aibox-owned Features")
    ContainerDb(cat, "Interface catalog", "JSON", "docs/specs/tool-catalog/v1/catalog/v1-05-features.json")
    Container(gen, "Feature tooling", "Bash, Node.js", "scripts/v1-05-features.sh: generate, check, docs, test, publish")
    Container(acc, "AC-TOOLS harness", "Python 3", "tests/acceptance/v1-05")
    Container(docs, "Documentation site", "Hugo", "docs-site")
  }
  System_Ext(dccli, "Dev Container CLI 0.89.0")
  System_Ext(reg, "OCI registry")

  Rel(dev, exe, "inspect, mcp serve")
  Rel(dev, tpl, "applies")
  Rel(gen, cat, "reads")
  Rel(gen, feat, "generates metadata and library copies")
  Rel(gen, docs, "generates tool-catalog.md")
  Rel(gen, reg, "publishes through the CLI")
  Rel(acc, gen, "runs publish")
  Rel(acc, dccli, "builds disposable workspaces")
  Rel(acc, exe, "checks CLI/MCP inspection")
  Rel(dccli, reg, "pulls Features")
  Rel(exe, reg, "doctor --online: one anonymous HTTPS manifest request per reference")
  UpdateLayoutConfig($c4ShapeInRow="4", $c4BoundaryInRow="1")
```

## The Go executable

One module, `github.com/projectious-work/aibox`, builds one binary from
`cmd/aibox`. The table lists the packages that exist and the chapter 7
responsibility each one realizes.

| Package | Responsibility | Chapter 7 role |
|---|---|---|
| [`cmd/aibox`](https://github.com/projectious-work/aibox/tree/main/cmd/aibox) | Composition root: the command-line parser driven by the flag table (`cmdline.go`), settings resolution before the operation, logger and file sink start, SIGINT/SIGTERM handling, rejection output, exit code | `cmd/aibox`, and the CLI adapter (`internal/cli` does not exist yet) |
| [`internal/usecase`](https://github.com/projectious-work/aibox/tree/main/internal/usecase) | `InspectWorkspace`, shared by CLI and MCP; `Execute` with the time limit, cancellation and the required-sink rule; the effective-configuration view; request IDs. Ports: `Inspector`, `Events`, `SinkHealth` | `internal/app` |
| [`internal/settings`](https://github.com/projectious-work/aibox/tree/main/internal/settings) | The key catalog; loading of the system and user files, the project layer, environment files, the environment and the flags; precedence, authority and failure order; XDG paths and log-file confinement. Reads only, through the `FileSystem` port | `internal/config` |
| [`internal/logging`](https://github.com/projectious-work/aibox/tree/main/internal/logging) | Event model, level filter, plain and JSON Lines encoders, bounded queue, stderr sink, file sink with lock, rotation and retention | `internal/logging` |
| [`internal/redact`](https://github.com/projectious-work/aibox/tree/main/internal/redact) | Known secrets, secret shapes and the home prefix; a streaming writer for child output | Part of `internal/logging` |
| [`internal/output`](https://github.com/projectious-work/aibox/tree/main/internal/output) | Result as JSON, block YAML or a human summary; colour rule; terminal check; bootstrap diagnostic | `internal/output` |
| [`internal/mcpserver`](https://github.com/projectious-work/aibox/tree/main/internal/mcpserver) | Fixed MCP registry with the read-only `inspect_workspace` tool (`effectiveConfig` input); settings fixed at start; one event scope per call | `internal/mcp` |
| [`internal/inspection`](https://github.com/projectious-work/aibox/tree/main/internal/inspection) | Reads the native declaration and returns the inspection payload, including selected Feature references without options; stops when its context ends | Read side of `internal/project` |
| [`internal/handover`](https://github.com/projectious-work/aibox/tree/main/internal/handover) | Reads a [target handover](../target-handover.md) of ainfra and the target policy, and decides whether the handover is accepted; no network, no child process | Core |
| [`internal/contract`](https://github.com/projectious-work/aibox/tree/main/internal/contract) | Result envelope, `inspect_workspace` payload with `settingsSources` and `overridden`, outcomes, error codes, warnings, exit-code mapping | `internal/contract` |
| [`internal/project`](https://github.com/projectious-work/aibox/tree/main/internal/project) | Canonical project root, confined file paths, input manifest and digest | `internal/project` |
| [`internal/process`](https://github.com/projectious-work/aibox/tree/main/internal/process) | No-shell child runner with bounded, redacted output and process-group cancellation; executable resolution with byte digest | `internal/process` |
| [`internal/operation`](https://github.com/projectious-work/aibox/tree/main/internal/operation) | Exact-environment advisory lock, durable operation records, interruption classification | `internal/operation` |
| [`internal/migrate`](https://github.com/projectious-work/aibox/tree/main/internal/migrate) | One-time, in-place migration of a v0 project: plan with digest, apply with journal, backup and resume, rollback that deletes nothing (`migrate preview`, `apply`, `rollback`) | `internal/migration` |
| [`internal/doctor`](https://github.com/projectious-work/aibox/tree/main/internal/doctor) | The check model of `doctor@v3`: the closed registry of 45 finding codes, the checks over a project tree and injected facts (`Project` and `Facts` are its ports), the order, the `complete` flag and the exit class. It starts no process, opens no socket and writes nothing. `OSProject` reads the files of the project without leaving it. | Check model |
| [`internal/doctor/seam`](https://github.com/projectious-work/aibox/tree/main/internal/doctor/seam) | The few values that a test may replace (probe root, clock, registry host and certificate authority); the release build returns the production values and reads no variable. | Test seam |
| [`internal/doctorfacts`](https://github.com/projectious-work/aibox/tree/main/internal/doctorfacts) | The adapters of the ports of the doctor: the container files, the credential sources of the host (`stat` and `access` only, never opened) and the anonymous **registry client** of `feature.lock-current`. This is the only package of the executable that opens a network connection. | Adapter, network client |
| [`internal/jsonc`](https://github.com/projectious-work/aibox/tree/main/internal/jsonc) | The one entry to the parsing of JSON with comments: one check of the nesting depth (10000 levels) before every parse of a definition, a manifest, a lock file or a settings file. | Shared parsing |
| [`internal/schematest`](https://github.com/projectious-work/aibox/tree/main/internal/schematest) | Test-only checker of documents against the frozen contract schemas | Test support |

The contract for these rules (roles, the role-to-role import matrix, helper limits, owners) is the specification `architecture@v1` (`docs/specs/architecture/v1/` in the repository); this page explains it. The list of packages is the catalogue `docs/architecture/catalog.json`.

Dependencies point inwards. `cmd/aibox` composes the graph; the two adapters
call the use case; the use case returns `contract` values.

```mermaid
flowchart LR
  main[cmd/aibox] --> usecase
  main --> mcpserver
  main --> settings
  main --> logging
  main --> output
  mcpserver --> usecase
  mcpserver --> settings
  mcpserver --> contract
  usecase --> contract
  usecase --> inspection
  usecase --> settings
  usecase --> logging
  usecase --> redact
  logging --> redact
  output --> contract
  output --> redact
  settings --> project
  inspection --> contract
  inspection --> project
  operation --> contract
  operation --> project
  process --> project
```

`process` and `operation` are tested foundations for lifecycle work. No use
case calls them yet, because nothing up to V1-06 starts a child process or
mutates a runtime. The remaining chapter 7 packages (`policy`, `identity`,
`devcontainer`, `runtime`, `diagnostic`, `guidance`, `workspace`) are
**Planned** in the phases that need them, starting with
V1-08.

### Runtime view: inspect a workspace

1. `cmd/aibox` parses the command line against the flag table. A usage
   error stops here: one `settings.rejected` event, then the
   `invalid_request` envelope (with `--format json` or `yaml`) or the
   bootstrap diagnostic, exit 2. `version` and `help` read no settings.
2. `settings.Load` reads the system and user files, the environment files,
   the process environment and the flags; `Resolve` adds the project layer
   of the selected `devcontainer.json` and returns the first defect in
   failure order, or the resolved values with their sources. Nothing is
   written.
3. The logger starts with the resolved level and format; if `logging.file`
   is set, the file sink is opened first. `settings.resolved` is emitted.
4. `usecase.InspectWorkspace` emits `operation.started` and runs the
   inspection under `Execute`: a deadline from `execution.timeoutSeconds`
   (default 30 seconds) and the SIGINT/SIGTERM context.
5. `inspection` confines `.devcontainer/devcontainer.json` to the root,
   hashes it into the input manifest digest, and parses it as JSONC
   (`tailscale/hujson`) to list the `features` keys. Option values are never
   echoed. The result has `state: unknown`, because no runtime was
   consulted. With `--effective-config`, the use case appends the redacted
   settings entries and `settingsSources`.
6. The use case emits `operation.validated` (on success), `operation.cancelled`
   (on interruption) and `operation.finished`, and adds `log_sink_degraded`
   if the file sink failed. The logger flushes for at most 2 seconds.
7. `output` writes the result as human text, JSON or YAML; the exit code
   follows the result.

`mcp serve` runs steps 2 and 3 once at start (without a project), emits
`process.started` and `settings.resolved` under a process ID, and, per tool
call, adds the project layer of the called project and runs steps 4 to 6
with the call's request ID. It emits `process.finished` when stdin closes.

### Runtime view: migrate a v0 project

`aibox migrate preview|apply|rollback` moves a v0 project to the v1 layout in
place (`docs/specs/v0-migration/v1`). The three commands call one use case
each in `internal/migrate`. The MCP tools `migrate_preview`,
`migrate_apply` and `migrate_rollback` of the operator context call the same
three use cases; apply and rollback need a policy grant for the plan digest
instead of `--yes`.

1. **Preview** reads the project below its root without following links,
   maps it with the catalogue of the specification and returns the plan:
   outputs, findings, acknowledgements and a digest. It writes nothing,
   writes no operation record and starts no process. The plan is a pure
   function of the files, the decisions file and the Template.
2. **Apply** needs `--yes` with the plan identifier and the digest, asks the
   container engine for its identity once (read only), takes the exclusive
   environment lock and recomputes the plan. Where the digest differs it
   stops with `input_changed`. It then records, backs up each replaced file
   with its bytes and mode, stages every output as a journaled temporary
   file, validates the staged definition, activates (a no-replace rename or
   a hard link for a new file, a rename for a replaced one), verifies and
   commits. Every durable effect appends one checksummed line to the
   journal in `${XDG_STATE_HOME:-$HOME/.local/state}/aibox/migrations/<planId>/`
   (state location ST-14), so an interrupted apply resumes where it stopped.
3. **Rollback** restores each replaced file from its backup and moves every
   file that the migration created, or that you changed afterwards, into
   `rolled-back/<time>/` of the same directory. It deletes nothing. It has
   its own journal records and resumes as well.

A killed apply or rollback leaves its operation record in `executing`. The
next apply or rollback of the same plan closes it, under the environment
lock, as `partial` or `cancelled`.

The migration never starts a container, builds an image or pulls anything.

## Native artifacts

### Templates

[`templates/src/minimal`](https://github.com/projectious-work/aibox/tree/main/templates/src/minimal)
and
[`templates/src/curated`](https://github.com/projectious-work/aibox/tree/main/templates/src/curated)
are standard Dev Container Template sources. `templates/render.mjs` applies
one to a project with the standard option substitution and refuses to
overwrite existing configuration. The output belongs to the project. The
rendered examples under
[`examples/`](https://github.com/projectious-work/aibox/tree/main/examples)
(`minimal`, `customized`, `custom-user`, `bind-home`) are the fixtures for
schema checks, host runs and the inspection demo.

### Tool Features

The frozen interface catalog,
[`docs/specs/tool-catalog/v1/catalog/v1-05-features.json`](https://github.com/projectious-work/aibox/blob/main/docs/specs/tool-catalog/v1/catalog/v1-05-features.json),
defines 39 groups and 120 Features: 117 owned by aibox and 3 upstream
Features referenced by digest. Groups take one of three shapes:

| Shape | Groups | Features |
|---|---|---|
| `single` | 18 | One tool Feature |
| `atomic` | 3 | One Feature installs every coupled member; no member or bundle Feature |
| `semantic` | 18 | One Feature per member and an `all` bundle that only lists members in `dependsOn` |

Each aibox Feature lives in `features/src/<catalog-id>/`. Its directory holds
three kinds of file:

- `install.sh`, written by hand: the tool-specific installation.
- `devcontainer-feature.json` and `lib/catalog.sh`, generated from the
  catalog entry: metadata, options, dependencies and guard data.
- `lib/aibox-feature.sh`, a generated copy of the shared library
  [`features/lib/aibox-feature.sh`](https://github.com/projectious-work/aibox/blob/main/features/lib/aibox-feature.sh).
  Each Feature is packaged alone, so the library travels as a copy.

### Feature tooling

[`scripts/v1-05-features.sh`](https://github.com/projectious-work/aibox/blob/main/scripts/v1-05-features.sh)
fronts `scripts/v1-05-features.mjs`:

| Command | Effect |
|---|---|
| `generate` | Regenerates the generated files of every Feature from the catalog and the library. |
| `check [--complete]` | Fails when a generated file or the tool catalog page drifts. |
| `docs` | Regenerates [`docs-site/content/docs/tool-catalog.md`](../tool-catalog.md). |
| `test` | Runs the component tests in `features/test/`. |
| `publish --registry <host>/<prefix>` | Stages each Feature, rewrites aibox `dependsOn` and `installsAfter` references to that registry, and publishes through the pinned Dev Container CLI with the tags `<version>`, `<major>` and `<major>.<minor>`. |

## Tests and evidence

| Layer | Location | What it proves |
|---|---|---|
| Go unit, component and black-box tests | `internal/*/*_test.go`, `cmd/aibox/*_test.go` | Path safety, runner limits and cancellation, records, exit codes; settings precedence per key and layer pair, failure order, sinks, rotation, 16 concurrent writers, redaction, time limits and signals; CLI/MCP parity on the built binary; drift tests against the frozen settings-and-logging contract |
| Feature component tests | `features/test/*.test.mjs` | Guards, error lines, download and verification failures, metadata and publish staging, with fakes for `apt-get`, `dpkg`, `curl` and the filesystem root |
| AC-TOOLS acceptance | [`tests/acceptance/v1-05/`](https://github.com/projectious-work/aibox/tree/main/tests/acceptance/v1-05) | Every `AC-TOOLS/*` item on a real engine: publish to a local registry, build disposable workspaces from `docs/specs/tool-catalog/v1/fixtures/v1-05-base`, probe as the remote user and as root, then clean up |
| Phase verifiers | `scripts/verify-v1-03.sh`, `scripts/verify-v1-04.sh`, `scripts/verify-v1-04-host.sh` | Reproducible evidence for a candidate commit, stored under `evidence/v1/` |
| Specification checks | `scripts/spec/validate.mjs`, `scripts/spec/validate-v1-05-catalog.py` | Requirement, roadmap, schema, catalog and link consistency |

The AC-TOOLS runner (`runner.py`, package `actools`) plans tests from the
catalog, runs builds in parallel on Docker or Podman (by default at most
four at once), and writes
`evidence.json` and `summary.txt` per run. Items `trace`, `guards` and
`inspect` run without a container engine.

## Doctor and its registry client

`aibox doctor` and the tools `check_workspace` and `check_environment` are one use case
(`internal/usecase` for the context local, `internal/lifecycle` for the context operator) over the check
model of `internal/doctor`. The core reads through two ports, so it can be tested without a container or a
network: `Project` (the files of the untrusted project, bounded and never followed out of it) and `Facts`
(settings, markers, the cgroup, the engine, the registry). The adapters live in `internal/doctorfacts`.

The **registry client** is the only network code of the executable (`doctor@v3` DR-015, declared in
`docs/architecture/catalog.json` with the requirement that allows it). It runs only with `--online` in the
context operator, makes anonymous HTTPS requests to the host of the reference, sends no credential of the
user and no `Referer`, and after a `401` with a Bearer challenge asks for one token for each reference on
the same host and retries once. It follows at most two redirects and none to another host, to `http` or to a
URL with userinfo. Every request is bounded to 5 seconds, a manifest to 64 KiB and a token answer to 16 KiB.
The token lives in memory for one reference and is never printed or logged.
