# Credential transfer: requirements (version 3)

Normative. Requirements use *EARS* patterns. "aibox" means the v1 Go
executable (CLI and `mcp serve`). "Native tool" means the upstream Dev
Container CLI, Docker/Podman, Compose, BuildKit, SOPS, age, ssh-agent or
OpenBao, which aibox never wraps in V1-07. Names in `code` refer to
`interfaces.json`. IDs are never reused.

## Precedence and reading rules

- `interfaces.json` prevails over this file and over `journeys.md`. A
  difference is a specification defect fixed in `credential-transfer@v3`.
- Chapter 17 of the v1 product description (`docs/product/v1/17-secrets-and-credential-transfer.md`)
  is provenance. Column **Source** names the chapter 17 section that a
  requirement restates or tightens, so that every normative statement of
  chapter 17 can be traced. It does not add to this file.
- Column **Verified by** names a journey of `journeys.md`. **C** means a
  component test only; the reason is given. **Not separately verified**
  marks an obligation that no journey exercises on its own.
- The owner decided the eight draft questions OQ-1 to OQ-8 on 2026-12-04;
  `overview.md`, "Owner decisions", records them. A requirement is
  **applicable** unless marked **Retired** (not applicable; the ID is never
  reused) or **Conditional** (applicable only when the selected BuildKit
  branch of `modes.buildkit.branches` names it; CT-061 and CT-062).
- Qualification covers `linux/amd64` with Docker only (`targets.qualified`).
  Every other target is untested or manual until V1-22.
- "Credential" means a secret value or key material. "Canary" is defined in
  `interfaces.json` `canary`. "Mode" is one of `interfaces.json` `modes`.
- **Version 3 (trust-boundary@v1, TR-022 and TR-023).** This version supersedes
  `credential-transfer@v2`; v2 is frozen and unchanged. It changes the
  classification of `build.options`, `build.cacheFrom` and `runArgs`
  (`CHANGES.md`); CT-106 is reworded and no requirement ID is added or retired.
  This version only classifies. Which operation an entry refuses or sends to
  approval is the contract of `environment-lifecycle`. The result schema of this
  version replaces that of v2 and differs in `$id`, title and the values that the
  `target` of a `privileged` entry may hold. The result schema in force for
  `inspect_workspace`, which also holds `data.harnessState` (HS-091), is the
  `schemaInForce` of `operator-interface@v6`; it takes these entries from this
  version. The two bullets that follow describe the earlier supersessions.
- **Version 2 (decisions D15 to D20).** This version supersedes `credential-transfer@v1`; v1 is frozen and unchanged. Requirement IDs are stable: CT-090 and CT-093 are reworded (D17), CT-070 gains a condition (D18), CT-092 names the wrong-type rules, and CT-105 to CT-107 are new. For `inspect` and `inspect_workspace`, the result schema of this version replaces that of v1; the two differ only in `$id` and title. The paragraph that follows describes v1's replacement of the settings-and-logging schema and still holds.
- **Supersession of settings-and-logging (decision D11, from v1).** For `inspect` and `inspect_workspace`,
  the `schemas/operation-result.schema.json` of this version replaces the one
  of `settings-and-logging@v1`, the mechanism that D3 of that version used. The
  frozen version is not edited and no `settings-and-logging@v2` is created.
  The result differs only by the members `data.credentialDelivery` and
  `data.credentialDeliveryTruncated`, present only with `effectiveConfig`.
  CFG-068 is read as "validates against the result schema in force". The
  acceptance suite `tests/acceptance/v1-06` (its `result_schema` in
  `v106/contract.py`), the contract package `internal/contract`, and
  `scripts/verify-v1-03.sh` validate `inspect` results against this version's
  schema once V1-07 is implemented. Every V1-06 journey keeps its steps and
  expected values: none asserts the exact member set of `data` for an
  `--effective-config` result, and CFG-067 (no `settingsSources` without the
  flag) stays true.
- V1-07 adds no lifecycle command. `build`, `up` and `exec` stay with the
  native tools until V1-08 (see `overview.md`, "What V1-07 makes observable").

## Credential-free default

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-001 | aibox shall ship no starter (Template) and no example other than those in `interfaces.json` `examples.credential` that contains a mount, `containerEnv`, `remoteEnv`, `runArgs`, `secrets`, Compose `env_file`, lifecycle hook or Feature option that names a credential, a credential path or a host path outside the project directory. | 17 Native configuration and authority ("Each starter offers a credential-free path") | J-CT-01 |
| CT-002 | A starter and every example other than those in `examples.credential` shall start, build and run without any credential, host file other than the project, host socket or environment variable being present on the host. | 17 Native configuration and authority | J-CT-01 (static), J-CT-10 (host) |
| CT-003 | aibox shall not mount a host home, `~/.ssh`, `~/.config`, a runtime socket or any broad host directory in any starter or example. | 17 Explicit read-only file bind; 13 Actors | J-CT-01 |
| CT-004 | aibox shall not seed the persistent home volume from a host directory, and shall not read, copy or move any host file into the container as a side effect of `inspect`, `mcp serve`, `version` or `help`. | 17 Persistent container home; Native configuration | J-CT-05 |
| CT-005 | aibox shall implement no cryptography, no secret-provider API, no broker, no Kubernetes/CSI integration and no attestation broker, and shall not decrypt anything. | 17 Delivery boundary | J-CT-01 (no such code or dependency), C: absence of a feature |
| CT-006 | aibox shall not add a key, option or setting to `customizations.aibox`, to the process settings of `settings-and-logging@v1` or to any schema that can hold a secret value, a provider locator, a decryption key or a host source path. | 17 Native configuration and authority | J-CT-04 |

## Recipes and warnings

A recipe is one page of the v1 documentation site, written for one mode of
`interfaces.json` `modes`. `interfaces.json` `recipe.sections` is the closed
list of sections each page has, in order.

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-010 | The documentation site shall contain one recipe for every mode in `modes`, at the path `modes.<mode>.recipePath`, and an index page that lists each mode with its status (`qualified`, `manual` or `conditional`), its supported targets and its risk class. | 17 Supported transfer paths | J-CT-04 |
| CT-011 | Each recipe shall contain every section of `recipe.sections` as the level-2 headings and anchors of `recipe.markup.sections`, and the sections `risk`, `cleanup` and `rotation` shall appear on the same page as the configuration snippet, not on a linked page. | 17 Native configuration and authority ("risk and cleanup shown next to each") | J-CT-04 |
| CT-012 | Each recipe's configuration snippet shall use only the placeholders of `recipe.placeholders` and, where the mode has an example, shall be byte-identical to the lines between the markers `recipe.snippetMarkers` in that example's `.devcontainer/devcontainer.json`, markers excluded. | 17 Native configuration ("placeholders, never test credentials") | J-CT-04 |
| CT-013 | Where a mode has status `manual`, its recipe shall say that the mode is a manual native workflow, shall state that aibox does not automate or advertise it, and shall list what was not tested. | 17 Acceptance ("Unqualified modes are documented as manual/native workflows") | J-CT-04 |
| CT-014 | The documentation shall not claim that the persistent home, a container, an image or a named volume contains no secrets, and shall state that the entire home volume is sensitive data. | 17 Persistent home; Acceptance ("Never claim these stores contain no secrets") | J-CT-04 |
| CT-015 | Each recipe shall state who can see the credential while it is delivered (`recipe.visibility` for the mode), including, for `env-var`, other container processes, runtime inspection and process descendants, and for `agent-socket`, that a process with socket access can act as the user while connected. The `env-var` recipe shall also say that a file or an agent is preferred where available. | 17 Agent/socket forwarding; Native environment variable ("Prefer a file/agent where available") | J-CT-04 |
| CT-016 | The `env-var` recipe shall state that the aibox process `--env-file` and `AIBOX_ENV_FILE` of `settings-and-logging@v1` do not inject values into the container. | 17 Native environment variable | J-CT-04, J-CT-05 |
| CT-017 | The documentation shall give, per mode, a rotation procedure and a revocation procedure that name the owner of the step, and shall state that removing a container retains its named home and does not revoke provider tokens, and that a bind-mounted host file stays owned by the host user and is not removed by aibox cleanup. | 17 Native configuration ("Removal of a container retains...") | J-CT-04, J-CT-20 |
| CT-018 | The documentation shall give one cleanup, archive, retention and secure-delete checklist that covers the delivered file or socket, the host plaintext of a SOPS output, the named home volume, private backups of the home, and `docker inspect` output that was saved. | 17 Native configuration | J-CT-04 |
| CT-019 | Every recipe, example and documentation page of this feature shall contain no credential, no canary and no test credential, and shall use reserved domains and synthetic identities only. | 17 Native configuration; security standard (Secrets) | J-CT-03 |

## Examples

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-020 | aibox shall maintain, under `examples/`, one disposable example for each entry of `examples.credential`, each a native Dev Container project of the shape `native-starters@v1` requires for examples (`NS-040`), with exactly one home mount and `containerUser` equal to `remoteUser`. | 17 Native configuration; roadmap V1-07 demo | J-CT-02 |
| CT-021 | Each credential example shall request exactly one transfer mode, shall declare in `devcontainer.json` the exact source token, target, access and lifetime that its recipe's review card lists, and shall hold no credential value. | 17 Native configuration and authority | J-CT-02 |
| CT-022 | Each credential example shall be inert until the user supplies the credential: with the placeholder input absent, it shall fail or run credential-free as `modes.<mode>.absentBehavior` states, and shall not fall back to another mode. | 17 AC ("no silent downgrade") | J-CT-10 to J-CT-14, J-CT-23 or J-CT-24 |
| CT-023 | Each credential example's `.gitignore` shall ignore the files in `examples.credential.<name>.ignore`, and no tracked file of an example shall match `examples.credential.<name>.neverTracked`. | 17 Delivery boundary ("No plaintext secret in committed configuration") | J-CT-02 |
| CT-024 | Each credential example shall pass `devcontainer read-configuration` of the pinned Dev Container CLI of `native-starters@v1` without the credential being present and without any aibox executable. | 17 Delivery boundary ("Native Dev Container/Compose mounts ... own delivery") | J-CT-02 (static), J-CT-10 (host) |
| CT-025 | The `custom-user` example of `native-starters@v1` shall be usable as the base of the file-bind recipe, and the recipe shall state how target path, owner and mode follow `containerUser` and the home of a custom user. | 17 AC ("custom user/home permissions") | J-CT-17 |

## Authorization and authority

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-030 | Each recipe shall contain a review card with the fields of `recipe.reviewCard`, as the table of `recipe.markup.reviewCard`: the exact source, target, access mode, permissions, lifetime and cleanup of the delivery, the provider-tool command if any, and the Dev Container input that holds each. | 17 R-SECRETS ("reviews the exact native mount/env/hook request") | J-CT-04 |
| CT-031 | Each recipe shall state that approval is a decision of the human operator outside the repository, that a checked-in `devcontainer.json`, a Feature, a lifecycle hook or an in-container request cannot grant it, and that a change of any input of the review card requires a new review. | 17 Native configuration and authority; 13 Actors | J-CT-04 |
| CT-032 | The documentation shall state that, until aibox mediates `build` and `up` (V1-08), a human who runs the native tool directly is the only enforcement point, and shall not claim that aibox policy mediates an independently invoked native tool. | 13 Actors ("aibox never claims its policy mediates...") | J-CT-04 |
| CT-033 | While a credential example runs, the container shall hold no host runtime socket (Docker or Podman), no operator MCP endpoint, no operator credential and no aibox operator policy, apart from the one delivered credential of its mode. | 17 R-SECRETS; 13 Actors | J-CT-18 |
| CT-034 | Where a credential is delivered into the container, aibox shall not provide any path by which the container-local agent can use it to obtain host lifecycle authority; the `agent-socket` mode shall mount only the socket of the credential agent, never a runtime socket. | 17 R-SECRETS; Agent/socket forwarding ("No Docker/Podman socket exception") | J-CT-18 |
| CT-035 | aibox shall not treat the content of a project file as permission to mount a host secret, to run a host hook or to decrypt, and `inspect` shall perform no such action. | 17 R-SECRETS | J-CT-05, J-CT-06 |
| CT-036 | If a project asks for a mount of a broad host directory, a runtime socket, a privileged container or a host-executed hook (`interfaces.json` `sensitiveRequests`), then the recipes and the review card shall classify it as sensitive and the documentation shall say that it must not be approved without review; the fixture `fixtures/malicious-project` is the negative example. | 17 Native configuration ("denies an unapproved change before side effects"); 13 Actors | J-CT-06 |

## Delivery behaviour per mode

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-040 | **No-secret.** Where no credential is delivered, the container shall run its normal workload; the image, the container environment and the home volume shall hold no canary. | 17 Native configuration ("credential-free path") | J-CT-10 |
| CT-041 | **Persistent home.** The recipe for `persistent-home` shall state that a credential established inside the container stays in the named home after removal of the container, that the home is not a host secret transfer, and that moving a host auth directory into it needs an explicit scoped migration; it shall not tell the user to mount the host home. | 17 Persistent container home; Native configuration | J-CT-04, J-CT-19 |
| CT-042 | **Persistent home, observation.** The `persistent-home` recipe shall state the owner and mode of `$HOME` and of a credential file written inside the container by a provider tool, as recorded in J-CT-19, and shall tell the user to restrict provider credential files to the container user. aibox changes no starter and tests no pass or fail mode of the home; the starters stay as `native-starters@v1` freezes them. | 17 AC (custom user/home permissions); decision D10 | J-CT-19 |
| CT-043 | **File bind.** The `file-bind` recipe shall bind exactly one named file or one named directory, with `readonly` (`type=bind,...,readonly` or the mount object form that `modes.file-bind.syntax` lists), at a least-scope target, shall prefer `/run/secrets/<NAME>`, shall say that a target inside the named home volume makes Docker create root-owned stub directories and a stub file that persist in the volume, and shall tell the user to check target user access and the provider's permission rules. | 17 Explicit read-only file bind | J-CT-02, J-CT-11 |
| CT-044 | **File bind, no write.** While the file-bind example runs, the container user shall be able to read the delivered file and shall fail to write, replace or delete it. | 17 Explicit read-only file bind | J-CT-11 |
| CT-045 | **File bind, no broad mount.** The file-bind recipe and example shall name no source that is `$HOME`, `~/.ssh`, `~/.config` or a parent of the delivered file; shall tell the user to give the real path of the file and to check `test ! -L <path>`, because Docker follows a symlink in a bind source; and shall not say that aibox checks it. | 17 Explicit read-only file bind ("Do not symlink-hop") | J-CT-02, J-CT-06 |
| CT-046 | **Agent socket.** The `agent-socket` recipe shall mount exactly one agent socket, set only the agent variable `SSH_AUTH_SOCK` to the in-container socket path, copy no private key into the container, recommend a dedicated work key held with `ssh-add -c` or a destination-constrained key, and state the exact socket mount for `linux/amd64` with Docker, the only qualified target, and mark Docker Desktop on macOS, Podman, `linux/arm64` and a remote daemon as untested. The example shall take the socket from `${localEnv:SSH_AUTH_SOCK}`. | 17 Agent/socket forwarding | J-CT-12 |
| CT-047 | **Agent socket, absent.** If the agent socket is absent or the agent holds no key, the container start or the first use shall fail or report the absence as `modes.agent-socket.absentBehavior` states, and no private key file shall be created or used as a fallback. | 17 Agent/socket forwarding; AC (socket present/absent) | J-CT-12 |
| CT-048 | **Environment.** The `env-var` recipe shall deliver a value only through a variant of `interfaces.json` `envVariants`; shall hold no secret literal in `devcontainer.json`, Compose files, image metadata, the image, CLI arguments or logs; and shall mark each variant `recommended`, `not_recommended` or `unverified` by the result of J-CT-13 on the target. | 17 Native environment variable | J-CT-13 |
| CT-049 | **Environment, scope.** While the env-var example runs, the canary shall be present only in the locations that `modes.env-var.allowedLocations` lists, and the recipe shall list those locations. | 17 Native environment variable ("visible to other container processes, runtime inspection...") | J-CT-13 |
| CT-050 | **SOPS/age, source of truth.** The `sops-age` recipe shall keep only ciphertext in the project, shall keep the age key outside the project, the image and every project configuration, and shall give the decrypt command as a native `sops` invocation with an explicit output path. | 17 SOPS/age encrypted file | J-CT-02, J-CT-14 |
| CT-051 | **SOPS/age, trigger.** Decryption shall happen only as a manual step that the user runs, outside the image build, never inside `devcontainer.json` `initializeCommand`, a Feature or aibox, and never silently on `up`. | 17 SOPS/age encrypted file ("silently decrypt on `up`") | J-CT-14 |
| CT-052 | **SOPS/age, delivery.** The recipe's decrypt step shall be a manual precheck followed by `sops decrypt --output`: `umask 077`; a check that the output directory exists, is owned by the user, has mode 0700 and lies outside the project and outside Git; then the decrypt. The output shall be mode 0600 and shall be delivered as one read-only file bind or as a file the recipe names. The precheck, not `sops`, enforces the directory mode. | 17 SOPS/age encrypted file | J-CT-14 |
| CT-053 | **SOPS/age, failure.** If the age key is missing, the decrypt fails or the output cannot be written with the mode, then no plaintext file shall remain, the failure shall be visible in the native tool's exit status and message without a credential value, and no container shall be started with a stale or empty substitute. | 17 SOPS/age; AC (SOPS key missing, decrypt failure and cleanup) | J-CT-14 |
| CT-054 | **SOPS/age, cleanup.** The recipe shall give an explicit lifecycle plan that removes the host plaintext after the container stops and after any failed start, as a manual command the user runs (aibox ships no wrapper script), and a check that the plaintext is gone. | 17 SOPS/age ("clean up host plaintext on failure/stop according to an explicit lifecycle plan") | J-CT-14 |
| CT-055 | **Retired** (not applicable). Qualified broker delivery was dropped by the owner decision OQ-4: the broker mode is a manual workflow. Replaced by CT-064. | 17 OpenBao or another established broker | none |
| CT-056 | **Retired** (not applicable). Broker outage and expiry tests were dropped with CT-055. Replaced by CT-064. | 17 OpenBao | none |
| CT-057 | **BuildKit.** The `buildkit` recipe shall declare a build secret or SSH forward only with `RUN --mount=type=secret` or `RUN --mount=type=ssh` and the native build invocation of the selected branch of `modes.buildkit.branches`, shall use no `ARG`, `ENV` or `COPY` for the secret, and shall state that a build secret is not a runtime credential. | 17 BuildKit build secret | J-CT-04, J-CT-23 or J-CT-24 |
| CT-058 | **BuildKit, absence.** After the build of `fixtures/buildkit-project` by the selected branch, the canary shall be in no layer, image config, image history, build log, build cache export or container filesystem, and no persistent home shall have received it. | 17 BuildKit; AC (BuildKit layer scan) | J-CT-23 or J-CT-24 |
| CT-061 | **BuildKit branch A (Conditional).** Applicable only if `buildkit-probe.json` records `selectedBranch` A (CT-063). The recipe shall declare the secret as `build.options` `["--secret","id=<SECRET_NAME>,env=<NAME>"]` of `devcontainer.json`, naming a host variable and never a value or a path, and shall use the native `devcontainer build`. | 17 BuildKit ("approved build invocation") | J-CT-23 |
| CT-062 | **BuildKit branch B (Conditional).** Applicable only if `buildkit-probe.json` records `selectedBranch` B (CT-063). The recipe shall build the image with `docker buildx build --secret id=<SECRET_NAME>,env=<NAME>` to a local tag and shall reference that image in `devcontainer.json` `image`, and shall say that this build is outside the Dev Container CLI. | 17 BuildKit | J-CT-24 |
| CT-063 | The first host run shall execute J-CT-16 and write `evidence/v1/V1-07-<commit>/buildkit-probe.json` with the fields of `evidence.buildkitProbe`, among them `selectedBranch` (`A`, `B` or `probe_invalid`). Branch A applies only if the build with the secret supplied succeeds and the build with the variable unset fails and produces no image; otherwise, if `docker buildx version` works, branch B applies; if buildx is missing or fails the probe is `probe_invalid`, selects neither branch and is repeated. CT-061 and J-CT-23, or CT-062 and J-CT-24, then apply, by that file alone, and the other pair is not applicable. No file of this specification is edited, and the recipe page states the selected branch. | 17 BuildKit; decision D6 | J-CT-16 |
| CT-064 | The `broker-openbao` recipe shall be marked `manual` (CT-013); shall describe the pattern with the broker's own CLI, agent or sidecar, a workload identity, lease and file rendering; shall say that no operator root token or operator broker credential is mounted or passed; shall state that outage or expiry must be visible and never replaced by stale plaintext; shall list that aibox ships no Feature or Compose fragment for it and tested none of this; and shall link the broker's documentation. | 17 OpenBao or another established broker | J-CT-04 |
| CT-059 | **Disabled provider.** If the tool or service that a mode needs (`ssh-agent`, `sops`, `age`, the broker, BuildKit) is not available, the recipe's check shall report which prerequisite is missing, and no other mode or a plaintext copy shall be used instead. | 17 AC ("disabled provider"; "no silent downgrade") | J-CT-21 |
| CT-102 | **env-var status.** After J-CT-13, if at least one variant of `envVariants` is marked `recommended`, the `env-var` mode shall be `qualified` and its recipe shall name the recommended variants; if none is, the mode shall be `manual`, and the recipe shall list the exact locations of the canary for each tested variant, say that it is a manual workflow, and point to `file-bind` or `agent-socket` as preferred. The status is recorded in the recipe page and in the evidence, not in this catalog. | 17 Native environment variable; decision D9 (owner, N9) | J-CT-13 |
| CT-103 | Each recipe shall require the delivered credential to be a work-scoped credential that grants no access to the daemon host, its runtime API or the operator's accounts, and its review card shall record `grantsHostAccess` as `no`; the recipe shall refuse to treat a credential that would grant it as approvable. | 17 R-SECRETS ("cannot escalate from a delivered work credential to host lifecycle authority"); 13 Actors | J-CT-04, J-CT-18 |
| CT-104 | The recipe index and the `env-var` recipe shall state that `inspect` does not read Compose files or Feature metadata and reports them as `not_inspected`. | 17 Native configuration | J-CT-04 |
| CT-060 | **Remote daemon.** The recipes shall state that a bind source is resolved on the daemon host, and the file-bind recipe shall say what changes when the daemon is remote, and that a remote daemon is untested until V1-22. | 17 Explicit read-only file bind ("exact daemon-host source"); AC (remote-daemon bind path) | J-CT-04 |

## Containment: where a canary must not be

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-070 | For each mode, the canary shall appear in no location of `interfaces.json` `scanLocations` other than those that `modes.<mode>.allowedLocations` lists, subject to the conditions of `allowedLocationConditions` (for `buildkit`, `host_process_env` only when the secret source is `env=`, and only for the process that runs the build); for the `no-secret` mode the allowed list is empty. | 17 AC ("Assert no canary in Git, image/layers, generated files, CLI/MCP stdout/stderr, logs...") | J-CT-10 to J-CT-14, J-CT-23 or J-CT-24 |
| CT-071 | The scan shall look for the string canary raw, hex-encoded and base64-encoded (all three alignments), and for each form of `canary.keyCanary`; shall decompress gzip and zstd layer streams before scanning; and a scanner self-test (`canary.selfTest`) shall show that it finds each form, plain and compressed, when planted. | 17 AC; security standard (Secrets) | J-CT-03 |
| CT-072 | aibox shall write no canary and no credential to stdout, stderr, a log file, a settings file, an operation record, a diagnostic or a generated file, even when the canary is in aibox's process environment (in a secret-like or a non-secret-like variable), in a file name inside the project that `inspect` does not read, in an env file that is rejected, or in a value of the selected `devcontainer.json`. `target.workspaceRoot` of the JSON and YAML envelope is not redacted (`settings-and-logging@v1` D10), so no journey puts a canary in the project path. | 17 Native configuration ("Secret values never enter operation requests/results..."); settings-and-logging D10 | J-CT-05 |
| CT-073 | aibox shall not read the content of a delivered credential file, socket or environment variable of the container, and shall not report that a credential is valid. | 17 Native configuration (`doctor` "without reading values or asserting that the secret is valid") | J-CT-05 |
| CT-074 | Where the native tools write their own logs, caches or metadata during a run, the qualification shall scan the locations `native_cli_output`, `container_logs`, `devcontainer_cli_cache`, `buildx_history`, `daemon_journal`, `host_process_args`, `runtime_inspect_labels` and every other entry of `interfaces.json` `scanLocations` that applies, and the evidence shall list each location, whether it was scanned and the result. | 17 Native configuration ("the qualification gate inspects those too") | J-CT-10 to J-CT-14, J-CT-23 or J-CT-24 |
| CT-075 | No documentation page, example, fixture, release artifact, generated file, evidence file or harness log or transcript of this feature shall contain the canary of any run; the harness shall record only booleans, hashes and counts for a found or matched value and shall scan the evidence before it is written into the checkout; and the documentation shall not say that redaction makes printing a value acceptable. | 17 Native configuration ("Redaction is defense in depth"); AC; security standard (evidence redaction) | J-CT-03, J-CT-04, J-CT-20 |
| CT-076 | A credential that the user stores intentionally in the private persistent home, and an explicit private backup of that home, shall not count as diagnostic leakage; aibox shall state that this home and its backups are sensitive and shall test only the items of J-CT-19. | 17 AC (provider-native credentials in home) | J-CT-19 |
| CT-100 | Every host journey shall start from `env -i` with the allowlist of `hostIsolation.environment`, shall inherit none of `hostIsolation.neverInherited`, and shall use only per-run files and keys that the harness creates; the host `docker` calls shall pass through the recorder of `hostIsolation.dockerRecorder`. | Security standard (subprocess environment control); 17 AC | J-CT-10 to J-CT-14, J-CT-23 or J-CT-24 |
| CT-101 | In the no-secret journey the harness shall plant the decoys of `hostIsolation.decoys`, each with its own canary, and the scan shall find none of them anywhere in the container, image, environment or output. | 17 AC (no-secret starter) | J-CT-10 |

## Failure handling and cleanup

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-080 | When a delivery fails, the failure shall name the failed step and the mode, shall not include a credential value, and shall not start an alternative delivery. | 17 AC ("A failed mode is reported precisely; no silent downgrade or credential copy") | J-CT-11 to J-CT-14, J-CT-23 or J-CT-24, J-CT-21 |
| CT-081 | After the container of any credential example is stopped and removed, the delivered file, socket mount and environment value shall no longer exist in the container, the host source shall be unchanged in content, owner and mode, and the named home shall still exist and hold no canary the recipe did not deliver into it. | 17 Native configuration; AC (cleanup) | J-CT-20 |
| CT-082 | Each recipe shall state, as a testable list, what exists after a normal stop, after a failed start and after removal, for the host, the container, the image and the home volume, including, for a file-bind target inside the home volume, the root-owned stub directories and file that stay in the volume. | 17 Native configuration | J-CT-04, J-CT-20 |
| CT-083 | Where a mode has a lifetime (SOPS output, agent session), the recipe shall state it, and the example run shall show the state after that lifetime ended. | 17 Native configuration ("lifetime");  | J-CT-14 |

## Observability (what aibox itself reports)

| ID | Requirement | Source | Verified by |
|---|---|---|---|
| CT-090 | When `inspect` or `inspect_workspace` runs on any credential example, the result shall hold no credential value, canary, source path or secret id; shall validate against `schemas/operation-result.schema.json` of this version; and the CLI and MCP results shall be equivalent, that is, `data` is identical after `observedAt` and the `data.configuration` entry with key `output.format` are removed, when both sides are given the same invocation-layer log flags (`--log-level`, `--log-format`, `--log-file`). | 17 Native configuration; roadmap V1-07 demo | J-CT-05 |
| CT-091 | While `inspect` runs, it shall not read a mounted credential source, contact a container engine, run a hook, decrypt, or open a socket. | 17 R-SECRETS; 13 (`doctor` never executes hooks) | J-CT-05 |
| CT-092 | When `inspect` is run with `--effective-config`, or `inspect_workspace` is called with `effectiveConfig` true, aibox shall return `data.credentialDelivery`: one entry for each request in the scope of `inspection.scope`, in the order of `inspection.order`, with exactly the fields of `schemas/credential-delivery.schema.json` and the `kind`, `class`, `sourceForm`, `target`, `access` and `input` that the rules of `inspection.credentialDelivery` (`mountRules`, `envRules`, `runArgs`, `otherMembers`, `pathForm`, `fieldRules`, `wrongTypes`) give, for CLI and MCP alike. | 17 Native configuration ("classifies secret mounts, agent sockets, env injection and host decrypt hooks as sensitive") | J-CT-05, J-CT-06 |
| CT-093 | When `effectiveConfig` is not true, aibox shall return neither `data.credentialDelivery` nor `data.credentialDeliveryTruncated`, and the result shall equal the result of `settings-and-logging@v1` for the same input apart from `observedAt` and `requestId`, compared as CT-090 defines. | 17 Native configuration | J-CT-05 |
| CT-094 | If a request matches a rule of class `sensitive`, then `inspect` shall report it with class `sensitive` and still succeed, with no side effect and with no value, source path or secret id in the entry; and the examples shall yield exactly the goldens `examples.credential.<name>.goldenRequests`. | 13 Hook execution; 17 Native configuration | J-CT-05, J-CT-06 |
| CT-096 | aibox shall classify by `inspection.defaultRule`: an entry is `sensitive` unless a positive rule makes it `ordinary`; a member of the scope that cannot be parsed, a mount that no rule accepts and a `runArgs` element that no rule matches shall be reported as kind `unrecognized`, class `sensitive`; the first matching rule decides; and `fixtures/classification` shall yield exactly `fixtures/classification/expected.json`, which exercises every kind. | 13 Threats; 17 Native configuration (classification) | J-CT-06 |
| CT-097 | For each `dockerComposeFile` and each key of `features`, aibox shall return an entry of kind `not_inspected`, class `sensitive`, so that an empty `credentialDelivery` never stands for a project whose Compose files or Feature metadata were not read. | 17 Native configuration (review of the exact request) | J-CT-06 |
| CT-098 | If more than `inspection.maxEntries` entries result, then aibox shall return the first 256 in order and `data.credentialDeliveryTruncated` true, and the result shall still validate against its schema; otherwise `credentialDeliveryTruncated` shall be absent. | 17 Native configuration | J-CT-06 |
| CT-099 | aibox shall escape every `input` as an RFC 6901 pointer, apply the redaction of `settings-and-logging@v1` to `target` and `input`, and cut them as `inspection.credentialDelivery.fieldRules` states, so that the result never fails its schema. | 17 Native configuration; 13 Threats (control sequences and secrets in names) | J-CT-05, J-CT-06 |
| CT-105 | A mount shall be reported as kind `unrecognized`, class `sensitive`, under rule 1 of `inspection.credentialDelivery.mountRules` when a mount string repeats a key (other than `volume-opt`) or holds two keys of one field (`source`/`src`, `target`/`destination`/`dst`, `readonly`/`ro`, a repeated `type`), when a `${...}` span anywhere in it contains a comma, when its target contains `${`, when a string member of an object-form mount contains a comma, or when an object-form `type`, `source` or `target` is not a string; when a `${` occurs in any mount value other than `source` and `target`, when a `volume` source contains `${` other than the exact span `${devcontainerId}`, or when an object-form mount has both `readOnly` and `readonly`; keys and the `type` value are matched case-sensitively; such a mount shall never be `ordinary`. | 13 Threats; 17 Native configuration (classification); decision D15 | J-CT-06 |
| CT-106 | A scope member that is itself in scope and not a container (`privileged`, `workspaceMount`) and has the wrong type shall yield one `unrecognized`, `sensitive` entry (`null` counts as absent); a container of the wrong type shall yield no entry; and a wrong-typed element shall yield an entry of class `sensitive` (kind `unrecognized`, or kind `privileged` for an element of `build.options` or `build.cacheFrom`) or no entry, as `inspection.credentialDelivery.wrongTypes` says; a classifier shall return a result for every JSON input. `fixtures/classification/wrong-types.json` states each case. | 13 Threats; 17 Native configuration (classification); decision D16 | J-CT-06 |
| CT-107 | The first host run shall run `devcontainer read-configuration --include-merged-configuration` of the pinned CLI on exactly the projects that `evidence.readConfigurationProbe` lists (the four examples, `fixtures/type-probe`, `fixtures/type-probe-mounts`, `fixtures/buildkit-project` and the unsubstituted `fixtures/canary-project` template; never `fixtures/malicious-project` or `fixtures/classification`) and shall record, per `evidence.readConfigurationProbe`, only the exit code and the JSON type and count of the merged `mounts`, `privileged`, `workspaceMount`, `capAdd`, `securityOpt` and `containerEnv`. The probe is record-only: no requirement of this version depends on its outcome. | 17 Native configuration; decision D19 | J-CT-16 |
| CT-095 | The statuses `missing`, `not_authorized` and `unknown` of chapter 17 for a missing or unreadable credential shall not be produced by V1-07: no member of the result other than `credentialDelivery` and `credentialDeliveryTruncated` is named for a credential, and no entry reports whether a source exists or is readable. | 17 Native configuration (`doctor` reports...) | J-CT-05 |

## Security and data

STRIDE is the threat model. The requirements above and `interfaces.json` state
the detail; this section collects it (SDC-015).

- **Surfaces and trust boundaries.** The selected `devcontainer.json` is
  untrusted project input. The classifier reads its bytes and nothing else and
  reports entries through `inspect` and `inspect_workspace` (CT-035, CT-091,
  CT-092). The host operator is the authority; a project file grants nothing
  (CT-031). Credential delivery itself is done by native tools on the host and
  in the container (CT-005, CT-032).
- **Spoofing, elevation of privilege.** A request that could reach the host is
  classified `sensitive` by default (CT-096, CT-105, CT-106). Version 3 covers
  build flags, cache sources, namespaces and mounts shared with another
  container, a variable in place of a `runArgs` flag and restart policies
  (`inspection.credentialDelivery`). The classification is a review aid, not a
  detector (`inspection.limits`).
- **Tampering, repudiation.** aibox writes no project file and no record for
  this feature. Binding an approval to the input digest belongs to
  `environment-lifecycle`.
- **Information disclosure.** An entry never holds a value, a source path, a
  secret id or argument text; `target` and `input` are redacted and cut
  (CT-099). aibox writes no credential to output, logs or records (CT-072).
- **Denial of service.** The result holds at most `inspection.maxEntries`
  entries (CT-098), and a result is returned for every JSON input (CT-106).
- **Data, class and retention.** aibox reads the definition (project data,
  possibly confidential) and stores nothing for this feature, so there is no
  retention period and nothing to delete. The credentials that users deliver are
  secret data held outside aibox; retention, rotation, revocation and deletion
  are CT-017 and CT-018. Test canaries are per run and never committed
  (CT-019, CT-075). Host evidence holds booleans, hashes and counts.
- **Secrets needed.** None. Scope and expiry of a delivered credential are the
  user's (CT-083, CT-103).
- **Authentication and authorization.** `inspect` runs with the rights of its
  caller and adds no authentication; aibox has no tenants. Approval is the
  human's (CT-030, CT-031).
- **Cryptography.** None (CT-005). The secrets standard's rules on
  cryptography and transport do not apply: this feature encrypts, signs and
  connects to nothing.

## Retired and deferred

- Retired: CT-055 and CT-056 (qualified broker delivery, owner decision OQ-4).
  Conditional: CT-061 or CT-062; `buildkit-probe.json` of the first host run decides, and the other stays not applicable.

- Operator authorization bound to the input digest, denial before side
  effects by aibox policy, and expiry belong to V1-08 and V1-09. V1-07
  states them only as documentation (CT-032).
- Verification that an in-container agent cannot escalate to host authority
  by attack (forged mode flags, operator MCP config, policy rewriting) belongs
  to V1-21. V1-07 verifies only the static absence of host authority
  (CT-033, CT-034).
