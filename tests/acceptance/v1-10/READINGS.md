# Readings of harness-state@v1 by the V1-10 tests

Each entry: requirement, the reading the tests apply, and what a different reading would
change. Where the text is exact the tests follow it and do not appear here.

| ID | Req | Reading |
|---|---|---|
| R1 | freeze | Fifteen frozen `.mcp.json` merge fixtures were absent at freeze d5406fc1 because the root `.gitignore` ignores that name. A journey needing one fails with `missing input: <path>`. The unit tests regenerate them (`unit/overlay.py`) from the reference model and check the results against `cases.json`. The integration owner moved the tag to 6d8e5513; the permission system refused the one-time fetch in this clone (the brief says never fetch), so the clone still lacks them. |
| R2 | HS-122 | A case without `before` starts from a project that holds only the definition; with `before`, the files are written with mtime 2001 so that a rewrite is visible. "Not written" means identical bytes, inode, mode and mtime. |
| R3 | HS-044, HS-054 | A new file has mode 0644. An existing file keeps mode and owner (checked as uid 4242:4343 after chown when the gate is root). |
| R4 | HS-043, HS-124 | A refused file is untouched and the run still merges every other target; exit 3. The second valid target for hooks refusals uses a second source for another harness. |
| R5 | HS-053, HS-126 | A project equal to, inside, containing or symbolically linked to a home is refused with `path_escape` for every target that has a native file; rows with action `unsupported` or `not_selected` are not counted. HOME unset or empty also refuses. |
| R6 | HS-052 | `--harness` of a harness with no native target for the kind gives an `unsupported` row and exit 2 only when no target is named validly. |
| R7 | HS-097 | Size limits: source 256 KiB, native file 4 MiB, definition 1 MiB are tested one step over; an over-limit native file is `native_file_unparseable`, an over-limit source or definition exits 2. |
| R8 | HS-025, HS-026 | The warning line is the `launcher.warningLine` pattern, at most 300 characters, and holds no path or user-controlled id (`NOSUCH`, `BAD ID` give harness null). |
| R9 | HS-024, HS-082 | The environment of a launched harness equals a baseline taken with `/bin/sh -c env` (dash exports PWD) plus `AIBOX_AGENT_HARNESS`; no other variable, no argument. |
| R10 | HS-027 | The launcher never searches PATH: a decoy `gemini` on PATH must not be run when `<binDir>/gemini` is absent. |
| R11 | HS-123 | The shipped binary is the reproducible `go build` without the `harnesstest` tag; it ignores `AIBOX_HARNESS_*` variables and rejects `--test-*` with exit 2. |
| R12 | HS-068, HS-094 | `data.credentialDelivery` (credential-transfer@v2) legitimately prints a socket target; the "no path printed" check looks at `harnessState` only. Canaries are scanned in stdout, stderr, the trace log and the MCP stream in all encodings of `canary.forms`. |
| R13 | HS-069 | Inspect reads no login file: surrogate files have mode 000 and owner 65534; inspect run as uid 65534 or root must still succeed and leave the home tree digest unchanged. |
| R14 | HS-006, HS-100 | Pins come from the tool-catalog fixtures; `tau` is not an `AiHarness` variant in v0, it is checked through the ledger addon `ai-tau`; every active v0 variant is a v1 identity. |
| R15 | HS-121 | Lockfile: version 3, https `resolved` and a sha512 `integrity` for every package, no link, git or file source, pi integrity equal to the pin, `npm ci --ignore-scripts`; two builds per architecture are byte-identical. |
| R16 | HS-112..115, HS-128 | A section anchor is `{#id}` in the source or `<h2 id>` in the built page, with underscores as hyphens. Required statements are compared after removing backticks and asterisks and collapsing whitespace. A harness row is a table row naming `ai/<id>`, the pin, every stateDir and a delete command (`rm`, `rmdir`, `unlink`). "Every option shown as a comment" follows `examples/customized` (full-line `//` comments) and ignores option names that file already omits. The roadmap is flow-style YAML and is read with regular expressions. |
| R17 | HS-084 | "No network" is shown by running each command in `unshare -rn` (no interfaces); `strace` is the fallback and also gives the open trace. If neither exists, J-HS-09 fails and names the missing tool. |
| R18 | HS-064, HS-065 | The search for `rm -rf`, `volume rm`, `chown`, `docker.sock` and `--privileged` covers the runtime and pi Features, `cmd/aibox-harness`, the example and the docs pages, outside code fences introduced as native cleanup. |
| R19 | HS-120 | No command of the project definition and no native file is executed by plan, launch, merge or inspect (a marker file proves it). |
| R20 | HS-127 | Permission steps use setpriv as uid and gid 65534; no setpriv or no root fails the journey. |
| R21 | host | J-HS-10..17 need a registry: `registry:2` (option `--registry-image`) on 127.0.0.1:5000, labelled with the run id. Go for the host `aibox` comes from go.dev with its published SHA-256; Node and the CLI are checksum-pinned. |
| R22 | host | Some sub-assertions are simplified (J-HS-14 uses `script` for a pseudo-terminal and a stub env/mount/fd probe through the dry-run decision; J-HS-15 reads findmnt and socket facts; J-HS-12 compares the surrogate state, not the bind owner beyond existence). The script was not run. |
| R23 | HS-121 | "No `--before`" applies to the commands `install.sh` runs. Comment lines and the unused generic npm-global code of the shared library `lib/aibox-feature.sh` are dead text; the library counts only when `install.sh` calls a function whose body uses `--before`. |
| R24 | HS-069, 090, 094, 127 | `--log-file` must lie inside the log directory (settings-and-logging@v1, `path_escape`). The J-HS-04 inspect runs pass `--log-level trace` without `--log-file`; trace output on stderr is scanned for canaries. |
| R25 | HS-043, 124 | The duplicate-marker cases run exactly as `cases.json` defines them: one source and one harness. A second valid target is checked only for the cases whose kind is mcp. |
| R26 | HS-113 | The pages list stateDirs, Feature id and pin in a table row per harness. The native delete command may be anywhere on the pages, matched per harness (a fenced block where `# <id>` introduces its `rm` lines, or the row). |
| R27 | HS-064, 065, 080 | "Every script, Feature and doc of this version" means the files V1-10 introduces. The example's `.devcontainer/Dockerfile` and `install-tools.sh` are copies of the frozen starter; a hit there is excluded only when every line holding the pattern also occurs in the template file of the same name under `templates/src`, and the exclusion is recorded as a note in the evidence. |
| R28 | HS-003 | The Cursor section is checked with its heading: `host-only`, `host only` or `on the host` must appear, together with a statement that the container has no Cursor executable or Feature. |
| R29 | HS-114 | "Marked unpublished in its comments": a full-line `//` comment of the example says `unpublished`, `not published` or `not yet published`. The word outside a comment does not count. |

## Not testable from the specification alone

* A real provider login, quota or session behaviour (out of scope, D13).
* That the product refuses to read login files when it holds the permission to (only the
  observable effects are tested: no access error, no change, no leak).
* Stub-based proof that `--version` of a real harness creates only the listed home names
  (recorded, not asserted, as HS-070 states).
* Reproducibility across Go toolchain versions: only the pinned toolchain is compared.