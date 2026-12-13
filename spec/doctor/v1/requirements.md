# Doctor: requirements

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go executable. "Operator" means a human acting outside aibox. Names in `code` refer to `interfaces.json` unless a path is given. IDs are never reused; gaps in the numbering (DR-006 to DR-009, DR-015 to DR-019, DR-033 to DR-039 and similar) are unused, not retired.

## Precedence and reading rules

- The schemas under `schemas/` prevail over `interfaces.json`; `interfaces.json` prevails over this file, over `journeys.md` and over the fixtures. A difference is a specification defect fixed in `doctor@v2`. `overview.md` is not normative.
- Column **Source** names what a requirement restates or tightens: a chapter number of `docs/product/v1` (05, 10, 14, 16, 17, 18), a frozen specification and its requirement, or **v0** (the `origin/lts/v0` files of `interfaces.json` `v0Inventory`). It adds nothing.
- Column **Verified by** names journeys of `journeys.md`. Every requirement is verified by at least one journey and every journey verifies at least one requirement. Offline journeys run in the gate image (`localhost/aibox-docs-build:go1.27.0`) with fixture projects and fake executables and need no container engine and no network; host journeys run on a disposable `linux/amd64` Docker host.
- A requirement marked *(Qn)* depends on owner question n of `/home/aibox/worktrees/reviews/v116-owner-questions.md`. The contract is written on the recommended option of each question.
- **Frozen contracts built on, not contradicted:** `operation-core@v1` (the envelope and the closed check payload), `operator-interface@v3` (contexts, parity, exit classes), `environment-lifecycle@v2` (policy, read-only probes), `settings-and-logging@v1` (layers, effective configuration), `workspace-customization@v1` (`diagnostics` section), `harness-state@v2` (findings), `terminal-workspace@v2` (markers), `credential-transfer@v2`, `tool-catalog@v1`, `docs-matrix@v1`, `processkit-integration@v1` (no third-party finding). The registration of the new tools needs a successor of `operator-interface@v3` (`interfaces.json` `baseline.gaps` G1); the requirements of this file state the behaviour that successor shall expose.
- **Untrusted input.** The project, its files and every name in them are untrusted (DR-013, DR-014).
- Out of scope: guides, templates and the Adapt a Feature recipe (`guidance@v1`), migration (V1-20), host-hook and in-container denial proofs (V1-21), qualification beyond linux/amd64 with Docker (V1-22).

## Scope, surfaces and parity

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-001 | aibox shall deliver, for roadmap phase V1-16, exactly the surfaces of `scope.delivered`, shall deliver none of the items of `scope.deferred` and shall change no frozen specification. | roadmap V1-16; 10 | J-DR-01 |
| DR-002 | Where the executable is built, `aibox doctor` shall accept exactly the flags, selectors and common flags of `cli`, shall default `--context` to `local`, shall reject any other flag, any positional argument and every member of `cli.forbidden` with `usage_error` and exit 2 before any read, and shall be listed in `aibox help`. | 10 (public command grammar); operator-interface@v3 OI-004 | J-DR-02, J-DR-07 |
| DR-003 | aibox shall register `check_workspace` in the context `local` only and `check_environment` in the context `operator` only, each with the closed input schema of operation-core@v1, the annotations of `mcp.tools`, a description of at most 300 characters and no registration in the context `knowledge`. | 10 (MCP server and capability isolation); operation-core@v1 OPC-035 | J-DR-02, J-DR-08 |
| DR-004 | The same logical request through `aibox doctor` and through the matching tool shall give equal members for every member of `parity.compare`, equal `data.findings` in equal order, an equal sequence of child argument vectors and an empty `unexpected.log`, for every case of `parity.cases`. | 14 (equivalent CLI and MCP results); operator-interface@v3 OI-011 | J-DR-08 |
| DR-005 | aibox shall implement each of the two operations in exactly one use case (`operations[].useCase`) that both adapters call, and neither adapter shall import the other or the MCP SDK outside the MCP adapter. | operator-interface@v3 architecture A1 to A5; 10 | J-DR-08 |

## Read-only guarantee and safety

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-010 | While a doctor run executes, aibox shall change no file, directory, link, permission, environment, process, container, image, volume, network or registry and shall write no operation record, so that the hashes of `readOnly.proof` are equal before and after every run, including a run that fails. | 10 (checks are pure and read-only; doctor never fixes); AC-DOCTOR (no auto-fix or migration side effects); v0 (generate_migration_artifacts wrote files) | J-DR-05 |
| DR-011 | While a doctor run executes in the context `local`, aibox shall start no child process; in the context `operator` it shall start only the argument vectors of `readOnly.probes.operator.children`, with the child environment of environment-lifecycle@v2, each at most once per run and in the order of that specification. | 10; environment-lifecycle@v2 delegation.runtime.readOnly | J-DR-05 |
| DR-012 | While `offline` is true, aibox shall read no registry and open no socket other than the container engine socket of the operator context; where `offline` is false, it shall read registry manifests only in the operator context, and in the context `local` it shall report `feature.lock-current` as `not_authorized` with reason `network_not_allowed` *(Q6)*. | 16 (offline doctor checks by default); 18 (registry access is unavailable in offline doctor); AC-DOCTOR | J-DR-05, J-DR-11 |
| DR-013 | aibox shall never execute or evaluate a file of the project, shall run no hook, shall echo in a finding only a subject that matches `findings.subject` and never a value, and shall pass every output and log event through the redaction of settings-and-logging@v1, so that a canary value placed in a file, a name, an environment variable or a credential source appears in no result, error, log or file. | 13 (doctor never executes hooks); 17 (without reading values); standard-agent-interfaces (untrusted input) | J-DR-05, J-DR-14 |
| DR-014 | aibox shall read only the files of `readOnly.probes.local.files` and `readOnly.probes.operator.stat`, shall resolve every path with symbolic links followed, and shall report a project-relative Feature path that leaves `.devcontainer` as `local_escape` without reading it. | 13 (path safety); settings-and-logging@v1 path_escape | J-DR-14 |

## Findings

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-020 | aibox shall emit only findings whose `code` is one of the codes of `registry.checks` and whose `severity` is the severity of that code, and every code shall have a golden case that produces it as `failed`, or as the status of its only reasons, in `fixtures/cases`. | 10 (registry with stable codes); AC-DOCTOR (stable code, severity) | J-DR-01, J-DR-03 |
| DR-021 | aibox shall give every finding exactly the members of `schemas/check-result.schema.json`, with `message` built by `findings.messageGrammar`, `source` by `findings.source`, `path` by `findings.path`, `observedAt` by `findings.observedAt` and `remediation` equal to the text of the code in `fixtures/remediation.golden.json`. | 10; operation-core@v1 check payload | J-DR-03 |
| DR-022 | aibox shall give a finding a `status` from `findings.statuses` only for the reasons that `registry.checks[].reasons` and `findings.genericReasons` list for it, shall give `passed` the fixed message, and shall report a fact that it cannot read as `unavailable`, never as `passed`. | AC-DOCTOR (missing data is unknown, not healthy) | J-DR-03, J-DR-04 |
| DR-023 | aibox shall return, for a check with failing subjects, one failed finding per subject, and for a check without a failing subject exactly one finding, in the order of `findings.order`. | 10 (stable code ordering makes output diffable) | J-DR-03, J-DR-12 |
| DR-024 | aibox shall give two runs of one request over unchanged input and equal facts byte-equal `data`, shall give every finding of a run the same `observedAt`, and shall keep the findings in registry order. | 10; 16 | J-DR-12 |
| DR-025 | Where a prerequisite check fails, aibox shall report each dependent check as `skipped` with reason `prerequisite_failed`: all project checks where `project.definition` failed, `settings.shadowed` where `settings.resolve` failed, and the dependent operator checks where `runtime.engine` or `runtime.endpoint` failed or the environment is ambiguous. | AC-DOCTOR (missing data is unknown) | J-DR-03, J-DR-10 |
| DR-026 | Where the request lists `checks`, aibox shall run and return exactly those checks, and shall refuse a code that is unknown, duplicated or not run in the context, or a list of more than 64 codes, with `invalid_input` before any read. | operation-core@v1 OPC-035; 10 | J-DR-13 |
| DR-027 | aibox shall set `complete` to false if and only if a returned finding has the status `unavailable` or `not_authorized`. | 18 (incomplete explicit checks) | J-DR-04, J-DR-11 |
| DR-028 | aibox shall run in the context `local` the checks whose `scopes` contain `local` and in the context `operator` those whose `scopes` contain `operator`, and shall report a check that needs the workspace container as `unavailable` with reason `not_in_container` where it runs outside one, so that the result of a host shell is never healthy for a container fact. | AC-DOCTOR (local host checks are not healthy); 17 (an in-container doctor is local-only) | J-DR-11 |
| DR-029 | aibox shall emit, for the finding codes of `data.harnessState.findings` that inspect gives for the same request (harness-state@v2), one finding `harness.<code>` with status `failed` and severity of that code, and for every other code of the group `passed`, from the same use case as inspect and never from a second reading; the codes of the probe findings shall be `unavailable` outside a container. | harness-state@v2 findings; 10 (local harness health); 05 F22 | J-DR-15 |

## Remediation

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-030 | aibox shall give every finding the remediation of its code unchanged, a text of one action followed by `Read the guide aibox://guides/v1/<topic> for the steps.`, with the topic one of the guides of guidance@v1, no shell metacharacter, no secret shape and no `aibox` command other than a registered one. | 10 (remediation guide); 05 AC-DOCTOR (remediation link); operation-core@v1 OPC-011 (never executable recovery text) | J-DR-03, J-DR-17 |
| DR-031 | aibox shall name in each remediation exactly one bounded action that the user or project agent performs, and shall name no action that deletes data, grants authority or changes the host. | 18; standard-agent-interfaces (safe next actions) | J-DR-16, J-DR-17 |
| DR-032 | The generated table `findings.md#registry-table` shall equal `fixtures/reference-table.golden.md`, shall hold one row per code of `registry.checks`, and the documentation build shall fail where they differ. | roadmap V1-16 docs; 15 | J-DR-17 |

## Exit codes and outcomes

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-040 | aibox shall derive the exit code of `aibox doctor` from the findings by `exit`: 0 where no finding of severity error or warning failed, otherwise the failed error class by the precedence 3, 2, 4, 5, then 6 for a failed warning or for an incomplete explicit selection, equal to `fixtures/exit/cases.golden.json`. | 18 (doctor exit rule); operator-interface@v3 exit classes | J-DR-06 |
| DR-041 | Where a run reached the end, aibox shall return the outcome `succeeded` with `data`, `target` and `inputDigest` and no `error`, whatever the findings, and the MCP adapter shall mark the call `isError` false *(Q1)*; for any other outcome it shall follow operation-core@v1 OPC-009 to OPC-012. | 18 (MCP domain failures); OPC-123 | J-DR-06, J-DR-08 |
| DR-042 | aibox shall give a failed `settings.resolve` finding of reason `unauthorized_source` the class 3 and every other reason the class 2. | 18 (precedence 3 over 2); settings-and-logging@v1 rejectionReasons | J-DR-06, J-DR-10 |
| DR-043 | Where the request is invalid (DR-002, DR-026, a relative path in MCP, an unknown field, a secret-shaped request ID), aibox shall return the closed error `invalid_input` with exit 2, no `data` and no finding, and shall read nothing. | operation-core@v1 OPC-014, OPC-124; 18 | J-DR-06, J-DR-13 |
| DR-044 | aibox shall apply the timeout of `limits.timeoutSeconds` (changed only by the setting `execution.timeoutSeconds` or `--timeout`), shall answer an exceeded timeout with `operation_timeout` and exit 124, and a cancellation with `operation_cancelled` and exit 130, and in both cases shall return no finding and leave the input unchanged. | 18 (limits); operation-core@v1 | J-DR-12 |

## Output

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-050 | aibox shall write, with `--format json`, exactly one envelope and one LF to standard output, valid against operation-core@v1 `operation-result.schema.json` with `data` valid against `schemas/check-result.schema.json`, shall write `--format yaml` with the same members and nothing else, and shall write the human form as the projection of `result.human`. | 10 (exit classes, one envelope); application-engineering (machine envelope is the contract) | J-DR-07 |
| DR-051 | aibox shall write progress, diagnostics and log events to standard error or the configured sink only, never a finding, and shall report a degraded log sink as the warning `log_sink_degraded` of the envelope. | 16; application-engineering (output, logging and evidence channels) | J-DR-07 |
| DR-052 | aibox shall give `inputDigest` the value that inspect gives for the same root and configuration path, `changedResources`, `warnings` (except `log_sink_degraded`) and `evidence` as empty arrays, and shall write no operation record. | 18 (reads return the digest for a later mutation); operation-core@v1 | J-DR-08 |
| DR-053 | aibox shall return at most 4096 findings and at most 1 MiB, shall examine at most 256 project files of at most 1 MiB each and at most 64 Feature references, and shall report a check that hit a bound as `unavailable` with reason `probe_failed`. | 18 (limits) | J-DR-12 |

## Effective-configuration provenance

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-060 | aibox shall give a finding about a configuration key the `source` `layer:<layer>` where `<layer>` is the layer of the entry of that key in `data.configuration` of `inspect_workspace` with `effectiveConfig` for the same request, and a `path` of the form `<source of that entry>#<key>`. | 02; settings-and-logging@v1 effectiveConfig; AC-DOCTOR (provenance) | J-DR-09 |
| DR-061 | aibox shall report, in `settings.shadowed`, one finding per key whose entry has a non-empty `overridden`, naming the winning layer and the shadowed layers from highest to lowest precedence and no value. | settings-and-logging@v1 effectiveConfig.entry.overridden; 02 | J-DR-09 |
| DR-062 | Where the layered settings cannot be resolved, aibox shall report one failed `settings.resolve` finding that names the layer that rejected, the key and a reason of settings-and-logging@v1 `rejectionReasons` in the order of its `failureOrder`, and shall still run every check that does not need the failed value. | settings-and-logging@v1 failureOrder; AC-DOCTOR | J-DR-10 |
| DR-063 | aibox shall read the thresholds `memory_mib_warn`, `oom_kill_warn` and `process_count_warn` of `customizations.aibox.diagnostics` from the project layer only, shall report `diagnostics.resource-pressure` as skipped with reason `not_configured` where none is above 0, shall fail it for every metric at or above its threshold with the source `layer:project` and the key in `path`, and shall not interpret `processkit_mcp_python_warn`. | workspace-customization@v1 diagnostics; processkit-integration@v1 | J-DR-09, J-DR-11 |

## Checks

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-070 | aibox shall realize `project.definition`, `project.build-inputs` and `project.legacy-v0` with the reasons, templates and paths of `registry.checks`, so that every case `c03`, `c04` and `c12` equals its golden. | 10 (schema and cross-field validity); v0 (config valid, .devcontainer files present) | J-DR-03 |
| DR-071 | aibox shall realize `customization.schema` by validating `customizations.aibox` against the schema of workspace-customization@v1 and reporting the member path of the first error in the byte order of the pointers. | 10; workspace-customization@v1 WC-010 | J-DR-03 |
| DR-072 | aibox shall realize `feature.reference`, `feature.manifest`, `feature.options` and `feature.dependencies` for registry references, project-local `./` Features and the options of the Features of tool-catalog@v1, with the reasons of `registry.checks`, and shall report a registry Feature whose manifest it cannot read offline as not examined, never as failed. | 10 (Feature reference); tool-catalog@v1 options | J-DR-03 |
| DR-073 | aibox shall realize `feature.adaptation` for a project-local Feature that holds `lib/catalog.sh`: the versions of `AIBOX_FEATURE_VERSIONS`, the `enum` of the option `version`, the default and one pinned digest of 64 hexadecimal digits that is not all zeros per version and architecture of `AIBOX_FEATURE_TARGETS` in `install.sh` shall agree, and shall report a copy that still has the generated-file header as `feature.ownership` information. | 10 (Features guide: a copy is owned by the user); tool-catalog@v1 Tool Feature interface | J-DR-03, J-DR-16 |
| DR-074 | aibox shall realize `feature.lock` over `.devcontainer/devcontainer-lock.json` (missing, malformed, missing entry, stale entry, digest mismatch for a digest-pinned reference) and, only with `offline` false in the operator context, `feature.lock-current` as the comparison of the registry digest with the lock entry. | 10 (Feature reference and lock consistency); 18 | J-DR-03, J-DR-11 |
| DR-075 | aibox shall realize `assets.mount-sources` for every mount whose source starts with `${localWorkspaceFolder}/` and name the missing source relative to the project. | 10 (missing managed assets); v0 (mount source paths) | J-DR-03 |
| DR-076 | aibox shall realize `credential.source` in the context `operator` by stat and access only, shall report a missing source as failed with reason `missing`, a source that the user cannot read as `not_authorized` with reason `unreadable` and a source that cannot be seen from the context as `unavailable` with reason `unknown`, and shall never open, read or validate its content *(Q7)*. | 17 (doctor reports missing or unreadable credentials without reading values); credential-transfer@v2 CT-073, CT-095 | J-DR-03, J-DR-05, J-DR-30 |
| DR-077 | aibox shall realize in the context `local` the checks `workspace.markers`, `workspace.refresh-pending`, `feature.installed` and `diagnostics.resource-pressure` from the markers, install markers and cgroup files of `readOnly.probes.local.files`, and shall report the marker of a selected `workspace/terminal`, `workspace/theme` or `workspace/preview` Feature as missing or incompatible by the rule of terminal-workspace@v2 TW-194. | 10 (local harness health, missing managed assets); terminal-workspace@v2 TW-194, TW-281 | J-DR-11, J-DR-31 |
| DR-078 | aibox shall realize in the context `operator` the checks `runtime.devcontainer-cli`, `runtime.engine`, `runtime.endpoint`, `environment.state`, `environment.drift` and `operation.records` from the probes of `readOnly.probes.operator`, with the classes 4, 4, 3, 2, 6 and 6, and shall never start, stop, build or remove anything. | 10 (runtime and CLI readiness, operator only); environment-lifecycle@v2 | J-DR-11, J-DR-30, J-DR-32 |
| DR-079 | aibox shall report `audio.delegated` as skipped with reason `delegated` for each selected audio Feature, shall probe no audio device, and shall name the audio helper of audio-bridge@v1 in the guide `audio`. | 10 (audio bridge readiness); audio-bridge@v1 AU-052, AU-084 | J-DR-03 |

## Demo, documentation and v0

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-090 | The example `examples/doctor-fault` shall equal `fixtures/projects/fault`, and the steps of `demo.steps` shall hold on the built binary through the CLI and through `check_workspace`: exit 2 with the finding `feature.options`, then exit 0 after the one edit of the remediation *(Q2)*. | roadmap V1-16 demo; 14 (runnable increments) | J-DR-16 |
| DR-091 | The documentation site shall publish the pages of `docs.pages` with their sections and the `requiredStatements`, with the examples of `docs.examples` run against the binary, and the v1 site shall build from the candidate commit. | roadmap V1-16 docs; AC-DOCS | J-DR-17 |
| DR-092 | `interfaces.json` `v0Disposition` shall give a disposition (`preserved`, `changed`, `dropped` or `added`) and a reason for every check of the v0 inventory, and every requirement it cites shall exist. | feature-trace F43; ledger/v0-parity | J-DR-01 |
| DR-093 | aibox shall contain no finding, code, path, message or remediation about a third-party content product or a vendor harness shim, and the specification, the reference model and the checker shall contain no product-specific name except in `v0Inventory` quotations of v0 messages. | processkit-integration@v1 PK-150; owner preference (standalone) | J-DR-01, J-DR-03 |

## Host verification

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| DR-100 | On a disposable linux/amd64 Docker host, `aibox doctor --context operator` on `examples/minimal` with a real engine and the pinned Dev Container CLI shall exit 0 with `complete` true, shall change nothing (DR-010) and shall start only the probes of DR-011; with a stopped engine it shall exit 4 with `runtime.engine` failed. | 14 (host journeys) | J-DR-30 |
| DR-101 | Inside a started workspace container, `aibox doctor --context local` shall exit 0 with `complete` true on the healthy project and shall report a real cgroup threshold breach as `diagnostics.resource-pressure` failed with exit 6. | 14; 10 | J-DR-31 |
| DR-102 | After the definition of a started environment changed, `aibox doctor --context operator` shall report `environment.drift` failed with exit 6 and shall leave the environment running. | 10; 09 | J-DR-32 |
| DR-103 | A protocol-level MCP client against `aibox mcp serve` on the host shall obtain from `check_workspace` and `check_environment` the same findings as the CLI, with `isError` false for a run with failed findings, and shall record booleans, counts and digests only in the evidence of `hostEvidence`. | 14; OPC-123 | J-DR-33 |
