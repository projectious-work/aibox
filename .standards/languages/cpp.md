# C++ language guide

## Purpose and scope

C++ rules for repositories that declare `cpp` in `standards.toml`. The general rules are
in the [language guides standard](../language-guides.md). C++20 is the default because
GCC, Clang, and MSVC implement nearly all of it; support for C++23 still differs.

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-CPP-001** | Language version | ISO C++20, compiled without compiler extensions and with `-pedantic-errors`; C++23 only when every target compiler supports the features used |
| **LNG-CPP-002** | Rule source | C++ Core Guidelines |
| **LNG-CPP-003** | Doc comments | Doxygen (`///` or `/** ... */`) on every declaration in a public header; Doxygen runs with `WARN_IF_UNDOCUMENTED` and `WARN_AS_ERROR` |
| **LNG-CPP-004** | Build and packages | CMake with a committed presets file; libraries pinned by content hash with `FetchContent`, or with vcpkg or Conan and a committed lockfile |
| **LNG-CPP-005** | Formatter | clang-format with a committed `.clang-format` |
| **LNG-CPP-006** | Linter | clang-tidy with a committed `.clang-tidy`; starting checks `bugprone-*`, `cert-*`, `clang-analyzer-*`, `concurrency-*`, `cppcoreguidelines-*`, `misc-*`, `modernize-*`, `performance-*`, `readability-function-size`, `readability-function-cognitive-complexity` |
| **LNG-CPP-007** | Test runner | GoogleTest, started by CTest; test builds run under AddressSanitizer and UndefinedBehaviorSanitizer, code with threads also under ThreadSanitizer |
| **LNG-CPP-008** | Function length | clang-tidy `readability-function-size`, starting at `LineThreshold: 100` |
| **LNG-CPP-024** | Nesting and branches | clang-tidy `readability-function-cognitive-complexity`, starting at `Threshold: 25` with `IgnoreMacros: true` |

## Verification commands

**LNG-CPP-009** The local-fast gate runs the formatter check, the build with warnings as
errors, clang-tidy, the sanitizer test build, and Doxygen:

```sh
git ls-files -z -co --exclude-standard '*.cpp' '*.hpp' '*.h' | xargs -0 clang-format --dry-run --Werror
cmake --preset asan-ubsan && cmake --build --preset asan-ubsan
git ls-files -z -co --exclude-standard '*.cpp' | xargs -0 clang-tidy -p build/asan-ubsan --quiet
ctest --preset asan-ubsan
doxygen Doxyfile
```

## Profiling

The tools are those of the [C guide](c.md#profiling) (`LNG-C-020` to `LNG-C-022`).

## Libraries

`LNG-004` explains the table. A project replaces a default in `[libraries.cpp]` of
`standards.toml` (`LNG-016`).

| Topic | Default (**LNG-CPP-010**) | Allowed (**LNG-CPP-011**) |
|---|---|---|
| `command-line` | CLI11 | – |
| `configuration` | toml++ | – |
| `validation` | nlohmann/json with own constructors | – |
| `http-client` | libcurl | – |
| `database` | libpqxx (PostgreSQL) | SQLite |
| `logging` | spdlog | – |
| `dates` | `std::chrono` | – |
| `optimization` | OR-Tools | – |
| `tests` | GoogleTest | Catch2 |

| ID | Avoid |
|---|---|
| **LNG-CPP-012** | Self-written cryptography; parsers for standard formats where a maintained library exists; a Boost library where the standard library has the same |

## Rules

- **LNG-CPP-013** Builds SHOULD use `-Wall -Wextra -Wpedantic -Wconversion -Wshadow
  -Wnon-virtual-dtor -Wold-style-cast -Woverloaded-virtual -Wformat=2 -Werror` or the
  equivalent of the compiler. Headers of libraries count as system headers; no warning is
  switched off for the whole project.
- **LNG-CPP-014** Every build, also the release, SHOULD keep the checks of the standard
  library: `_GLIBCXX_ASSERTIONS` for libstdc++ and
  `_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST` for libc++.
- **LNG-CPP-015** Every resource SHOULD belong to an object that releases it (Core
  Guidelines R.1). `new`, `delete`, and `malloc` do not stand in application code;
  `std::unique_ptr` is the default, `std::shared_ptr` only for shared ownership.
- **LNG-CPP-016** A raw pointer or reference SHOULD never own. A `std::string_view`,
  `std::span`, or iterator SHOULD NOT outlive its source: it is a parameter, not a member
  and not a result that points into a local object.
- **LNG-CPP-017** Errors SHOULD be exceptions derived from `std::exception`, thrown by
  value and caught by `const` reference, with the failing operation in the text
  (`ARC-027`). Destructors, `swap`, and move operations do not throw. A project without
  exceptions returns a type that `[[nodiscard]]` marks.
- **LNG-CPP-018** Data from outside SHOULD become a type that cannot hold an invalid value
  at the adapter. `reinterpret_cast` and C casts do not stand in for validation.
- **LNG-CPP-019** A thread SHOULD be a `std::jthread` or belong to a pool that joins it. A
  lock is a `std::scoped_lock` or `std::unique_lock`, never a call of `lock()`.
- **LNG-CPP-020** The unsafe functions of `LNG-C-015` SHOULD NOT be used. clang-tidy
  reports them with the same setting `bugprone-unsafe-functions.CustomFunctions`.

## Assembly

- **LNG-CPP-021** Assembly SHOULD be written only where a measurement shows that compiler
  output and intrinsics are not enough, or where the hardware offers no other way. The
  reason stands next to the code.
- **LNG-CPP-022** Assembly SHOULD be in files of its own (`.S`) behind a function declared in
  a header, not inline, and SHOULD follow the calling convention of the platform. Inline
  assembly names every register and memory it changes.
- **LNG-CPP-023** Each routine SHOULD have a version in C++ with the same behavior. The
  tests run both on the same input, and the build picks the version for other processors.

## Agent briefing

> C++: ISO C++20 without extensions; C++ Core Guidelines; Doxygen on public headers.
> clang-format, clang-tidy, strict warnings as errors, GoogleTest with CTest under ASan
> and UBSan. Every resource has an owning object, no `new` or `delete`; views do not
> outlive their source; validate at the adapter, no `reinterpret_cast`; checks of the
> standard library stay on in the release. Assembly only with a measured reason, in its
> own file, tested against a C++ version.
