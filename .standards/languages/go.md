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
| **LNG-GO-004** | Formatter | `goimports` (a superset of `gofmt`) |
| **LNG-GO-005** | Linter | `go vet` and golangci-lint with a committed `.golangci.yml`; starting linters include `errcheck`, `staticcheck`, `revive`, `errorlint`, `gosec`, `funlen` |
| **LNG-GO-006** | Test runner | `go test` with the race detector |
| **LNG-GO-007** | Function length | golangci-lint `funlen`, starting at 100 lines and 60 statements |

## Verification commands

**LNG-GO-008** The local-fast gate runs:

```sh
test -z "$(goimports -l .)"
go vet ./...
golangci-lint run
go test -race ./...
```

## Libraries

| ID | Class | Libraries |
|---|---|---|
| **LNG-GO-009** | Use | Standard library first (`net/http`, `log/slog`, `encoding/json`, `database/sql`, `testing`); `golang.org/x/sync/errgroup`; `github.com/google/go-cmp`; `github.com/modelcontextprotocol/go-sdk/mcp` (MCP servers) |
| **LNG-GO-010** | Allowed | `github.com/spf13/cobra` (CLIs with subcommands), `github.com/jackc/pgx/v5` (PostgreSQL driver, directly or through `database/sql`) |
| **LNG-GO-011** | Avoid | `github.com/pkg/errors` (archived; use `%w`), `github.com/sirupsen/logrus` (maintenance mode; use `log/slog`) |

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

## Agent briefing

> Go: *Effective Go*, Go Code Review Comments, Go doc comments. `goimports`,
> `go vet`, golangci-lint, `go test -race`. Check every error; wrap with
> `%w` and context; compare with `errors.Is`/`As`. `context.Context` first on
> every blocking call; every goroutine has an owner and a stop path; no
> `panic` for expected failures.
