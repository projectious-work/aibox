# SQL language guide

## Purpose and scope

SQL rules for repositories that declare `sql` in `standards.toml`: schema
definitions, migrations, and queries kept in `.sql` files or embedded in
code. The general rules are in the
[language guides standard](../language-guides.md). Migration procedure and
rollout follow the [operations and deployment standard](../operations-and-deployment.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-SQL-001** | Style source | No single recognized SQL style guide exists; the company deviates by using the SQLFluff rules for the repository's dialect, set in a committed `.sqlfluff`, as the style source |
| **LNG-SQL-002** | Doc comments | `--` comments for files and statements; `COMMENT ON` for tables and columns where the engine supports it |
| **LNG-SQL-003** | Formatter | `sqlfluff format` |
| **LNG-SQL-004** | Linter | `sqlfluff lint` |
| **LNG-SQL-015** | Migration check | For PostgreSQL squawk; it reports migrations that block the table or fail when they run again |
| **LNG-SQL-005** | Test runner | The host language's test runner against the same database engine and major version as production, started in a disposable container |

## Verification commands

**LNG-SQL-006** The local-fast gate runs:

```sh
sqlfluff lint .
squawk migrations/*.sql   # PostgreSQL
```

Query and migration tests run with the host language's test command.

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-SQL-014** | Time | the plan of the engine with measured values, in PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)`, on a copy with realistic row counts |

`ANALYZE` runs the statement. A statement that writes runs in a transaction that is rolled
back.

## Libraries

**LNG-SQL-007** Database drivers, query builders, and ORMs are chosen in the
host language's guide; whichever is used binds parameters through the driver.

## Rules

- **LNG-SQL-008** Queries are parameterized; values are never concatenated or
  interpolated into SQL text. Identifiers that must vary come from an
  allowlist in code. Input safety follows the
  [application security standard](../application-security.md).
- **LNG-SQL-009** `SELECT` and `INSERT` name their columns explicitly; no
  `SELECT *` in committed code (SQLFluff `AM04`).
- **LNG-SQL-010** Joins use explicit `JOIN ... ON` syntax.
- **LNG-SQL-011** Identifiers are `snake_case` and use the domain's
  Ubiquitous Language (`ARC-011`); constraints and indexes have explicit names.
- **LNG-SQL-012** Every schema change is a versioned migration in the
  repository; schemas are never changed by hand in a shared environment.
- **LNG-SQL-013** Statements that must succeed or fail together run in one
  explicit transaction.
- **LNG-SQL-016** A column for a point in time SHOULD store its zone or a fixed one, in
  PostgreSQL `timestamptz`; squawk's `prefer-timestamp-tz` reports the others.
- **LNG-SQL-017** A migration for a table that is in use SHOULD take only short locks:
  `CREATE INDEX CONCURRENTLY`, constraints first as `NOT VALID`, and a `lock_timeout`. A
  finding of squawk that does not apply, for example because the table is new, carries
  `-- squawk-ignore <rule>`; the reason stands in a comment above it, because squawk
  reads the rest of the line as names of rules.

## Agent briefing

> SQL: SQLFluff lint and format with the dialect in `.sqlfluff`; `COMMENT ON`
> for tables and columns. Parameterized queries only; no `SELECT *`; explicit
> `JOIN`; named constraints. Every schema change is a versioned migration per
> `operations-and-deployment.md`; tests run against the production engine
> version in a disposable container. PostgreSQL: squawk checks migrations;
> `timestamptz` for points in time.
