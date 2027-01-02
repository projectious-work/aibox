# Shell language guide

## Purpose and scope

Shell rules for repositories that declare `shell` in `standards.toml`. The
general rules are in the [language guides standard](../language-guides.md).
Shell is for short glue scripts; it is the wrong language for logic.

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-SH-001** | Style source | Google Shell Style Guide |
| **LNG-SH-002** | Interpreter | Bash, started with `#!/usr/bin/env bash`; POSIX `sh` only where Bash is unavailable on the target, and then `LNG-SH-012` and `LNG-SH-013` do not apply |
| **LNG-SH-003** | Doc comments | A file header comment (purpose, usage) and a comment on every non-trivial function (globals, arguments, outputs, returns), as in the Google guide |
| **LNG-SH-004** | Formatter | shfmt (`-i 2 -ci`) |
| **LNG-SH-005** | Linter | ShellCheck with no global exclusions; `.shellcheckrc` enables the optional checks of `LNG-SH-017` |
| **LNG-SH-006** | Test runner | bats-core, for scripts that carry logic worth testing |

## Verification commands

**LNG-SH-007** The local-fast gate runs:

```sh
shfmt -i 2 -ci -d $(git ls-files '*.sh')
shellcheck $(git ls-files '*.sh')
bats test/   # where tests exist
```

## Libraries

| ID | Class | Tools |
|---|---|---|
| **LNG-SH-008** | Use | POSIX utilities and GNU coreutils; `jq` for JSON |
| **LNG-SH-009** | Avoid | Parsing `ls` output, `eval`, `which` (use `command -v`) |

## Rules

- **LNG-SH-010** Scripts start with `set -euo pipefail` after the shebang.
- **LNG-SH-011** Every variable and command substitution is quoted
  (`"$var"`, `"$(cmd)"`) unless word splitting is explicitly intended and
  commented.
- **LNG-SH-012** Argument lists are built in arrays and expanded as
  `"${args[@]}"`, never assembled in strings.
- **LNG-SH-013** Tests use `[[ ... ]]`; command substitution uses `$(...)`;
  function variables are `local`.
- **LNG-SH-014** Temporary files come from `mktemp` and are removed by a
  `trap ... EXIT` handler.
- **LNG-SH-015** A script that grows beyond about 100 lines, needs data
  structures beyond flat arrays, or has non-trivial control flow is rewritten
  in a real language the repository already uses.
- **LNG-SH-016** A script that takes options supports `-h` and `--help`
  (`ARC-037`).
- **LNG-SH-017** `.shellcheckrc` SHOULD enable three optional checks, which report what
  `LNG-SH-009`, `LNG-SH-011`, and `LNG-SH-013` rule out:

  ```sh
  enable=deprecate-which
  enable=quote-safe-variables
  enable=require-double-brackets
  ```

## Agent briefing

> Shell: Google Shell Style Guide; Bash with `set -euo pipefail`; header and
> function comments. shfmt and ShellCheck clean; bats-core for tested logic.
> Quote every expansion; build arguments in arrays; `[[ ]]`, `$(...)`,
> `local`; `mktemp` with an `EXIT` trap; no `eval`. Beyond about 100 lines,
> use a real language.
