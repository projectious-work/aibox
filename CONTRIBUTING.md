# Contributing to aibox

## v1 Go line

Build the v1 CLI with `go build ./cmd/aibox`. Before committing v1 changes,
run `go test ./...`, `go test -race ./...`, `go vet ./...`, the affected
`scripts/spec` validators and the v1 Hugo build. V1-03 has a single exact-candidate
gate: `./scripts/verify-v1-03.sh`. Each executable roadmap increment must
demonstrate equivalent CLI and stdio MCP results and refusals. Rust/Cargo
checks in the legacy instructions below apply to retained v0 work, not v1.

## Retained v0 Rust line

## Prerequisites

- Rust stable toolchain (`rustup`)
- `cargo` on PATH
- The dev container (`.devcontainer/`) is the recommended environment — it includes
  the cross-compiler for x86_64 and all release tooling.

## Build

```bash
cd cli && cargo build           # debug build
cd cli && cargo build --release # release build
```

## Test

```bash
# All tests (unit + integration + E2E tier 1 — no container needed)
cd cli && cargo test

# Lint — zero warnings required
cd cli && cargo clippy --all-targets -- -D warnings

# Format check
cd cli && cargo fmt -- --check
```

### E2E Tier 2 (full container lifecycle tests)

Requires the `aibox-e2e-testrunner` companion service running alongside the devcontainer.
The repo devcontainer also needs an SSH client (`openssh-client`) because Tier 2 tests deploy to the companion via SSH/SCP; rebuild the devcontainer after pulling changes that touch `.devcontainer/Dockerfile.local`.

```bash
# 1. Build the CLI binary
cd /workspace/cli && cargo build

# 2. Run E2E tier 2 tests (deploys binary to companion via SCP on first run).
# This also runs the release-gated disposable kind cluster; visual matrices
# remain opt-in.
cd /workspace && ./scripts/maintain.sh test-e2e

# Run a specific E2E test
cd /workspace/cli && cargo test --features e2e -- lifecycle
```

The deploy step is guarded by `std::sync::Once` — runs once per `cargo test` invocation.
Re-running after a code change: `cargo build` again, then re-run
`./scripts/maintain.sh test-e2e`.

The companion must be rebuilt after changes to its Dockerfile or Compose
override. It runs systemd as PID 1 in a private cgroup namespace so SSH
sessions receive a delegated user slice for rootless Podman:

```bash
docker compose -f .devcontainer/docker-compose.yml \
  -f .devcontainer/docker-compose.override.yml \
  up -d --build --force-recreate aibox-e2e-testrunner
```

### Visual E2E tiers

The generated tmux/Yazi visual tests run real SSH/asciinema sessions in the
companion container. They are intentionally opt-in because they are slower and
because release validation should choose the tier that matches the changed
surface:

```bash
./scripts/maintain.sh test-e2e-visual-status # layouts, themes, tmux status rows
./scripts/maintain.sh test-e2e-visual-tabs   # tab traversal, tools, harnesses
./scripts/maintain.sh test-e2e-visual-yazi   # Yazi previews, git symbols, plugins
./scripts/maintain.sh test-e2e-visual        # all visual tiers
```

To generate current-release source artifacts for documentation screenshots or
screencasts:

```bash
./scripts/maintain.sh test-e2e-doc-captures
```

Set `AIBOX_E2E_VISUAL_ARTIFACT_DIR` to override the default output directory
(`docs-site/static/img/e2e/`).

## Before committing

```bash
cd cli && cargo test && cargo clippy --all-targets -- -D warnings
```

Both must be clean. `cargo audit` must also be clean before tagging a release.

Use the repository's canonical Git identity for release and maintenance
commits:

```bash
git config user.name projectious
git config --get user.name
git config --get user.email
```

The reported email must match the canonical maintainer identity configured for
the repository. Do not substitute a harness-generated or container-local
identity in release commits.

## Commit message format

Conventional commits: `feat:`, `fix:`, `chore:`, `docs:`.
Always reference GitHub issue numbers: `fixes #N`, `refs #N`.
Include `Cargo.lock` in version bump commits.

## Release

The v1 line is released with `scripts/release-v1`; follow
[the v1 release process](docs/engineering/v1-release-process.md). The rest of
this section describes v0, except for the branches and the documentation.

See `archive/processkit/notes/NOTE-20260411_0000-LoyalSpruce-aibox-release-process.md` for the full v0 release process (archived record).
Branches follow GitHub Flow (`.standards/git-branching-and-releases.md`):
short-lived `feat/`, `fix/`, `chore/` and `spec/` branches from `main`,
squash-merged after owner approval. `main` is the v1 line; v0 is maintained on
`lts/v0`.

A release is cut on a `release/vX.Y.Z` branch that holds one commit,
`chore(release): vX.Y.Z`: from `main` for v1, from `lts/v0` for v0. After the
squash merge, tag that commit and publish. v0 quick summary, from a checkout
of `lts/v0`: `./scripts/maintain.sh release X.Y.Z` (in container) then
`./scripts/maintain.sh release-host X.Y.Z` (on macOS host).
The container-side command requires tracked release notes and compatibility
metadata, validates the root README and contributor guidance, and completes a
production Hugo build before it permits tag or GitHub-release
publication.

The documentation of a release is published from its candidate record. After
the build step and before the tag, write the record from the clean HEAD of the
release branch (it names HEAD's tree, the binaries with their SHA-256 and the
committed release notes; it never tags, publishes or deploys):

```sh
scripts/docs-matrix candidate record --version vX.Y.Z \
  --binary linux/amd64=dist/<amd64 file> --binary linux/arm64=dist/<arm64 file>
```

The release command then demands `dist/candidate-vX.Y.Z.json` and a passing
documentation dry run before it creates the tag (see `docs-site/README.md`,
"The candidate record"). An unattended release passes `--yes`.

Release validation and publication run locally. Do not introduce GitHub Actions
or another hosted CI release path. The local release tooling runs independent
gates concurrently, records exact-commit evidence under `dist/release-evidence/`,
and reuses that evidence only when its source, toolchain, environment scope,
and produced artifact checksums still match.

## Repository layout

| Path | Owns |
|------|------|
| `cli/` | The Rust CLI — the only shipped artifact besides addon YAMLs |
| `addons/` | YAML addon definitions (python, rust, node, latex, …) |
| `images/` | Container image build recipes published to GHCR |
| `docs-site/` | Hugo documentation site (brand theme) |
| `scripts/` | Release and maintenance tooling |
| `archive/processkit/` | Read-only records of the former processkit setup (work items, decisions, notes, …) |
| `docs/adrs/` | Architecture decision records |

**Key Rust modules:**

| Module | Responsibility |
|--------|---------------|
| `cli/src/main.rs` | Entry point, tracing setup, dispatch |
| `cli/src/cli.rs` | clap derive-based arg parsing |
| `cli/src/config.rs` | `aibox.toml` deserialization (serde + toml) |
| `cli/src/generate.rs` | Dockerfile / compose / devcontainer.json generation |
| `cli/src/container.rs` | `up` / `down` / runtime lifecycle helpers |
| `cli/src/content_source.rs` | processkit release-asset fetcher with fallback strategies |
| `cli/src/content_install.rs` | Install map — where each processkit file lands |
| `cli/src/content_init.rs` | `install_content_source` orchestration; templates mirror |
| `cli/src/content_diff.rs` | Three-way diff; migration document generation |
| `cli/src/mcp_registration.rs` | Per-harness MCP server registration |
| `cli/src/processkit_vocab.rs` | **Central constants module** — all processkit vocabulary |
| `cli/src/addon_loader.rs` | YAML addon loading and template context building |
| `cli/src/seed.rs` | `.aibox-home/` runtime config seed |
| `cli/src/doctor.rs` | Diagnostic checks |
| `cli/src/runtime_resources.rs` | cgroup/procfs runtime resource snapshots |
| `cli/src/context.rs` | Project skeleton scaffolding, gitignore, provider thin pointers |

**Rule:** Never hardcode processkit path strings, filenames, or vocabulary in production
Rust source — add constants to `processkit_vocab.rs` instead.

## Critical distinction

**We are in a dev-container building dev-containers.**

- **`.devcontainer/`** — THIS project's dev environment (Rust + Python/uv + Hugo/Docsy).
- **`images/`** — Published images for OTHER projects (pushed to GHCR).

Never confuse these two. Changes to `.devcontainer/` affect our development.
Changes to `images/` affect downstream projects.

## Documentation commands

Run the Hugo and checker commands in the gate image (`localhost/aibox-docs-build:go1.27.0`); see `docs-site/README.md` and the maintainer pages.

| Command | Purpose |
|---------|---------|
| `./scripts/maintain.sh docs-serve` | Serve the v1 preview |
| `./scripts/build-docs.sh [--candidate RECORD]` | Build the site, or an archive from a candidate record |
| `scripts/docs-matrix manifest check releases.json` | Validate the release manifest |
| `scripts/docs-matrix archive check DIR ...` / `site audit` | Check an archive or a whole published tree |
| `scripts/docs-matrix preserve check` | The preservation guard |
| `./scripts/maintain.sh docs-deploy --line LINE --version V --candidate RECORD [--dry-run]` | Publish a release (fast-forward only) |
| `./scripts/maintain.sh docs-deploy --line LINE --withdraw V` / `--unlist V` / `--migrate` | Withdraw, unlist or migrate |
| `scripts/verify-v1-19.sh` | The documentation matrix gate |
