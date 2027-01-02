# Rust language guide

## Purpose and scope

Rust rules for repositories that declare `rust` in `standards.toml`. The
general rules are in the [language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-RS-001** | Style sources | Rust API Guidelines and the Rust Style Guide (implemented by rustfmt) |
| **LNG-RS-002** | Doc comments | rustdoc (`///` items, `//!` crates and modules); `missing_docs` denied; `cargo doc` runs with warnings denied |
| **LNG-RS-003** | Versions and packages | Cargo; `rust-toolchain.toml` pins the toolchain; `Cargo.lock` committed for binaries and libraries; `global-min-publish-age = "7 days"` under `[registry]` in `.cargo/config.toml` (`SSC-031`, Cargo 1.100 or newer) |
| **LNG-RS-004** | Formatter | rustfmt |
| **LNG-RS-005** | Linter | Clippy with warnings denied; restriction and pedantic lints this guide names are enabled in `[lints.clippy]` of `Cargo.toml` |
| **LNG-RS-006** | Test runner | `cargo test`; cargo-nextest allowed as the runner |
| **LNG-RS-007** | Function length | Clippy `too_many_lines` (pedantic), enabled as `too_many_lines = "deny"` in `[lints.clippy]`, starting at `too-many-lines-threshold = 100` in `clippy.toml` |
| **LNG-RS-021** | Nesting | Clippy `excessive_nesting`, starting at `excessive-nesting-threshold = 6` in `clippy.toml`; the blocks of `impl` and `fn` count too. Not `cognitive_complexity`, which by its own documentation does not measure how hard code is to read |

## Verification commands

**LNG-RS-008** The local-fast gate runs:

```sh
cargo fmt --all --check
cargo clippy --all-targets --all-features -- -D warnings
RUSTDOCFLAGS="-D warnings" cargo doc --no-deps
cargo test --all-features
```

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-RS-017** | Time | perf on Linux: `perf record --call-graph dwarf` and `perf report`; samply on macOS and Windows. The profile `profiling` in `Cargo.toml` inherits `release` and sets `debug = true` |
| **LNG-RS-018** | Benchmark | criterion |
| **LNG-RS-019** | Memory | DHAT of Valgrind |

## Libraries

`LNG-004` explains the table. A project replaces a default in `[libraries.rust]` of
`standards.toml` (`LNG-016`).

| Topic | Default (**LNG-RS-009**) | Allowed (**LNG-RS-010**) |
|---|---|---|
| `command-line` | clap | – |
| `configuration` | serde with toml | config |
| `validation` | serde with own constructors | garde |
| `http-client` | reqwest | ureq |
| `web-service` | axum | – |
| `database` | sqlx (checked queries) | rusqlite |
| `migrations` | sqlx | – |
| `logging` | tracing | – |
| `dates` | jiff | chrono |
| `mcp-server` | rmcp | – |
| `tests` | `cargo test` | insta |
| `property-tests` | proptest | – |

| ID | Avoid |
|---|---|
| **LNG-RS-011** | `failure` (deprecated), `lazy_static` and `once_cell` in new code (use `std::sync::LazyLock` and `OnceLock`) |

## Rules

- **LNG-RS-020** Beyond the topics of the table, thiserror is the default for errors of
  libraries, anyhow for errors of applications, and tokio for async code.
- **LNG-RS-012** No `unwrap` or `expect` outside tests and proven
  invariants: Clippy `unwrap_used` and `expect_used` are denied in
  `[lints.clippy]`, and `clippy.toml` sets `allow-unwrap-in-tests = true` and
  `allow-expect-in-tests = true`; a proven
  invariant uses `expect` with the invariant as its message and
  `#[expect(clippy::expect_used, reason = "...")]`.
- **LNG-RS-013** Errors propagate with `?`; applications add context
  (`anyhow::Context`), libraries return typed errors (`thiserror`) and never
  `anyhow::Error` in their public API (`ARC-027`).
- **LNG-RS-014** Crates that do not need `unsafe` declare
  `#![forbid(unsafe_code)]`. Every `unsafe` block has a `// SAFETY:` comment
  stating why its invariants hold; Clippy `undocumented_unsafe_blocks` is
  denied.
- **LNG-RS-015** Library code does not panic on input it can reject; it
  returns an error.
- **LNG-RS-016** Lint suppressions use `#[expect(..., reason = "...")]`
  rather than `#[allow]`, so a stale suppression fails the build. Clippy
  `allow_attributes` and `allow_attributes_without_reason` are denied.
- **LNG-RS-022** A library that this guide or the project avoids altogether SHOULD be
  banned in `clippy.toml`, so that Clippy reports its use. `allow-invalid` keeps the entry
  valid while no crate brings the library in:

  ```toml
  disallowed-macros = [
    { path = "lazy_static::lazy_static", reason = "LNG-RS-011: use LazyLock", allow-invalid = true },
  ]
  disallowed-types = [
    { path = "once_cell::sync::Lazy", reason = "LNG-RS-011: use LazyLock", allow-invalid = true },
    { path = "once_cell::sync::OnceCell", reason = "LNG-RS-011: use OnceLock", allow-invalid = true },
  ]
  ```

## Agent briefing

> Rust: Rust API Guidelines, rustdoc with `missing_docs` denied. Pinned
> `rust-toolchain.toml`; rustfmt, Clippy `-D warnings`, `cargo test`. No
> `unwrap`/`expect` outside tests and proven invariants; `?` with context;
> thiserror in libraries, anyhow in applications. `unsafe` only with a
> `// SAFETY:` comment, otherwise `#![forbid(unsafe_code)]`. Suppress with
> `#[expect]` and a reason; ban avoided libraries in `clippy.toml`.
