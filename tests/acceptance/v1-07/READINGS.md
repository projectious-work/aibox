# Contract readings (V1-07 acceptance tests)

Each entry is a place where the frozen contract leaves room. The reading is what the tests
enforce. Nothing under `spec/` was changed. If a reading is wrong, the test is wrong, not the spec.

| ID | Requirement | Reading |
|---|---|---|
| R-01 | CT-001, J-CT-01 | A "host path or credential" member of a template or example is a mount whose source is a host home, `~/.ssh`, `~/.config`, a parent, or a credential-shaped literal; any `${localEnv:...}` source outside the credential examples. Credential examples are checked by J-CT-02 instead. |
| R-02 | run.sh summary | The offline counts cover the six offline journeys only. Host and retired journeys are listed under `outOfScope`, not counted as `not_run`. |
| R-03 | J-CT-05, J-CT-06 | The canary-project uses the eight deterministic canaries `AIBOX-CANARY-` plus 32 times digit n, because `expected.json` is derived from them. All other canaries are random. |
| R-04 | J-CT-05 | A file "named by a canary" is a file whose name is the canary; a `notes.txt` with a canary is also created. |
| R-05 | CT-005 | "Cryptography" means ciphers, signatures, key types and TLS. Hashes and random numbers are allowed. |
| R-06 | CT-046 | `.gitignore` is the union of `<root>/.gitignore` and `<root>/.devcontainer/.gitignore`. |
| R-07 | CT-011 | Heading anchors follow Hugo auto-ids (lowercase, hyphens). |
| R-08 | CT-012 to CT-064 | Phrase checks on recipes are liberal regular expressions. They find missing statements, not wrong prose. |
| R-09 | CT-064, J-CT-03 | Real domains are allowed as documentation links only, not inside code blocks; code uses reserved domains. |
| R-10 | review card | Card agreement is derived from the goldens (source, target, access of the reference request set). |
| R-11 | J-CT-06 | A non-array `mounts` produces no entry: the golden without its `/mounts` entries. |
| R-12 | J-CT-03 | The synthetic `ghp_` string in the classification fixture is exempt from the shape scan; the fixtures are inputs, not documentation. |
| R-13 | review card | `grantsHostAccess` is `no`, optionally in backticks. |
| R-14 | J-CT-05 (b) | "Source absent" means the source variables and files are removed. |
| R-15 | J-CT-05 (c) | `--env-file` is given an absolute path; a relative one yields `relative_env_file`, not `unknown_key`. |
| R-16 | CT-091 | "Does not read a credential source" is checked by atime, best effort; `noatime` defeats it. |
| R-17 | J-CT-14 | The deliberate credential read through `exec` is excluded from `native_cli_output`; other exec output is captured. |
| R-18 | J-CT-16 | J-CT-16 runs first so the J-CT-23/24 branch is known. |
| R-19 | J-CT-23, J-CT-24 | "Not applicable" by the probe is its own outcome and is counted, not skipped. |
| R-20 | J-CT-14 | The approver is interactive only. No terminal means no approval and a failure. The reviewer is recorded as a hash. |
| R-21 | J-CT-10, J-CT-11 | The work key is checked against the operator's `authorized_keys` read-only; only a boolean is recorded. |
| R-22 | J-CT-17 | Target `/home/dev/example-credential`. |
| R-23 | J-CT-13 | "Unset" for the env-file variant means an empty env file. |
| R-24 | CT-102 | env-var status is `qualified` if any variant is recommended, otherwise `manual`. |
| R-25 | J-CT-03 (a) | zstd decompression needs Python 3.14 (`compression.zstd`), the `zstandard` package, or the `zstd` binary. With none, the self-test fails the run. No dependency is added; the choice is isolated in `v107/zstdio.py`. |
| R-26 | CT-071 | `ssh-keygen -m PKCS8` of OpenSSH 10 writes an OpenSSH container for Ed25519. Both containers are read; the canary is the 32-byte seed. |
| R-27 | CT-090, J-CT-05 | **Settled by credential-transfer@v2** (CT-090, CT-093, `inspection.equivalence`): `data` is compared after removing `observedAt` and the `output.format` configuration entry, with the same `--log-level`, `--log-format` and `--log-file` on both sides. The tests now follow that wording: `mcp serve` and the CLI call without `--effective-config` get the same log flags, and only `output.format` is excluded. The earlier exclusion of `logging.file` and the logging entries is gone. |
| R-28 | CT-014 | Forbidden is a sentence whose subject is a store (persistent home, home volume, named volume, container, image) and that says it contains, holds, has, keeps or stores no secret or credential. Code spans and mode names are ignored. Sentences about the message or the recipe are not claims about a store (CT-048 requires "this recipe holds no secret literal"). |
| R-29 | CT-070, J-CT-23, J-CT-24 | **Tightened to v2** (`modes.buildkit.allowedLocationConditions`): `host_process_env` is allowed only when the secret source is `env=`, and only for the environment of the process that runs the build (`devcontainer build` in branch A, `docker buildx build` in branch B), never of `up` or `exec`. The harness collects the build environment as `host_process_env`, runs `up` and `exec` without the secret variable, and fails if their environment holds the canary. |
| R-30 | CT-042, J-CT-19 | The starter image has no `ssh-keygen` and native-starters@v1 does not change. J-CT-19 builds a test-only image from a disposable copy of the starter's Dockerfile with one added layer that installs `openssh-client` at a pinned Debian package version (recorded in the evidence with the installed version and the starter's hash). CT-042 observes a real provider tool's file mode, not the starter's contents. |
| R-31 | CT-059, J-CT-21 | "The recipe's prerequisite check" is the command the recipe's Prerequisites section gives (a fenced shell line or an inline `command -v ...`). It is run with the provider removed from PATH; it must fail and name the tool in its output or its text. "No other mode is used" is checked per mode: the agent case may reach `docker run` but mounts no other credential source and leaves no container; the sops and buildkit cases start no container. |
| R-32 | CT-052, J-CT-14 | The precheck refusal is observed by running the harness's implementation of the checks CT-052 lists (exists, owned, mode 0700, outside project and Git) against a 0755 directory and a directory inside the project. The recipe's own text is not executed, because it holds placeholders. |
| R-33 | CT-063 | The recipe page states the selected branch with a "selected branch A|B" statement outside the review card; the card's "(branch A)" cell is not a selection. |
| R-34 | CT-105, CT-106, J-CT-06 (d) | Each of the 54 cases of `wrong-types.json` runs through `inspect --effective-config --format json` in its own project directory (its own workspace folder); `credentialDelivery` must equal the case's `expected`, compared with JSON types (1 is not true). |
| R-35 | CT-107, J-CT-16 | The probe runs `read-configuration --include-merged-configuration` on a disposable copy of each listed project, before any build and before `EXAMPLE_FIXTURE_TOKEN` exists. Stdout is parsed in memory and not captured. The record holds, per project, the exit code, JSON type and count of each present member, the type of each `mounts` element with member names and types for objects, and booleans for `${containerWorkspaceFolder}`. A member that is absent is omitted, since it has no JSON type. The probe has no pass or fail criterion. |
| R-36 | CT-092, J-CT-06 | The v1 reference classifier in `scripts/spec/` is not updated for v2, so the unit tests use it only for goldens v2 did not change; the v2 goldens are checked for shape, schema validity and construction. |
| R-37 | CT-063, CT-102, J-CT-04 | The offline check of the branch and of the env-var status depends on the candidate's host evidence (`evidence/v1/V1-07-<commit>/buildkit-probe.json`, `summary.json`; the commit is the repository HEAD). Before the first host run the page must say the branch is not yet recorded and that the host run decides it, and must claim neither branch outside the review card; the env-var status may be stated as pending. After it, the page must state the recorded `selectedBranch` (for `probe_invalid`: neither, and that the probe is repeated) and the recorded `envVarStatus`. The review card's "(branch A)" cell never counts. |
| R-38 | CT-105, J-CT-06 (d) | In addition to the 54 cases of `wrong-types.json`, `derived_cases()` runs cases derived from the v2 text: a repeated `consistency`, `bind-propagation`, `volume-subpath` or `volume-driver` key (not `volume-opt`) in `mounts`, `workspaceMount` and `runArgs` (`--mount X` and `--mount=X`), and an object-form `readOnly`/`readonly`/`consistency` member with `${` or a comma. Each must be `unrecognized`, `sensitive`; the target is `mounts` for `mounts` and `workspaceMount`, `runArgs` for `runArgs`. |
| R-39 | CT-063, CT-102, J-CT-04 | Host evidence is committed after the host run, so the candidate's evidence is the newest `evidence/v1/V1-07-<sha>/` holding `buildkit-probe.json` (or an `envVarStatus` in `summary.json`) whose commit is HEAD or an ancestor of HEAD. Directories of other commits are ignored. |
