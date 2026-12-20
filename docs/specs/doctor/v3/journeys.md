# Doctor: acceptance journeys

Normative. `interfaces.json` and the schemas prevail over this file. Journeys come in two kinds:

- **Offline** journeys (J-DR-01 to J-DR-17) run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox` executable, the fake executables of operator-interface@v3 and environment-lifecycle@v2, and copies of `fixtures/projects/`. They need no container engine and no network.
- **Host** journeys (J-DR-30 to J-DR-33) run on a disposable `linux/amd64` Docker host that a human confirms, with the pinned Dev Container CLI of native-starters@v1, native `docker`, and the example projects. They record booleans, counts and digests only (`hostEvidence`).

## Common setup (offline)

- `P` is a copy of a project of `fixtures/projects/` in a new temporary directory. Home, state, cache and environment of every run are temporary; no developer settings, credentials or network are used. The clock and the facts of a case (`fixtures/cases/<case>.json`: container markers, cgroup values, settings failure, operator probes) are injected through the fakes and the test seams of the build.
- Case results are compared as canonical JSON with `fixtures/results/<case>.golden.json`. A canary string `DR-CANARY-<random>` is generated per run and placed in option values, names that do not match `findings.subject`, the environment and a credential source file; it is scanned for in every result, error, log and file.
- The project, home and state trees are hashed before and after each run (`readOnly.proof`).

## Journeys

### J-DR-01: Contract coherence

- **Kind:** offline.
- **Covers:** DR-001, DR-020, DR-092, DR-093.
- **Steps:** Run `scripts/verify-v1-16.sh`, which runs `uv run --script scripts/spec/check-doctor-fixtures.py check` (uv and the pinned package jsonschema 4.23.0 are a prerequisite: `interfaces.json` `verification`), `python3 .standards/standards.py check`, `python3 .standards/standards.py check-specs --base origin/main`, `node scripts/spec/validate.mjs` and `uv run --script scripts/spec/validate-contracts.py`. Search the specification, fixtures and reference model for product-specific names.
- **Expected:** Every schema is a valid Draft 2020-12 schema with `$id` of the form `https://github.com/projectious-work/aibox/blob/main/docs/specs/doctor/v3/schemas/<name>`. Every golden equals the output of `scripts/spec/doctor_reference.py`, the registry of `interfaces.json` equals the reference registry, every code of the registry is produced by a case, and every v0 check has a disposition. No product-specific name appears outside the v0 quotations.

### J-DR-02: Registration and grammar

- **Kind:** offline.
- **Covers:** DR-002, DR-003.
- **Steps:** Run `aibox help`, then `aibox doctor --fix`, `aibox doctor audio`, `aibox doctor --context bogus`, `aibox doctor --check a --check a` and `aibox doctor --context operator` without a policy. Start `aibox mcp serve` once per context and list the tools.
- **Expected:** `doctor` is listed in help. Every forbidden flag and the positional argument give `usage_error` and exit 2 with no read. The context `local` lists `check_workspace` and not `check_environment`, `operator` lists `check_environment` and not `check_workspace`, `knowledge` lists neither; descriptions and annotations equal `mcp.tools`.

### J-DR-03: Finding catalog

- **Kind:** offline.
- **Covers:** DR-006, DR-020, DR-021, DR-022, DR-023, DR-025, DR-030, DR-070, DR-071, DR-072, DR-073, DR-074, DR-075, DR-076, DR-079, DR-093.
- **Steps:** Build the binary with the tag `drtest`, realize the facts of every case `c01` to `c40` of `fixtures/cases` with the artifacts of `testSeams.realize` (a root directory, fake executables and real files), run the CLI with `--format json` and, with a build without the tag, check that every `AIBOX_TEST_` name is refused. Compare `data` with `fixtures/results/<case>.golden.json`; validate `data` against `schemas/check-result.schema.json` and the envelope against operation-core@v1.
- **Expected:** Every finding equals its golden in code, severity, status, message, source, path, observedAt and remediation. Every code of the registry occurs in at least one golden (as failed, or as the status of its only reasons). The remediation of each code equals `fixtures/remediation.golden.json`, ends with the guide URI of its topic, and the topic is a guide of guidance@v2. No finding concerns a third-party product.

### J-DR-04: Healthy projects

- **Kind:** offline.
- **Covers:** DR-022, DR-027.
- **Steps:** Run cases `c01` (host shell) and `c02` (inside the workspace container) and `c20` (operator, healthy).
- **Expected:** `c02` and `c20` return `complete` true, no failed finding and exit 0. `c01` returns exit 0 and `complete` false, with the container checks `unavailable` with reason `not_in_container`; nothing is reported `passed` that needs the container.

### J-DR-05: Read-only proof

- **Kind:** offline.
- **Covers:** DR-010, DR-011, DR-012, DR-013, DR-076.
- **Steps:** Run every case twice with the hashing of the common setup and the fakes with `calls.log` and `unexpected.log`, the binary under `strace -f` (writes, creations, renames, removals, permission changes, opens of a credential source and sockets recorded); run the operator cases with a credential source that holds the canary and with one that is a FIFO without a writer; run one case with `logging.file` set inside the home; run a case with a project that has a `postCreateCommand`, an `initializeCommand` and a script that would write a marker file; run with `offline` true and a registry fake that records contacts.
- **Expected:** The project, home and state hashes (the log file excluded) are equal before and after every run, the record store has no lock file, the FIFO case finishes in under one second. The local runs start no child. The operator runs start only the argument vectors of `readOnly.probes.operator.children`, in order, once each. No hook ran and no marker file exists; the registry fake saw no contact (and, in the online case of J-DR-11, no Authorization header and no other host); the credential source was examined by stat only and its content is in no output. No operation record exists. The strace record of every case shows no open for writing or creation, no rename, unlink or chmod, no open of a credential source (only stat, lstat and access) and no socket except to the registry fake of the online cases; the proof is made by the journey itself and fails where `strace` is absent.

### J-DR-06: Exit codes and outcomes

- **Kind:** offline.
- **Covers:** DR-040, DR-041, DR-042, DR-043.
- **Steps:** Run the cases of `fixtures/exit/cases.json` through the exit derivation and the cases `c03`, `c13`, `c17`, `c18`, `c21`, `c22` and a run that the fake clock times out and one that is cancelled.
- **Expected:** Every exit equals `fixtures/exit/cases.golden.json`: 0 with only failed info; 6 for a failed warning; the class of a failed error; 3 before 2 before 4; 6 for an incomplete explicit selection and 0 for an incomplete default run. `unauthorized_source` gives 3. A run that reached the end has the outcome `succeeded` and no `error`; an unknown check gives `failed` with `invalid_input` and exit 2; timeout gives 124 and cancellation 130 with no finding.

### J-DR-07: Output formats and channels

- **Kind:** offline.
- **Covers:** DR-002, DR-050, DR-051.
- **Steps:** Run case `c06` with `--format json`, `--format yaml` and `--format human`, with a log file that cannot be written, and capture standard output and standard error separately.
- **Expected:** JSON standard output is one envelope and one LF that validates under both schemas; YAML carries the same members only; the human form follows `result.human` and prints the exit class; findings never appear on standard error; the unwritable sink gives the warning `log_sink_degraded` and nothing else changes.

### J-DR-08: MCP twin and parity

- **Kind:** offline.
- **Covers:** DR-003, DR-004, DR-005, DR-006, DR-041, DR-052.
- **Steps:** With a protocol-level SDK client, call `check_workspace` and `check_environment` for the cases of `parity.cases` and run the matching CLI commands with the same fakes, policy and request ID rule; compare `parity.compare`; read the architecture rule with `go list -deps`.
- **Expected:** Every member of `parity.compare` is equal, `data.findings` are equal in order, `inputDigest` equals that of `inspect_workspace` for the same request, the effects logs are equal and `isError` is false for a run with failed findings and true for the refused and failed cases. The adapters import each other nowhere and only the MCP adapter imports the SDK.

### J-DR-09: Effective-configuration provenance

- **Kind:** offline.
- **Covers:** DR-060, DR-061, DR-063.
- **Steps:** Build the real layers of cases `c14` and `c27` (a user settings file, an environment variable, a flag, the project definition) in a temporary home; run `aibox inspect --effective-config` and `aibox doctor` with them; compare the layer and the key of every finding with the inspect entries and with the oracle of the case.
- **Expected:** The `source` of every settings finding is `layer:` followed by the layer of the entry of the same key in the inspect result, the `path` key is that key, `settings.shadowed` gives one passed finding per shadowed key that names the winner and the shadowed layers from highest to lowest and shows no value, the project-layer path is relative to the project root, and a key set only by the built-in default is `layer:built_in`. For case `c06` the thresholds report `layer:project`.

### J-DR-10: Settings failure

- **Kind:** offline.
- **Covers:** DR-025, DR-042, DR-062.
- **Steps:** Run case `c13` (the environment variable `AIBOX_LOGGING__ROTATION_MIB=5`) and a variant for each reason of `rejectionReasons` that real inputs can produce, with the failure order of settings-and-logging@v1; then give a flag that is a usage error.
- **Expected:** `settings.resolve` is failed with the layer, the key and the reason in the order of `failureOrder`; `settings.shadowed` is skipped `prerequisite_failed`; every other check ran with defaults; the exit is 3 for `unauthorized_source` and 2 otherwise; the usage error is not a finding and fails the command with exit 2 before doctor runs.

### J-DR-11: Contexts, completeness and thresholds

- **Kind:** offline.
- **Covers:** DR-012, DR-015, DR-027, DR-028, DR-063, DR-074, DR-077, DR-078.
- **Steps:** Run cases `c15`, `c16`, `c17`, `c19`, `c21` to `c26` and `c28` to `c37`, the online cases against the registry fake over HTTPS with the test certificate authority; run the registry fake with each of the behaviours of `readOnly.probes.online.proof` (redirect to another host, to http, with userinfo, beyond 2 redirects; a slow answer; a large body; the token flow of ghcr.io; a realm on another host; a realm with http; an endless or huge token answer; a second 401; a token that is searched for in every log and output).
- **Expected:** `c15` fails markers, refresh, install and pressure with exit 6 and `complete` true; the thresholds are read from `layer:project`; `c17` returns two findings, one `unavailable`, `complete` false and exit 6; `c19` reports `feature.lock-current` `not_authorized` with reason `network_not_allowed` and a note that `--online` is for the operator context; `c25` reports the changed digest (failed), the unreachable and the authentication-required registries (unavailable) and the unchanged one (no finding: DR-023 gives a finding per failing subject only), and the fake sees no Authorization header, no redirect target and no Docker credential file open; the operator cases skip the dependent checks of a failed engine and report drift, interrupted records and the three credential states; container-only checks are absent from the operator result and operator-only checks from the local result. `c28` skips the comparison of every reference whose lock entry is unusable; `c29` skips the environment checks; `c30` to `c32` report an unreadable record store, an unknown creation record, a crashed launcher, an unreadable endpoint and an unlistable environment as `unavailable` `probe_failed` (never as passed or as a changed fingerprint); `c35` does not judge install markers of a project that is not the workspace of the container; `c36` reports a missing `oom_kill` line as `unavailable`; `c37` follows the token flow exactly once for each reference (two references to two repositories of one registry give two token requests, each with its own scope), sends the token only on the retry, never to another host, never logs it, and ends the other variants as `registry_auth_required` or `registry_unreachable`; no request carries a Referer or an Authorization header except that one.

### J-DR-12: Determinism, limits and cancellation

- **Kind:** offline.
- **Covers:** DR-023, DR-024, DR-044, DR-053.
- **Steps:** Run each case 30 times; run a project with 5000 failing mount sources, with a 2 MiB definition, with a definition of 1 MiB of `[` (nesting) and with 100 Feature references and a definition with 70 credential mounts; run 40 local Features that each depend on every later one; run a project with 257 files that the checks read and an `install.sh` above 1 MiB; cancel a run and measure the CPU time after the answer; time out a run with a stalled fake probe, with a launcher that never ends and one that writes without end, with eight registries that each answer after 4 seconds and with a record store that holds a FIFO.
- **Expected:** All 30 results of a case are byte-equal; `observedAt` is equal in a run; the bounds of `limits` hold: at most 16 failed findings per code and one `truncated` finding, at most 765 findings, a hit file or reference bound is `unavailable` `probe_failed`; 124 and 130 come with no finding and an unchanged tree; a deeper definition than `limits.nestingDepth` is `project.definition` `malformed` with no crash, standard error free of a stack trace, and `inspect_workspace` and `mcp serve` survive it; 40 Features with every dependency take under 1 second; the CPU time after an answer is zero; a hung or endless probe is `unavailable` `probe_failed` after 5 seconds with every other finding returned, and eight slow registries lose no finding; p95 of a local run is judged at 500 ms on the recorded 2-core 4 GiB VM for the healthy project, measured together with the time of a trivial process in the same moment, and the FIFO case is judged at 1 second.

### J-DR-13: Selection and invalid input

- **Kind:** offline.
- **Covers:** DR-026, DR-043.
- **Steps:** Run `--check` with a known code, an unknown code, an operator-only code in the local context, a duplicate, 65 codes, and an MCP request with a relative path and an extra field.
- **Expected:** A valid selection returns exactly the selected findings in registry order; every other call is `invalid_input` with exit 2, no `data`, no finding and no read (the fakes log nothing).

### J-DR-14: Untrusted input and canary

- **Kind:** offline.
- **Covers:** DR-013, DR-014.
- **Steps:** Run projects whose Feature names, keys and paths hold control characters, spaces, 4096-character strings and the canary, whose symbolic links point outside the project (a link to the sibling directory `<root>-x` included), and whose definition holds a secret-shaped value; run a launch key with an escape sequence and a line feed with `--format human`, and a credential mount whose source holds an escape sequence and a line feed.
- **Expected:** No canary and no secret shape appears in any output or log; a subject that does not match `findings.subject` is `<invalid>` and a `path` with a control character is `<invalid>` as a whole (the human form has no raw escape and no forged line); a link that leaves the project is `local_escape` or `unavailable` and is not followed; no file outside the permitted reads was opened (the fakes of the file system record every open).

### J-DR-15: Harness findings mirror

- **Kind:** offline.
- **Covers:** DR-029.
- **Steps:** Run cases `c02` and `c16` and `aibox inspect` on the same facts.
- **Expected:** Each `data.harnessState.findings` code of inspect is a failed finding `harness.<code>` with the severity of harness-state@v2, every other harness code is passed (static) or passed or unavailable (probe), and the two results come from one reading.

### J-DR-16: Demo

- **Kind:** offline.
- **Covers:** DR-031, DR-073, DR-090.
- **Steps:** Copy `examples/doctor-fault`; run the demo command; follow the remediation by reading `aibox://guides/v1/tools`; make the one edit; run the command again; repeat the first run through `check_workspace`.
- **Expected:** The example equals `fixtures/projects/fault`. The first run exits 2 with the single failed finding `feature.options`, reason `value_outside_enum`, `layer:project`. The remediation names the guide `tools`. After the one edit (the option `version` of the catalog Feature set to a listed version) the second run exits 0 with no failed finding. The tool result equals the CLI result. A project with a broken adapted Feature (`c07`, `c08`) gives `feature.adaptation` with the reasons of its goldens.

### J-DR-17: Documentation and reference table

- **Kind:** offline.
- **Covers:** DR-030, DR-031, DR-032, DR-091.
- **Steps:** Build the v1 site with `scripts/build-docs.sh` in the gate image; compare the generated table with `fixtures/reference-table.golden.md`; run every example of `docs.examples`; check the remediation links.
- **Expected:** The build succeeds. The table equals the golden, every code has one row, every remediation guide URI is a guide of the catalog, every required statement of `docs.requiredStatements` is present, the examples give the documented exit codes, and an altered registry fails the build.

### J-DR-30: Operator doctor on a real engine

- **Kind:** host.
- **Covers:** DR-076, DR-078, DR-100.
- **Steps:** On the disposable host, run `aibox doctor --context operator --project examples/minimal --format json` with a policy that lists `check_environment`; then stop the engine and run it again; hash the project, home and state before and after.
- **Expected:** The first run exits 0 with `complete` true; the second exits 4 with `runtime.engine` failed and the dependent checks skipped; the hashes are equal; only the permitted probes ran (a wrapper of the engine executable logs argument vectors); a credential source with the canary was examined by stat only; the lock file layout matches `feature.lock`.

### J-DR-31: Doctor inside a workspace container

- **Kind:** host.
- **Covers:** DR-077, DR-101.
- **Steps:** Start `examples/customized`; inside the container run `aibox doctor --context local --format json`; start a process load that exceeds a configured threshold and run again.
- **Expected:** The first run exits 0 with `complete` true; the second reports `diagnostics.resource-pressure` failed with exit 6 and `layer:project`; markers and install markers are read as they are; nothing in the container changed.

### J-DR-32: Drift and interrupted operation

- **Kind:** host.
- **Covers:** DR-078, DR-102.
- **Steps:** Start `examples/minimal`; change an input of the definition; run the operator doctor; interrupt a build and run it again.
- **Expected:** `environment.drift` is failed with exit 6 and the environment is still running; `operation.records` names the interrupted operation and the remediation names the lifecycle guide; no state changed.

### J-DR-33: Protocol client on the host

- **Kind:** host.
- **Covers:** DR-103.
- **Steps:** With a protocol-level client over standard input and output, call both tools for the healthy and the faulted example and compare with the CLI; write the evidence record.
- **Expected:** The findings equal the CLI findings; `isError` is false for a run with failed findings; the evidence validates under `schemas/host-evidence.schema.json` and holds booleans, counts and digests only.
