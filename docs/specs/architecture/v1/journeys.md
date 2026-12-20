# Architecture: acceptance journeys

Normative. `interfaces.json` and `requirements.md` prevail over this file. A journey is a script run or a review that anyone can repeat; the kind is named in each heading line. Offline journeys need Python 3.11 only unless they say Go; host journeys need a disposable host and belong to the frozen specifications named.

## Common setup

- `R` is a clean checkout of the commit under test. Go commands run in the gate image `localhost/aibox-docs-build:go1.27.0` (`scripts/verify-v1-*.sh` use it); the checker needs no Go.
- A journey that runs a frozen specification's journey cites that specification's own journey IDs; it adds no step of its own to them.

## Journeys

### J-AR-01: Concept and scope

- **Kind:** inspection
- **Covers:** AR-001, AR-002, AR-003, AR-004, AR-005
- **Run:** Read `## Concept` and `interfaces.json` `scope`. List the top-level directories and the executables (`ls cmd`, `ls features/src`).
- **Expect:** Every directory and executable belongs to a part of `scope.inScope`; nothing of `scope.outOfScope` exists in the tree (no daemon entry point, no registry, no plugin SDK). The owner reads the concept and the non-goals and approves them (SDD-032).

### J-AR-02: Package catalogue and dependency rules

- **Kind:** offline script
- **Covers:** AR-013, AR-014, AR-015, AR-016, AR-017, AR-018, AR-019
- **Run:** Run `python3 scripts/spec/check-architecture.py`.
- **Expect:** Rules C01 to C07 print `ok`. The catalogue lists every package, every import is allowed by role (and by `mayImport` where the catalogue limits it), no cycle, the SDK only in the MCP adapter, `package main` only in entries.

### J-AR-03: Container helpers hold no operator and no network reach

- **Kind:** offline script
- **Covers:** AR-020, AR-021
- **Run:** Run the checker; read rules C08 and C09.
- **Expect:** No helper closure contains the lifecycle, the MCP adapter, the use-case package or the SDK. The only network packages are those of the catalogue, each with an existing `allowedBy` requirement: `net/http` for `aibox-status` and `internal/terminal/status`, `net` for `aibox-theme` (unix socket).

### J-AR-04: Host effects stay with the operator

- **Kind:** offline script + frozen journeys
- **Covers:** AR-006, AR-012, AR-022, AR-037
- **Run:** Run the checker (rule C10). Run the offline journeys of `environment-lifecycle@v2` and `operation-core@v1` for the argument-vector runner.
- **Expect:** Only `cmd/aibox` and `internal/mcpserver` import `internal/lifecycle`; no source starts `sh -c` or names a runtime socket outside the files of catalogue `hostEffects`; the runner refuses a relative executable and uses no shell.

### J-AR-05: One owner for each executable, Feature and machine interface

- **Kind:** offline script
- **Covers:** AR-023, AR-025, AR-026
- **Run:** Run the checker; read rules C11, C12 and C13.
- **Expect:** Each `cmd` directory is in the catalogue and declared by exactly its owner; the 123 Feature directories split into the 117 aibox-owned entries of the tool catalog and 6 that exactly one specification declares; no machine-interface member is claimed twice.

### J-AR-06: Entry points, parity and the registered operations

- **Kind:** Go tests
- **Covers:** AR-008, AR-024, AR-027, AR-028
- **Run:** Run `go test ./internal/architecture ./cmd/aibox -run 'TestA|TestUseCase|Parity'` in the gate image.
- **Expect:** Tests A1 to A5 and the use-case table pass; the CLI and the MCP black-box suites return equivalent envelopes; the registry lists exactly the operations of `operator-interface@v4`.

### J-AR-07: Mutating operation, interruption and recovery

- **Kind:** frozen journeys
- **Covers:** AR-009, AR-029, AR-030, AR-031, AR-032, AR-033, AR-047
- **Run:** Run the offline journeys of `environment-lifecycle@v2` with the fake runtime: interrupt `up` after the child started; run the same request again; run `rebuild` against a replaced container.
- **Expect:** The first run leaves a record with the last confirmed step and an unknown effect; the second run inspects before it acts and reports recovery guidance; the replaced container gives `identity_changed`; two concurrent requests for one environment run one after the other.

### J-AR-08: Result channels, envelope and exit classes

- **Kind:** Go tests + black box
- **Covers:** AR-034, AR-035, AR-036, AR-051
- **Run:** Run `aibox inspect --context local --project examples/minimal --format json` and with an invalid flag; run the MCP client of `tests/acceptance/v1-09`.
- **Expect:** Standard output holds one envelope valid against `aibox.operation-result/v1` and nothing else; the invalid call gives an `invalid_request` envelope or one diagnostic line and exit 2; MCP standard output holds only protocol messages; an unmeasured value is `unknown`.

### J-AR-09: Authority separation

- **Kind:** frozen journeys
- **Covers:** AR-006, AR-007, AR-040, AR-044
- **Run:** Run the authority journeys of `operator-interface@v4` (forged `--context`, `--policy` with `local`, a policy inside the project root) and the starter scan of `credential-transfer@v2`.
- **Expect:** `local` refuses `--policy`; `operator` without `--policy` is a usage error; a policy under the project root is rejected; no starter or example mounts a runtime socket, a host home or a broad directory.

### J-AR-10: Documentation of the structure

- **Kind:** inspection
- **Covers:** AR-052
- **Run:** Compare `docs-site/content/docs/architecture` with `overview.md` and `interfaces.json`.
- **Expect:** The five pages exist and name the same packages, executables and decisions, or list the difference.

### J-AR-11: State, settings and managed output

- **Kind:** frozen journeys
- **Covers:** AR-042, AR-043, AR-045, AR-048
- **Run:** Run the settings journeys of `settings-and-logging@v2` and the refresh journeys of `terminal-workspace@v3`; run the checker (rule C15).
- **Expect:** A key from a layer it does not allow fails with `unauthorized_source`; logs never reach MCP standard output; refresh refuses a symlink target and keeps the previous generation; every state location has an owner.

### J-AR-12: Decisions and dependencies

- **Kind:** offline script + gate
- **Covers:** AR-049, AR-050, AR-053, AR-054, AR-055
- **Run:** Run the checker (rules C14 and C17); run `gofmt -l .` and `go vet ./...` in the gate image; run `aibox --help`.
- **Expect:** go.mod and `dependencies` agree; `cmd/aibox` does not import `flag`; `internal/output` imports no YAML module; gofmt lists nothing; the help shows style A.

### J-AR-13: Security and data

- **Kind:** inspection + frozen journeys
- **Covers:** AR-046, AR-056, AR-057
- **Run:** Read `## Security and data`; run the canary scans of `credential-transfer@v2` and `workspace-review@v2`; run `aibox remove` without `--purge-home` in the fake runtime.
- **Expect:** Each trust boundary names its control and its rules; no canary reaches an image layer, a log, a guide or a record; `remove` keeps the home volume and every other volume, image and network.

### J-AR-14: Negative controls: each rule fails on a planted violation

- **Kind:** offline script
- **Covers:** AR-013, AR-014, AR-015, AR-016, AR-017, AR-018, AR-019, AR-020, AR-021, AR-022, AR-023, AR-025, AR-026, AR-043, AR-049, AR-052, AR-054, AR-055
- **Run:** Run `python3 scripts/spec/check-architecture.py --self-test`.
- **Expect:** The unchanged copy passes; each of the planted violations of `fixtures/negative-controls.json` makes the rules it names fail.

### J-AR-15: Independence and delivery

- **Kind:** host journeys of frozen specifications
- **Covers:** AR-001, AR-009, AR-010, AR-011, AR-038, AR-039, AR-041
- **Run:** Run the host journeys of `native-starters@v1` and `tool-catalog@v1`: build and start a starter with the pinned Dev Container CLI only; build with and without a Feature; build on an unsupported base.
- **Expect:** The workspace builds and starts without the aibox executable; a workspace without a Feature has none of its files; the unsupported base fails at build before any install; the definition is unchanged.

## Check of this specification

`python3 scripts/spec/check-architecture.py` (rule C16) checks that every requirement and every journey cite each other. `python3 .standards/standards.py check-specs --base origin/main` reports no error under `docs/specs/architecture/`. `scripts/spec/validate-contracts.py` runs the checker and validates the catalogue against `schemas/catalog.schema.json`.
