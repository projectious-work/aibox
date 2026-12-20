---
title: "Doctor"
description: "Run the read-only checks of a project and its environment, read a finding, understand the exit code and the two contexts, and know what an offline run does not read."
weight: 28
---

# Doctor

Doctor checks one project, and in the operator context its environment, and reports findings with a remediation. In short: doctor is read-only and never repairs; findings are data, not instructions; the exit code is derived from the findings. The task guide is [Diagnose a workspace with doctor](../guides/doctor.md); this section is the reference.

The pages of this section:

- [Findings and remediation reference](findings.md): the registry of the 45 finding codes, their reasons and exit classes.
- [Effective configuration provenance](provenance.md): which layer set a value and how a settings defect is reported.

## Run doctor {#run-doctor}

```sh
aibox doctor --context local --project examples/minimal --format json
```

The command takes `--context local|operator` (default `local`), the selectors `--project`, `--config`, `--request-id`, `--runtime-context` and `--policy` (the last two only with `--context operator`), `--check CODE` (repeatable, at most 64), `--online` and `--expected-input-digest DIGEST`, and the common flags. It takes no positional argument and no option that repairs, applies or writes: `--fix`, `--repair`, `--apply`, `--yes` and `--integrity` are usage errors with exit code 2. The example project `examples/doctor-fault` has faults that doctor reports:

```sh
aibox doctor --context local --project examples/doctor-fault --format json
```

## Read a finding {#read-a-finding}

Read `data.findings` in the order of the registry, as the code stands in the table of the reference, then by path: the JSON and the MCP result are not sorted by severity, so look for `status` `failed` and read the severity of each finding. Only the human format sorts: the failed errors first, then the failed warnings and the failed information. The message starts with its reason in brackets, `source` names the layer (`layer:project`, `layer:user`, `layer:environment`) or the probe (`probe:fs`, `probe:lock`, `probe:registry`, `probe:marker`, `probe:engine`, `probe:records`), and `remediation` names the one edit and the guide with its steps. `data.complete` is false where a check could not run to the end; an incomplete run is not a clean run. The human format prints the same findings in the order named above: the unavailable, the not authorized and the skipped follow, then the count of the passed ones and the exit class.

## Exit codes {#exit-codes}

The exit code is derived from the findings, never from the outcome: 0 when no finding of severity `error` or `warning` failed, otherwise the first class that applies in the order 3, 2, 4, 5, 6. The table of [Findings and remediation reference](findings.md) gives the class of each code. `--check` selects checks; an explicit selection whose result is incomplete gives 6.

## Contexts {#contexts}

The context `local` runs the checks of the project and, inside the workspace container, of the container: the definition, the Features, the lock file, the mounts, the harness state, the markers of the managed Features and the resource pressure. It needs no policy and no engine, and the context local is not a security boundary (operator-interface@v4): it reads what the user that started it can read. The context `operator` adds the checks of the environment: the Dev Container CLI, the engine and its endpoint, the environment state and drift, the interrupted operations and the credential sources. It needs an operator policy that lists the operation `check_environment`; a policy that does not list it gives `not_authorized` and no finding. Doctor probes no audio device and no third-party content product; audio devices and third-party content products are not probed, and their finding points to the helper of the guide.

## Offline and online {#offline-and-online}

That is the default, because the setting `diagnostics.offline` is true: an offline run reads no registry and opens no network connection. The option `--online` asks for the registry read of `feature.lock-current`, which compares the digest in the lock file with the digest that the registry serves for the same reference: one anonymous HTTPS request per reference to the host of the reference, at most 5 seconds and 64 KiB each, no credential of yours (no credential store, no `~/.docker/config.json`) and no redirect to another host, to `http`, to an address with a user name or more than twice. A registry such as `ghcr.io` answers `401` with a Bearer challenge even for a public Feature; then doctor asks the realm of the challenge, which must be on the same host, for one anonymous token for this reference with the scope `pull` and repeats the request once with it. The token lives in memory for that one reference and is never printed or logged. A realm on another host, over `http`, or a second `401` is `registry_auth_required`; a slow, huge or malformed answer is `registry_unreachable`. It is meant for the context operator. In the context local `--online` makes the run incomplete: `feature.lock-current` is `not_authorized` and the human format prints a note.

## Read-only guarantee {#read-only-guarantee}

A run changes no file, directory, link, permission, process, container, image, volume, network or registry. It runs no hook, no lifecycle command and no installer, and it writes no operation record. It opens project files without following a link out of the project, reads at most 256 files of at most 1 MiB each, and runs no git. The only writes are a log event and the result. In the operator context the only child processes are the version of the Dev Container CLI and the read-only `info`, `context inspect`, `ps`, `inspect` and `image inspect` calls of the container runtime. A credential source is examined with `stat` and `access` and its content is never opened.

## MCP tools {#mcp-tools}

The tool `check_workspace` is in the context `local` and `check_environment` is in the context `operator`; neither is in the context `knowledge`. Both are read-only and idempotent, the input is closed (`requestId`, `projectRoot`, optional `checks`, `configPath`, `expectedInputDigest` and `offline`; `check_environment` also takes `runtimeContext`), and the result is the same envelope as the command. A finished run has the outcome `succeeded` and `isError` false whatever the findings; the other outcomes are `failed` (an invalid input), `refused` (`input_changed`, or `not_authorized`), `timed_out` and `cancelled`.
