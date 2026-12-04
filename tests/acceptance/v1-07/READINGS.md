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
| R-27 | CT-090, J-CT-05 | CLI and MCP results are compared without observedAt and without the `output.format` and `logging.file` configuration entries. The CLI sets the output format only by invocation while MCP fixes it (as V1-06 J-OUT-02), and the two log files have different names. `mcp serve` is started with the CLI's `--log-level`, `--log-format` and a separate `--log-file`, so the other logging entries agree. The comparison with the CLI call without the flag also drops `logging.level` and `logging.format`, since that call has no logging flags. |
| R-28 | CT-014 | Forbidden is a sentence whose subject is a store (persistent home, home volume, named volume, container, image) and that says it contains, holds, has, keeps or stores no secret or credential. Code spans and mode names are ignored. Sentences about the message or the recipe are not claims about a store (CT-048 requires "this recipe holds no secret literal"). |
| R-29 | CT-057, CT-058, J-CT-23, J-CT-24 | For the buildkit mode the environment of the process that invokes the build (`host_process_env`) is an allowed location when the secret source is `env=` (integration-owner reading; credential-transfer@v2 will state it). The canary there is recorded as allowed, not as a leak. |
| R-30 | CT-042, J-CT-19 | The starter image has no `ssh-keygen` and native-starters@v1 does not change. J-CT-19 builds a test-only image from a disposable copy of the starter's Dockerfile with one added layer that installs `openssh-client` at a pinned Debian package version (recorded in the evidence with the installed version and the starter's hash). CT-042 observes a real provider tool's file mode, not the starter's contents. |
| R-31 | CT-059, J-CT-21 | "The recipe's prerequisite check" is the command the recipe's Prerequisites section gives (a fenced shell line or an inline `command -v ...`). It is run with the provider removed from PATH; it must fail and name the tool in its output or its text. "No other mode is used" is checked per mode: the agent case may reach `docker run` but mounts no other credential source and leaves no container; the sops and buildkit cases start no container. |
| R-32 | CT-052, J-CT-14 | The precheck refusal is observed by running the harness's implementation of the checks CT-052 lists (exists, owned, mode 0700, outside project and Git) against a 0755 directory and a directory inside the project. The recipe's own text is not executed, because it holds placeholders. |
| R-33 | CT-063 | The recipe page states the selected branch with a "selected branch A|B" statement outside the review card; the card's "(branch A)" cell is not a selection. |
