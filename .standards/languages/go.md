# Go language guide

## Purpose and scope

Go rules for repositories that declare `go` in `standards.toml`. The general
rules are in the [language guides standard](../language-guides.md).

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](../README.md#conventions).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-GO-001** | Style sources | *Effective Go* and Go Code Review Comments; the Google Go Style Guide where both are silent |
| **LNG-GO-002** | Doc comments | Go doc comments (go.dev/doc/comment), presence checked by the `revive` `exported` rule, with golangci-lint's default comment exclusions disabled in `.golangci.yml` |
| **LNG-GO-003** | Versions and packages | Go modules; `go` and `toolchain` lines in `go.mod`; `go.sum` committed |
| **LNG-GO-004** | Formatter | `goimports` (a superset of `gofmt`), pinned by a `tool` line in `go.mod` |
| **LNG-GO-005** | Linter | `go vet` and golangci-lint with a committed `.golangci.yml`; starting linters include `errcheck`, `staticcheck`, `revive`, `errorlint`, `gosec`, `funlen`, `cyclop`, `depguard`, `containedctx`, `noctx`, `gochecknoinits`, `nolintlint` |
| **LNG-GO-006** | Test runner | `go test` with the race detector |
| **LNG-GO-007** | Function length | golangci-lint `funlen`, starting at 100 lines and 60 statements |
| **LNG-GO-021** | Branches | golangci-lint `cyclop`, starting at `max-complexity: 10`, without test files |

## Verification commands

**LNG-GO-008** The local-fast gate runs:

```sh
test -z "$(go tool goimports -l .)"
go vet ./...
golangci-lint run
go test -race ./...
```

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-GO-018** | Time | a benchmark with `go test -bench . -cpuprofile cpu.out`, read with `go tool pprof`; for a running service `net/http/pprof` on an internal address only (`OPS-013`) |
| **LNG-GO-019** | Waiting | `-blockprofile` and `-mutexprofile`, or `go tool trace` |
| **LNG-GO-020** | Memory | `-benchmem -memprofile mem.out` |

## Libraries

`LNG-004` explains the table. A project replaces a default in `[libraries.go]` of
`standards.toml` (`LNG-016`).

| Topic | Default (**LNG-GO-009**) | Allowed (**LNG-GO-010**) |
|---|---|---|
| `command-line` | `flag` | `github.com/spf13/cobra` (subcommands) |
| `configuration` | `os.Getenv` | `github.com/caarlos0/env/v11` |
| `validation` | `encoding/json` with own constructors | – |
| `http-client` | `net/http` | – |
| `web-service` | `net/http` | – |
| `database` | `github.com/jackc/pgx/v5` (PostgreSQL) | `database/sql`, sqlc |
| `migrations` | `github.com/pressly/goose/v3` | – |
| `logging` | `log/slog` | – |
| `dates` | `time` | – |
| `mcp-server` | `github.com/modelcontextprotocol/go-sdk/mcp` | – |
| `tests` | `testing` with `github.com/google/go-cmp` | – |
| `property-tests` | `pgregory.net/rapid` | – |

| ID | Avoid |
|---|---|
| **LNG-GO-011** | `github.com/pkg/errors` (archived; use `%w`), `github.com/sirupsen/logrus` (maintenance mode; use `log/slog`) |

## Rules

- **LNG-GO-012** Every returned error is checked. An error passed up is
  wrapped with context using `fmt.Errorf("doing x: %w", err)`; callers test
  it with `errors.Is` and `errors.As`, never by string (`ARC-027`).
- **LNG-GO-013** Every blocking or I/O call takes a `context.Context` as its
  first parameter; contexts are passed, never stored in structs.
- **LNG-GO-014** Every goroutine has an owner that waits for it and a stop
  path (context cancellation or a closed channel); `errgroup` is the default.
  No goroutine outlives the function or component that started it.
- **LNG-GO-015** `panic` is used only for programming errors, never for
  expected failures, and never crosses a package API.
- **LNG-GO-016** Interfaces are defined where they are used (the core's
  ports), not next to their implementations.
- **LNG-GO-017** `init` functions and package-level mutable state are not
  used outside the composition root.
- **LNG-GO-022** A library that this guide or the project avoids altogether SHOULD be
  banned with `depguard`, so that the linter reports the import. A place that still needs
  it carries a suppression with a reason (`LNG-012`):

  ```yaml
  depguard:
    rules:
      avoided:
        deny:
          - { pkg: github.com/pkg/errors, desc: "LNG-GO-011: use %w" }
          - { pkg: github.com/sirupsen/logrus, desc: "LNG-GO-011: use log/slog" }
  ```

- **LNG-GO-023** Linters SHOULD check what they can of the rules above: `containedctx` and
  `noctx` a context in a struct and a call without one (`LNG-GO-013`), `gochecknoinits`
  the `init` functions (`LNG-GO-017`), and `nolintlint` with `require-explanation` and
  `require-specific` the suppressions (`LNG-012`). Package-level state stays with the
  review, because `gochecknoglobals` also reports tables and flags that nobody changes.

## Agent briefing

> Go: *Effective Go*, Go Code Review Comments, Go doc comments. `goimports`,
> `go vet`, golangci-lint, `go test -race`. Check every error; wrap with
> `%w` and context; compare with `errors.Is`/`As`. `context.Context` first on
> every blocking call; every goroutine has an owner and a stop path; no
> `panic` for expected failures. Ban avoided libraries with `depguard`.
