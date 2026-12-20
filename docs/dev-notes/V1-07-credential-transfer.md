# V1-07 native credential-transfer paths

V1-07 implements the frozen specification `credential-transfer@v1`
([`spec/credential-transfer/v1/`](../specs/credential-transfer/v1/), tag
`spec/credential-transfer/v1`, contract commit
`1217799aaa7a6a9a560e4ece486b850cc4ac12c3`). Implementation pull requests carry
`Spec: credential-transfer@v1` and never change `spec/`.

Status: switched to `credential-transfer@v2` (tag `spec/credential-transfer/v2`, `main` `5c9adf38`); implementation track delivered on `feat/v1-07-impl`; the acceptance
tests, the host run and verification are separate tracks. The cycle is the one in
chapter 21 of the v1 product description (development cycle steps 3 to 10). The
roadmap status of V1-07 is not changed by this note.

## 2026-12-09 What the phase delivers

`build`, `up` and `exec` stay with the native tools until V1-08, and chapter 17
forbids aibox to implement cryptography, a provider API or a broker. So V1-07
delivers what can be observed:

1. The read-only `data.credentialDelivery` classification of `inspect
   --effective-config` and MCP `inspect_workspace` with `effectiveConfig` (D1,
   CT-090 to CT-099), and the result schema of this version for `inspect` (D11).
2. Four disposable examples, `examples/credential-{file-bind,agent,env,sops}`.
3. Eight recipe pages and an index on the v1 documentation site.
4. The offline gate `scripts/verify-v1-07.sh` and its checks.
5. The roadmap demo, `aibox inspect --context local --project
   examples/credential-file-bind --effective-config --format json`.

The host journeys J-CT-10 to J-CT-24 need a `linux/amd64` Docker host and are
driven by `scripts/verify-v1-07-host.py`, which is not part of this track. D6/D12
(the BuildKit branch) and D9 (the `env-var` status) are decided by that run, so
the recipe pages state both outcomes.

## 2026-12-09 Roles

| Role | Actor |
|---|---|
| Owner | Repository owner |
| Integration owner | `claude-opus-5-5` (Anthropic), the primary session |
| Implementation track | A separate agent session on `feat/v1-07-impl` (this note's author), `claude-sonnet-5-5` (Anthropic) |
| Acceptance-test track | A fresh agent session with no conversation history, on `test/v1-07-credential-transfer`; the implementation track does not read it |
| Designated reviewer | `sage`, a separate agent session that gets only the contract, this note and the repository |

## 2026-12-09 Plan and waves

The implementation track works test-first (R-TESTSTYLE) and follows the contract,
not the acceptance tests.

1. **W1 classifier** (`internal/credentialdelivery`): a pure function of the
   declaration bytes. Component tests reproduce every golden of
   `spec/credential-transfer/v1/fixtures` byte for byte (the classification
   cases, the four examples, the negative fixture, the canary fixture with its
   eight tokens), the invalid entries against the schema, the 256 overflow, the
   escaping, redaction and cut rules, and a fuzz test that asserts schema
   validity. It imports no package that reaches the host.
2. **W2 wiring** (`internal/contract`, `internal/inspection`,
   `internal/usecase`, `internal/output`): `data.credentialDelivery` and
   `data.credentialDeliveryTruncated`, present only with `effectiveConfig`; a
   port for the classifier that reads the same file as `inspect` already reads;
   a short human rendering. CLI and MCP share the use case, so their `data` is
   equal after `observedAt`.
3. **W3 result schema (D11)**: `internal/schematest` loads the result schema of
   this version; `scripts/verify-v1-03.sh` and the schema location of the V1-06
   acceptance harness (`tests/acceptance/v1-06/v106/contract.py`) point to it.
   The harness's small validator learns `dependentRequired`, and its unit-test
   helper gives the effective-config view `credentialDelivery: []`. No V1-06
   journey step or expected value changes.
4. **W4 examples**: four native projects of the shape of `native-starters@v1`
   NS-040, with one home mount, `// BEGIN recipe:<mode>` and `// END
   recipe:<mode>` regions, `.gitignore` and placeholders only.
5. **W5 documentation**: `docs-site/content/docs/credentials/` (an index and one
   page per mode) with the markup of `interfaces.json` `recipe.markup`.
6. **W6 gate**: `scripts/verify-v1-07.sh`, `scripts/spec/validate-credential-recipes.mjs`
   (recipe markup, snippets, examples, canary scan) and
   `scripts/spec/check-credential-inspect.py` (the built binary against every
   golden, with canaries in the environment).

### File ownership

| Paths | Owner |
|---|---|
| `internal/**`, `cmd/**` | Implementation track |
| `examples/credential-*`, `docs-site/content/docs/credentials/**`, `scripts/verify-v1-07.sh`, `scripts/spec/*credential*`, the re-pointed schema locations | Implementation track |
| `tests/acceptance/v1-07/**` | Acceptance-test track |
| `scripts/verify-v1-07-host.py`, evidence of the host run | Integration owner and the host operator |
| `dev-notes/V1-07-credential-transfer.md`, the V1-07 entry of `roadmap.yaml` | Integration owner (this track adds the `devNote` field only) |
| `spec/credential-transfer/v1/**` and the rest of `spec/` | Nobody during the phase |

### Risks

| Risk | Handling |
|---|---|
| The classification is a review aid, not a detector | The docs and the index say so; a literal secret under a harmless name with no known shape is `ordinary` (`inspection.limits`) |
| A value, source path or secret id reaching a result, log or document | The classifier takes only the declaration bytes and builds entries from member names, flags and enumerated forms; tests plant canaries in values, paths, ids and names; the gate scans documentation, examples and fixtures |
| The result schema drifting between the Go types, the Python harness validator and the frozen file | One schema file; the Go tests, the harness and the gate all read it, and the harness validator fails on any keyword it does not know |
| `env-var` status and the BuildKit branch are decided by the first host run | The pages state both outcomes and say the decision is pending |

## 2026-12-09 Inventory and trace

**J** is a black-box journey of `journeys.md`; **C** is a component test on the
implementation track. Journeys J-CT-10 to J-CT-24 run on the host track.

| Requirements | Delivered by | Verification |
|---|---|---|
| CT-001 to CT-003 (no credential in starters and examples other than the four, no broad mount, credential-free default) | W4 examples only add the four named examples; no starter changes | J-CT-01. Gate: `validate-credential-recipes.mjs` (examples shape) |
| CT-004, CT-035, CT-073, CT-091 (no host file read, copy or side effect; no hook, decrypt, socket or engine; no content or validity of a credential) | W1 classifier is a pure function (a test forbids `os`, `os/exec`, `net`, `path/filepath` imports); W2 reads only the file `inspect` already reads | J-CT-05, J-CT-06. C: `TestNoFileOrNetworkImports`; gate: no file created, no hook ran, canary absent |
| CT-005 (no cryptography, secret provider, broker) | No such code or dependency was added; `go.mod` is unchanged | J-CT-01 |
| CT-006 (no secret-bearing schema member) | No schema or setting changed except the result schema's two read-only members | J-CT-04 |
| CT-010 to CT-018, CT-082 (recipes, anchors, risk, cleanup and rotation on the page, manual status, the home is sensitive, visibility, `--env-file` statement, rotation and revocation owners, one checklist, per-state lists) | W5 pages and index | J-CT-04. Gate: `validate-credential-recipes.mjs` |
| CT-019, CT-071, CT-075 (no canary or credential in any document; scanner forms) | W4, W5: placeholders only; the gate scans `docs/`, `docs-site/content`, `examples/` and the fixtures | J-CT-03. The scanner self-test and the evidence writer belong to the host harness |
| CT-020 to CT-025 (one example per mode, shape of NS-040, inert until supplied, `.gitignore`, `read-configuration`, custom user) | W4 examples; W5 file-bind page (custom user) | J-CT-02. Gate: `validate-credential-recipes.mjs`, the goldens; `read-configuration` is a host check (J-CT-10) |
| CT-030 to CT-032, CT-036, CT-103 (review card, approval outside the repository, no mediation claim, sensitive requests, work-scoped credential, `grantsHostAccess` no) | W5 pages (card table and approval paragraph on every page) | J-CT-04, J-CT-06 |
| CT-033, CT-034 (no host authority in the running container, only the agent socket) | W4 examples (no runtime socket, no `runArgs`); W5 agent-socket page | Host: J-CT-18 |
| CT-040, CT-044, CT-047, CT-049, CT-053, CT-056 (retired), CT-055 (retired) | W5 pages state the behavior | Host: J-CT-10 to J-CT-14 |
| CT-041, CT-042, CT-076 (persistent home) | W5 persistent-home page; the observed owner and mode stay open until J-CT-19 | J-CT-04; host: J-CT-19 |
| CT-043, CT-045 (file bind: one file or directory, `readonly`, `/run/secrets`, stub warning, symlink check not claimed) | W4 `credential-file-bind`; W5 file-bind page | J-CT-02, J-CT-04, J-CT-06 |
| CT-046 (agent socket) | W4 `credential-agent`; W5 agent-socket page | J-CT-02, J-CT-04; host: J-CT-12 |
| CT-048, CT-102, CT-104 (env variants and status; inspect does not read Compose or Features) | W5 env-var page and index state both outcomes of D9 | J-CT-04; host: J-CT-13 decides |
| CT-050 to CT-054, CT-083 (SOPS/age) | W4 `credential-sops` (ciphertext placeholder only); W5 sops-age page with the precheck, decrypt and cleanup commands | J-CT-02, J-CT-04; host: J-CT-14 |
| CT-057 to CT-059, CT-061 to CT-063 (BuildKit; disabled provider) | W5 buildkit page: both branches written, branch decided by `buildkit-probe.json` (D6, D12); prerequisite checks on the agent, SOPS, BuildKit and broker pages | J-CT-04; host: J-CT-16, J-CT-21, J-CT-23 or J-CT-24 |
| CT-060, CT-064 (remote daemon; broker manual) | W5 pages (platform support; broker page) | J-CT-04 |
| CT-070, CT-072, CT-074, CT-100, CT-101 (canary absence per mode, aibox output, native logs, host isolation, decoys) | `inspect` results, logs and stderr never carry a value (W1, W2); the host harness owns the scan | J-CT-05; host: J-CT-10 to J-CT-14 |
| CT-080, CT-081 (failure names step and mode; cleanup state) | W5 failure-behavior and cleanup sections | J-CT-04; host: J-CT-20 |
| CT-090, CT-092 to CT-094 (the `credentialDelivery` member, equal on CLI and MCP, goldens, absent without the flag) | W1, W2; W3 schema | J-CT-05, J-CT-06. C: `TestExamplesGolden`, `TestCredentialDeliveryCLIAndMCPAgree`, `TestCredentialDeliveryOnlyWithEffectiveConfiguration`; gate: `check-credential-inspect.py` |
| CT-095 (no `missing`, `not_authorized` or `unknown` status) | W2: no member other than the two is named for a credential; no entry reports whether a source exists | J-CT-05. C: the schema closes `data` |
| CT-096 to CT-099 (default rule, `unrecognized`, `not_inspected`, 256 entries and truncation, escaping, redaction and cuts) | W1 | J-CT-06. C: `TestClassificationGolden` (every kind), `TestOverflowKeepsTheFirst256`, `TestInputPointerIsEscaped`, `TestFieldsAreRedactedAndCut`, `FuzzClassify` |
| D11 (the result schema in force) | W3 | C: `schematest.LoadResult` in the Go tests; gate: `verify-v1-03.sh`, the V1-06 harness unit tests |

No requirement is `not applicable`, `blocked` or `deferred` beyond what the
contract places in later phases (overview, "Out of scope") and the host journeys.

## 2026-12-09 Version 2 (credential-transfer@v2)

v2 fixes the gaps that independent verification found (`spec/credential-transfer/v2/CHANGES.md`); v1 stays frozen. The implementation now follows v2 and the gate checks both freezes.

| Requirements | Delivered by | Verification |
|---|---|---|
| CT-105 (ambiguous or opaque mounts are `unrecognized`: repeated key, aliases of one field, `${...}` span with a comma, `${` in a target or in any value other than source and target, a volume source with `${` other than `${devcontainerId}`, a comma or non-string `type`/`source`/`target` in object form, `readOnly` with `readonly`; case-sensitive keys; `-v` with `${` and no colon) | `internal/credentialdelivery` `parseMount`, `parseMountObject`, `mountEntry` | C: `TestSecondVersionMountAmbiguities`, `TestAmbiguousMountKeysAreUnrecognized`, the classification golden; J-CT-06 |
| CT-106 (wrong-typed scope members: `privileged`, `workspaceMount`; `wrongTypes` lists; never fails on a non-object document) | same package, `member` | C: `TestWrongTypesGolden` (all 54 cases of `wrong-types.json`), `TestNotJSONObjectGivesNoEntry`; gate: `check-credential-inspect.py` runs the 54 cases through the binary |
| CT-107 (record-only `read-configuration` probe) | none in this track: host run (`scripts/verify-v1-07-host.py`) | J-CT-16 |
| CT-070, CT-090, CT-092, CT-093 (changed wording) | `buildkit` page names the `host_process_env` condition; CLI/MCP test compares `credentialDelivery` | J-CT-05, J-CT-23 or J-CT-24 |

The D11 schema re-pointing now names the v2 result schema (`internal/schematest`, `verify-v1-03.sh`, the V1-06 harness constant). Amended readings: 1 (scalar scope members are `unrecognized`, now in the contract), 2 (still the tokenizer text), 6 (v2 states the object-form rules: `readOnly` is `read_only` only for JSON `true`, other types give `read_write`), 7 and 9 unchanged; reading 4 is now in `workspaceMountNote` only for rule 1, and a volume `workspaceMount` still keeps `named_volume_mount`.

## 2026-12-09 Implementation readings

The contract is ambiguous or inconsistent at the points below. Each reading is
the one the code follows; none changes the contract. They are for the verifier.

1. **Non-container type errors produce no entry (container members only).** Verification round 1 (B-2) rejected this for scope members: a `privileged` that is not a boolean and a `workspaceMount` that is not a string are `unrecognized`/`sensitive`. A `mounts` member that is not
   an array, a `containerEnv`, `remoteEnv`, `features`, `build.args` that is not
   an object, a `runArgs`, `capAdd`, `securityOpt`, `build.options` that is not an
   array, a `workspaceMount` that is not a string, and a `privileged` that is not
   `true` produce no entry. `journeys.md` J-CT-06 (c) says so for `mounts`, and
   the reference classifier does the same, while `inspection.defaultRule` would
   also allow an `unrecognized` entry. An element that no rule accepts (a number
   in `mounts`, a non-string `containerEnv` value, a non-string `runArgs` element)
   is `unrecognized`.
2. **Valued flag without a value.** `inspection.credentialDelivery.runArgs.tokenizer`
   says that a flag of the value-taking set without a value is `unrecognized`;
   the code applies it to every such flag (including `--cap-add`, `--network` and
   `--label`), where the reference classifier is looser for some. A `--secret` or
   `--ssh` at the end of `build.options` still gives `build_secret` with form
   `none`, because `otherMembers.buildOptions` names that kind for the flag.
   The value-taking set is the union of the flags the rules list as valued.
3. **Bare dot-directory source.** A bind source `.ssh` (no slash) has the last
   segment `.ssh`, so by `mountRules` 5 it is `broad_bind_mount`; the reference
   classifier calls it `bind_mount`. Both are `sensitive`. No golden has the case.
4. **`workspaceMount` of type volume.** `workspaceMountNote` replaces the kind each
   rule names with `workspace_mount`, but the schema allows `workspace_mount` only
   with a path source form. A `workspaceMount` of type `volume` therefore keeps
   `named_volume_mount`, so that the result never fails its schema (CT-099). An
   unparsable `workspaceMount` string is `unrecognized` with target `mounts`, as
   rule 1 says.
5. **Empty names.** A target that would be empty (an empty `containerEnv` key, a
   mount without a target, a Feature option named `""`) cannot satisfy the schema's
   `minLength`, so the entry is `unrecognized` and its target is the member name.
6. **Mount object members.** `type`, `source` and `target` must be strings and
   `readOnly` or `readonly` a boolean; any other type makes the mount
   `unrecognized`. With both `readOnly` and `readonly`, `readOnly` wins.
7. **Duplicate keys.** A key that occurs twice in an object keeps the position of
   its first occurrence and the value of its last, as a decoder that lets the last
   member win reports it.
8. **Redaction of `target` and `input`.** "Settings-and-logging redaction" is read
   as the secret-bearing part, the known secrets of the process environment and
   the secret shapes (`redact.Redactor.Secrets`), not the home prefix, because
   neither field is a host path. The value shapes of the classification are the
   same shapes, compiled from `redact.SecretShapes`, so they cannot drift.
9. **Lengths are counted in characters** (code points), as the schema's
   `maxLength` counts them, for both cuts.
10. **Example comments.** The four credential examples carry the shape of NS-040
    and only the comments that explain their input; they do not repeat the full
    customization catalog of NS-041. Marked snippets are the whole `mounts` member
    (and `remoteEnv` for the agent), including the home mount, so that a reader
    sees the whole request; the region is byte-identical to the fenced block.
11. **Index status of `env-var` and `buildkit`.** The index table shows the catalog
    status (`qualified`, `conditional`) and states below it that `env-var` is
    provisional until J-CT-13 and that the BuildKit branch is recorded by the first
    host run. No page claims a decision that the host run has not made.
12. **`scripts/verify-v1-06.sh`** validates no `inspect` result against a schema
    file, so D11 changes nothing in it; the V1-06 checks that read the schema are
    the harness (`contract.py`) and its unit tests.
13. **No new dependency.** `go.mod` and `go.sum` are unchanged; the gate's Python
    check uses the `jsonschema` and `referencing` versions already pinned by
    `scripts/spec/validate-contracts.py`.

## 2026-12-09 Logbook

| Date | Entry |
|---|---|
| 2026-12-04 | Integration run 1 (integration owner `claude-opus-5-5`) on the gate binary and site: three product defects returned to the implementation track. **P1 (CT-036):** no page said that a sensitive request must not be approved without review, or listed the `sensitiveRequests` kinds and the negative fixture. **P2 (CT-017):** the `no-secret` rotation and revocation sections named no owner. **P3 (CT-048):** the `env-var` page did not state that the recipe holds no secret literal in `devcontainer.json`, Compose files, image metadata, the image, CLI arguments or logs. Fixed in the implementation track: a "Sensitive requests" section on the index, the sentence in every review-card approval paragraph, owners on every rotation and revocation, the `env-var` statement; the recipe check asserts all three. |
| 2026-12-04 | Integration run 1 (integration owner `claude-opus-5-5`, Anthropic) at `d83d83da` (both tracks merged on `feat/v1-07-credential-transfer`): offline gate passed; journeys J-CT-01, 03 and 06 passed, J-CT-02, 04 and 05 failed. Classification against the contract: test defects T1 (synthetic repository collided with the real examples), T2 (`mcp serve` without `HOME`, correctly refused with `no_home`), T3 (unquoted anchors in the minified site), T4 (CT-014 pattern matched a sentence about an error message), T5 (access wording "read and write") returned to the tests track; product defects P1 (CT-036 statements and sensitive kinds), P2 (CT-017 owner on `no-secret`), P3 (CT-048 statement) returned to the implementation track. |
| 2026-12-04 | Integration run 2 at `bf03aee1`: J-CT-01, 02, 03 and 06 passed; J-CT-04 (4) and J-CT-05 (10) failed, all test defects. T6: CT-014 forbids a claim whose subject is a store; sentences whose subject is a message or the recipe (the statement CT-048 requires) are not such claims. T7: `mcp serve` was started without the CLI's log flags; integration-owner decision: the MCP session gets the same invocation-layer log flags (settings-and-logging reading 9), and the comparison of CT-090/CT-093 excludes the `output.format` entry, which the CLI sets only by invocation while MCP fixes it (as V1-06 decided for J-OUT-02). Tests readings R-27 and R-28. |
| 2026-12-04 | Integration run 3 at `2cbf0bce`: offline gate passed; 147 V1-07 and 44 V1-06 harness unit tests passed; **6 of 6** V1-07 offline journeys and **41 of 41** V1-06 journeys passed on the gate's binary (SHA-256 `49591c8d…`, `-trimpath`); the gate's `--acceptance-summary` run recorded the counts. Evidence: [`evidence/v1/V1-07-2cbf0bce/`](../../evidence/v1/V1-07-2cbf0bce/). Next: independent verification of the offline candidate, then the owner's linux/amd64 Docker host run (`scripts/verify-v1-07-host.py`), which also decides the BuildKit branch (D6, D12) and the `env-var` status (D9). |
| 2026-12-04 | Verification round 1 (product items): B-1 a repeated mount key or two aliases of one key is `unrecognized` (the engine takes the last); B-2 wrong-typed `privileged` and `workspaceMount` are `unrecognized`; B-3 the SOPS recipe removes the plaintext and stops when the output mode is not 0600; H-5 `openssh-client` pinned in the agent example's Dockerfile. SD-1 waits for `credential-transfer@v2`. |
| 2026-12-04 | `credential-transfer@v2` frozen (`5c9adf38`, tag `spec/credential-transfer/v2`). Implementation switched: SD-1 and B-1/B-2 as v2 states them, all 54 `wrong-types.json` cases, gate and re-pointed schema locations on v2. |
| 2026-12-04 | Independent verification round 1 (`claude-opus-5-5`, sage) of `1680e910`: **ready after fixes**, 14 blocking items: product B-1, B-2, B-3, H-5 (agent image without an SSH client); host harness H-1 to H-9, W-1, W-2; plus T-A, T-B, T-N2 and spec defects SD-1 to SD-3. Owner decision: fix SD-1 now through `credential-transfer@v2`. Integration-owner readings: H-4 (a BuildKit `env=` source may be in the build process's environment; stated in v2) and J-CT-19 on a test-only image derived from the starter (R-30). The tests track fixed the harness items and added `tests/acceptance/v1-07/run-host.sh` and `--interactive` in `run-orbstack-amd64.sh`; `sops` v3.13.3 is a pinned release download (SHA-256 `e5bec334…`, checked against the published checksums); the other host packages were checked in Debian snapshot 20261028T000000Z. |
| 2026-12-04 | `credential-transfer@v2` review: two independent rounds (sage); the round-2 fix (R2-B1, `${…}` without a comma in a value other than source and target, and a volume source with `${…}`) was checked by the integration owner with own cases, including the exact `${devcontainerId}` exemption. |
| 2026-12-04 | Integration run 4 at `03b58246`: gate passed; 5 of 6 V1-07 journeys; J-CT-04 failed "buildkit: selected branch": test defect T8 (the T-A check required a selected branch before the host run that decides it, CT-063). Fixed in the tests track: the branch and env-var checks depend on the candidate's host evidence (R-37). |
| 2026-12-04 | Integration run 5 at `638d4706`: offline gate passed (508 contract fixtures, 54 wrong-type cases through the binary); 192 V1-07 and the V1-06 harness unit tests passed; **6 of 6** V1-07 offline journeys and **41 of 41** V1-06 journeys passed on the gate binary (SHA-256 `2cd9b709…`, `-trimpath`). Evidence: [`evidence/v1/V1-07-638d4706/`](../../evidence/v1/V1-07-638d4706/). Next: independent verification round 2, then the owner's linux/amd64 host run. Absolute dev-container paths in `inspect-*.json` are kept, as in all earlier phase evidence, because the gate records their digests. |
| 2026-12-05 | Independent verification round 2 (last; `claude-opus-5-5`, sage) of `af30ab36`: **ready after fixes**. Product R2-1 (any repeated mount key but `volume-opt`) and R2-2 (comma and `${` rule on every object member) fixed in `0ccfe406`. Tests: R2-3 (terminal kept for J-CT-14 under `--interactive`, with a preflight), NEW-1 (branch A `up` on the built image), R2-4 (host evidence of an ancestor commit, R-39), R2-N1 (exact snapshot versions where verified; the rest recorded as live mirror), R2-N2 (evidence salvaged before machine deletion), T-N2, and J-CT-06 cases for R2-1/R2-2 (R-38), in `d7363f9`. No third round (budget): the integration owner reviewed the wrapper diff and reran the verifier's attack cases on the run-6 binary; only the intended controls (home volume `${devcontainerId}`, workspace binds, plain volume) are `ordinary`. |
| 2026-12-05 | Integration run 6 at `b65d31b6`: offline gate passed; 202 V1-07 and the V1-06 harness unit tests passed; **6 of 6** V1-07 offline journeys and **41 of 41** V1-06 journeys passed on the gate binary (SHA-256 `72ceef9d…`, `-trimpath`). Evidence: [`evidence/v1/V1-07-b65d31b6/`](../../evidence/v1/V1-07-b65d31b6/). Offline candidate ready for the owner's linux/amd64 host run. |
| 2026-12-06 | Host run 1 by the owner on debian-13-amd64 (OrbStack, translated amd64, Docker): 11 journeys passed. J-CT-24 was not applicable, because the BuildKit probe selected **branch A** (CT-063). Two journeys failed because of faults in the test, not in the product. J-CT-13: the harness read a missing `.cid` attribute. J-CT-21: `DOCKER_BUILDKIT=0` is ignored by buildx, so the build succeeded, which is correct; the harness now sets a missing `BUILDX_BUILDER` and checks that premise first. The deviation is recorded for credential-transfer@v3. The fix is in `c5e97af5`, merged at `927be627`. |
| 2026-12-09 | **Owner decision:** the rerun of J-CT-13 and J-CT-21 is skipped, and the phase merges on host run 1 together with offline integration run 6 and the V1-09 regression runs (V1-07 6 of 6 on every V1-09 integration run up to `3ea3b334`). The two harness fixes have not run on a host. The next V1-07 host run must include J-CT-13 and J-CT-21. Host run 1's evidence was reviewed by the integration owner and is not kept in the repository. |
