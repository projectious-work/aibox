# Zig language guide

## Purpose and scope

Zig rules for repositories that declare `zig` in `standards.toml`. The
general rules are in the [language guides standard](../language-guides.md).
Zig is a pre-1.0 language: the language and standard library change between
releases, so the pinned compiler version is part of the code.

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-ZIG-001** | Style sources | The style guide in the official Zig language reference for the pinned version |
| **LNG-ZIG-002** | Doc comments | `///` for declarations and `//!` for files; no tool checks presence, so review does |
| **LNG-ZIG-003** | Versions and packages | One exact compiler version, pinned in a committed version file that the environment's installer reads (for example `mise.toml` or `.zig-version`); `minimum_zig_version` in `build.zig.zon` equals it; dependencies in `build.zig.zon` with content hashes |
| **LNG-ZIG-004** | Formatter | `zig fmt` |
| **LNG-ZIG-005** | Linter | None beyond the compiler, which rejects unused locals and parameters; `zig fmt --check`, a search for swallowed errors, and the build are the static checks. No linter for Zig is established yet; the review looks at nesting and branches |
| **LNG-ZIG-006** | Test runner | `zig build test`, using `std.testing.allocator` |

## Verification commands

**LNG-ZIG-007** The local-fast gate runs:

```sh
zig fmt --check .
if git grep -nE 'catch (\|_\| )?\{\}' -- '*.zig'; then exit 1; fi   # LNG-ZIG-014
zig build
zig build test
```

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-ZIG-016** | Time | perf on Linux: `perf record --call-graph dwarf` and `perf report`; samply on macOS and Windows, on a `ReleaseSafe` build |
| **LNG-ZIG-017** | Exact counts | Callgrind of Valgrind, on a build with `-mcpu=baseline` |

A build for the own processor can contain instructions that Valgrind does not know; the
program then stops at once.

## Libraries

| ID | Class | Libraries |
|---|---|---|
| **LNG-ZIG-008** | Use | The standard library of the pinned version |
| **LNG-ZIG-009** | Allowed | Packages fetched through `build.zig.zon` with a content hash, after supply-chain review |
| **LNG-ZIG-010** | Avoid | Vendored copies of packages without a recorded source and hash |

## Rules

- **LNG-ZIG-011** Upgrading the compiler is a dedicated change that updates
  the pinned version everywhere and fixes all resulting breakage in the same
  change.
- **LNG-ZIG-012** Allocation is explicit: a function that allocates takes a
  `std.mem.Allocator` parameter. No global or hidden allocator outside the
  composition root.
- **LNG-ZIG-013** Cleanup follows acquisition immediately with `defer` or
  `errdefer`; tests use `std.testing.allocator` so leaks fail the test.
- **LNG-ZIG-014** Errors are returned with `try` or handled explicitly;
  `catch {}` is not used, and `catch unreachable` only for a proven invariant
  with a comment stating it (`ARC-027`).
- **LNG-ZIG-015** Release builds use `ReleaseSafe` unless the specification
  states a performance requirement that needs `ReleaseFast`.

## Agent briefing

> Zig: official style guide of the pinned version; `///` doc comments. One
> exact compiler version, upgraded in a dedicated change. `zig fmt`,
> `zig build test` with `std.testing.allocator`. Explicit allocator
> parameters; `defer`/`errdefer` right after acquisition; no `catch {}`;
> `ReleaseSafe` by default.
