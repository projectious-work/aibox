# Rust language guide

## Purpose and scope

Rust rules for repositories that declare `rust` in `standards.toml`. The
general rules are in the [language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-RS-001** | Style sources | Rust API Guidelines and the Rust Style Guide (implemented by rustfmt) |
| **LNG-RS-002** | Doc comments | rustdoc (`///` items, `//!` crates and modules); `missing_docs` denied; `cargo doc` runs with warnings denied |
| **LNG-RS-003** | Versions and packages | Cargo; `rust-toolchain.toml` pins the toolchain; `Cargo.lock` committed for binaries and libraries |
| **LNG-RS-004** | Formatter | rustfmt |
| **LNG-RS-005** | Linter | Clippy with warnings denied; restriction and pedantic lints this guide names are enabled in `[lints.clippy]` of `Cargo.toml` |
| **LNG-RS-006** | Test runner | `cargo test`; cargo-nextest allowed as the runner |
| **LNG-RS-007** | Function length | Clippy `too_many_lines` (pedantic), enabled as `too_many_lines = "deny"` in `[lints.clippy]`, starting at `too-many-lines-threshold = 100` in `clippy.toml` |

## Verification commands

**LNG-RS-008** The local-fast gate runs:

```sh
cargo fmt --all --check
cargo clippy --all-targets --all-features -- -D warnings
RUSTDOCFLAGS="-D warnings" cargo doc --no-deps
cargo test --all-features
```

## Libraries

| ID | Class | Libraries |
|---|---|---|
| **LNG-RS-009** | Use | serde, thiserror (library errors), anyhow (application errors), clap (CLIs), tracing, tokio (async runtime), rmcp (MCP servers) |
| **LNG-RS-010** | Allowed | reqwest (HTTP), proptest (property tests), sqlx (database access with checked queries) |
| **LNG-RS-011** | Avoid | `failure` (deprecated), `lazy_static` and `once_cell` in new code (use `std::sync::LazyLock` and `OnceLock`) |

## Rules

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
  rather than `#[allow]`, so a stale suppression fails the build.

## Agent briefing

> Rust: Rust API Guidelines, rustdoc with `missing_docs` denied. Pinned
> `rust-toolchain.toml`; rustfmt, Clippy `-D warnings`, `cargo test`. No
> `unwrap`/`expect` outside tests and proven invariants; `?` with context;
> thiserror in libraries, anyhow in applications. `unsafe` only with a
> `// SAFETY:` comment, otherwise `#![forbid(unsafe_code)]`.
