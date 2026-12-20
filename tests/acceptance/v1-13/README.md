# V1-13 acceptance suite (workspace-preview@v3)

Black-box tests written from the frozen specification `docs/specs/workspace-preview/v3` (and TW-290 to TW-292 of
`docs/specs/terminal-workspace/v3`) only. No product code was read when writing them.

| Part | What |
| --- | --- |
| `run.sh` / `runner.py` | the offline journeys J-PV-01 to J-PV-23, one process per journey, parallel, each with a time limit |
| `run-host.sh` + `scripts/verify-v1-13-host.py` | the host journeys J-PV-30 to J-PV-38 on a disposable linux/amd64 Docker host |
| `pv13/` | harness (`lib.py`, the fake-tool program `fakeprog.py`) and one module per journey group |
| `unit/` | unit tests of the harness, of the runner and of the host script (no product needed) |
| `READINGS.md` | how ambiguous or open points were read, spec defects, open work |

## Run

```sh
tests/acceptance/v1-13/run.sh \
  --aibox-preview PATH --aibox-tex PATH --aibox-copy PATH --aibox-pdf-server PATH   # built with -tags pvtest
  [--aibox PATH --aibox-tmux PATH --aibox-agent-signal PATH --aibox-status PATH --aibox-harness PATH]   # J-PV-23 (-tags twtest)
  --evidence DIR [--journey J-PV-04 ...] [--jobs 3] [--timeout-journey 900] [--list]
```

Exit 0: all selected journeys passed. 1: a journey failed (a missing input fails its journey and is named `missing input: ...`).
2: usage or infrastructure error. Evidence: `DIR/journeys/<ID>.json`, `summary.json`, `summary.txt`.

Tools: `tmux` (J-PV-12/13 offline-tmux), `strace` (J-PV-06/19), `vim` (J-PV-11), `lua5.4` (J-PV-09), `hugo` and `uv` (J-PV-01/21), `go`
(J-PV-02). The gate image `localhost/aibox-docs-build:go1.27.0` has no `vim` and no `lua5.4`: run the suite in the private image
`localhost/aibox-docs-build:v113` (built from `tools/docs-build/Containerfile`: vim, lua5.4, less, p7zip-full, sqlite3, tmux, strace and the pinned Yazi 26.9.1; the shared `go1.27.0` tag is not touched). A missing
tool is a named failed check, never a pass.

```sh
python3 -I -m unittest discover -s unit -t .      # from this directory: the unit tests, no product
python3 scripts/verify-v1-13-host.py --selftest   # from the repository root: the host script's own checks
```

## Design rules (as in V1-11 and V1-12)

* Every expected value comes from the specification (`interfaces.json`, fixtures, goldens, journeys), none from product code. The
  reference model `scripts/spec/workspace_preview_reference.py` is spec tooling and is used only for its YAML renderer.
* External tools are replaced by **one** fake program installed under every tool name (`pv13/fakeprog.py`). It logs argv, the whole
  environment, working directory, rlimits, session, `NoNewPrivs`/`Seccomp`, and fails (exit 99, `.violations.jsonl`) on an argument
  vector that the case does not list. Behaviours (`ok`, `fail`, `timeout`, `ignore_term`, `fork`, `flood`, `inet`, `io_uring`, `x32`, ...) come
  from a behaviour file, so a hostile renderer is a data row.
* Hostile inputs (archives with `../` and absolute entries, FIFOs, link loops, links to `/etc`, SVG with remote references, CSV with
  formulas, SQLite, PNG-in-ZIP, playlists, PDFs with JavaScript, names such as `$(touch pwned).md`, `-rf.md`, `a;b.md`, a newline and a 255-byte
  name) are rendered with and without tools while a loopback listener records connections; the source tree is hashed before and after
  and no `pwned` file may appear. Snapshots never open a FIFO.
* No vacuous pass: a journey without a check fails; a count of zero where items are needed is a failed check; the host script records the
  human checks as `false` (`unverified`) until a human file says otherwise.
* `unit/test_journeys.py` runs the fast journeys against a product that does nothing: each must fail through checks, none through a
  harness exception.

## Not covered offline (and where it is covered)

* x86_64-only and x32 seccomp filter cases, other architectures: the suite runs on whatever machine the products are built for;
  the cases that need another ABI are in the real-tool hostile corpus of J-PV-33.
* The installer's managed-block edit of `/etc/vim/vimrc.local` (J-PV-11 reads the finished file, J-PV-30 reads the installed result).
* A browser (J-PV-36 needs a human choice of a headless browser) and a port-forwarding client (J-PV-37).

## Hostile proofs of the security checks

`mutants/run_mutants.py --repo DIR --out DIR [--mutant ID] [--list]` builds the unmodified products (the control must pass) and then products with ONE
protection removed (socket filter, no_new_privs, rlimits, environment scrub, sanitizer, cache symlink refusal, `-no-shell-escape`, forbidden TeX options, `..` in paths,
symbolic-link clean, TeX environment scrub, Host check, cross-site check, manifest root confinement, method rule, header budget, read-only server). Each must be caught by
the journeys that guard it with a failing check of the expected kind; a mutant that survives, or a replacement that does not match exactly once, is an error.
A broken Yazi plugin is caught by J-PV-09 (real Yazi). Run it in the gate image after any change to a protection or to its check.

## Tests of the installer

`pv13/install_probe.mjs` (driven by `pv13/install.py`) runs the real `install.sh` through the Node test doubles of the Features component tests in a scratch root: the
managed block of `/etc/vim/vimrc.local` (absent file, empty, unterminated last line, own lines, old block in the middle or at the end, already current), the unsupported base,
a tampered file and a dropped `SHA256SUMS` entry. The tree columns as a non-root user (uid 65534) are run by J-PV-10 with `subprocess.run(user=...)`.
