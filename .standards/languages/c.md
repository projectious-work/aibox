# C language guide

## Purpose and scope

C rules for repositories that declare `c` in `standards.toml`. The general
rules are in the [language guides standard](../language-guides.md).
C17 is the default because GCC, Clang, and MSVC implement it completely; C23
support is still uneven across compilers and platform toolchains.

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-C-001** | Language version | ISO C17 (ISO/IEC 9899:2018), compiled with `-std=c17 -pedantic-errors`; C23 only when every target compiler supports the features used |
| **LNG-C-002** | Rule source | SEI CERT C Coding Standard |
| **LNG-C-003** | Doc comments | Doxygen (`/** ... */`) on every declaration in a public header; Doxygen runs with `WARN_IF_UNDOCUMENTED` and `WARN_AS_ERROR` |
| **LNG-C-004** | Build | CMake with a committed toolchain and presets file; Meson allowed |
| **LNG-C-005** | Formatter | clang-format with a committed `.clang-format` |
| **LNG-C-006** | Linter | clang-tidy with a committed `.clang-tidy`; starting checks `bugprone-*`, `cert-*`, `clang-analyzer-*`, `misc-*`, `readability-function-size`, `readability-function-cognitive-complexity`, without `clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling`, which reports every `fprintf` and `memcpy` |
| **LNG-C-007** | Test runner | CTest; test builds run under AddressSanitizer and UndefinedBehaviorSanitizer |
| **LNG-C-008** | Function length | clang-tidy `readability-function-size`, starting at `LineThreshold: 100` |
| **LNG-C-026** | Nesting and branches | clang-tidy `readability-function-cognitive-complexity`, starting at `Threshold: 25` with `IgnoreMacros: true` |

## Verification commands

**LNG-C-009** The local-fast gate runs the formatter check, the build with
warnings as errors, clang-tidy, the sanitizer test build, and Doxygen:

```sh
git ls-files -z -co --exclude-standard '*.c' '*.h' | xargs -0 clang-format --dry-run --Werror
cmake --preset asan-ubsan && cmake --build --preset asan-ubsan
git ls-files -z -co --exclude-standard '*.c' | xargs -0 clang-tidy -p build/asan-ubsan --quiet
ctest --preset asan-ubsan
doxygen Doxyfile
```

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-C-020** | Time | perf on Linux: `perf record --call-graph dwarf` and `perf report`; samply on macOS and Windows, on an optimized build with `-g` and without sanitizers |
| **LNG-C-021** | Exact counts | Callgrind of Valgrind; it counts instructions, not time |
| **LNG-C-022** | Memory | DHAT of Valgrind |

## Libraries

| ID | Class | Libraries |
|---|---|---|
| **LNG-C-010** | Use | The C standard library; POSIX where the targets are POSIX systems |
| **LNG-C-011** | Allowed | cmocka (unit tests), libraries from the platform package manager after supply-chain review |
| **LNG-C-012** | Avoid | Self-written cryptography, parsers for standard formats where a maintained library exists |

## Rules

- **LNG-C-013** Builds use `-Wall -Wextra -Wpedantic -Wconversion -Wshadow
  -Wformat=2 -Werror` or the equivalent for the compiler; warnings are never
  disabled globally.
- **LNG-C-014** Sanitizer builds use `-fsanitize=address,undefined
  -fno-omit-frame-pointer`; a sanitizer report fails the test run.
- **LNG-C-015** Unsafe functions are banned: `gets`, `strcpy`, `strcat`,
  `sprintf`, `vsprintf`, `strtok`, `atoi`, `atol`, and unbounded `scanf`
  conversions. Enforced by clang-tidy `bugprone-unsafe-functions` and a
  `#pragma GCC poison` header included after the system headers. The check
  is configured with `bugprone-unsafe-functions.CustomFunctions` (clang-tidy
  19 or newer) listing these functions, since its defaults cover only `gets`
  and the Annex K set. Bounded alternatives (`snprintf`, `strtol`
  with error checks) are used instead.
- **LNG-C-016** Every return value that reports an error is checked (CERT
  ERR33-C); errors propagate as return codes with the failing operation's
  context (`ARC-027`).
- **LNG-C-017** Every allocation has one documented owner and one release
  path; a pointer parameter's documentation states whether ownership moves.
- **LNG-C-018** Size and index arithmetic uses `size_t` and checks for
  overflow before allocation or indexing.
- **LNG-C-019** Debug code is guarded by a macro that is undefined in release
  builds (`ARC-042`); `assert` is for invariants only, never for input
  validation.

## Assembly

- **LNG-C-023** Assembly SHOULD be written only where a measurement shows that compiler
  output and intrinsics are not enough, or where the hardware offers no other way. The
  reason stands next to the code.
- **LNG-C-024** Assembly SHOULD be in files of its own (`.S`) behind a function declared in
  a header, not inline, and SHOULD follow the calling convention of the platform. Inline
  assembly names every register and memory it changes.
- **LNG-C-025** Each routine SHOULD have a version in C with the same behavior. The
  tests run both on the same input, and the build picks the version for other processors.

## Agent briefing

> C: ISO C17 with `-pedantic-errors`; SEI CERT C rules; Doxygen on public
> headers with warnings as errors. clang-format, clang-tidy, strict warnings
> as errors, CTest under ASan and UBSan. Banned: `gets`, `strcpy`, `strcat`,
> `sprintf`, `strtok`, `atoi`, unbounded `scanf`. Check every error return;
> one owner per allocation; check size arithmetic for overflow. Assembly only
> with a measured reason, in its own file, tested against a C version.
