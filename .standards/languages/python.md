# Python language guide

## Purpose and scope

Python rules for repositories that declare `python` in `standards.toml`. The
general rules are in the [language guides standard](../language-guides.md).

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](../README.md#conventions).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-PY-001** | Style sources | PEP 8, PEP 257, and *Effective Python* |
| **LNG-PY-002** | Doc comments | Google-style docstrings, checked by Ruff's `D` rules with `convention = "google"` |
| **LNG-PY-003** | Versions and packages | uv; `.python-version`, `pyproject.toml`, and `uv.lock` are committed |
| **LNG-PY-004** | Formatter | `ruff format` |
| **LNG-PY-005** | Linter | `ruff check`; starting rule set `E`, `W`, `F`, `I`, `B`, `UP`, `SIM`, `D`, `ANN`, `BLE`, `S`, `ASYNC`, `PL`, `RUF` |
| **LNG-PY-006** | Type checker | mypy with `--strict`, or Pyright in `strict` mode; one per repository |
| **LNG-PY-007** | Test runner | pytest |
| **LNG-PY-008** | Function length | Ruff `PLR0915`, starting at `max-statements = 60` |

## Verification commands

**LNG-PY-009** The local-fast gate runs:

```sh
uv run ruff format --check .
uv run ruff check .
uv run mypy --strict .   # or: uv run pyright
uv run pytest
```

## Libraries

| ID | Class | Libraries |
|---|---|---|
| **LNG-PY-010** | Use | Pydantic (validation at trust boundaries), HTTPX (HTTP clients), pytest, the standard `logging` module (logging), the official MCP SDK `mcp` (MCP servers) |
| **LNG-PY-011** | Allowed | Typer or Click (CLIs), Hypothesis (property tests), SQLAlchemy (database access), psycopg (PostgreSQL driver), structlog (structured logging) |
| **LNG-PY-012** | Avoid | `pickle` or `shelve` for data from outside the process; `requests` in new async-capable code (HTTPX covers both) |

## Rules

- **LNG-PY-013** Every function signature, public attribute, and module-level
  constant has type hints. `# type: ignore[<code>]` carries the error code and
  a reason; `Any` carries a reason comment.
- **LNG-PY-014** Data crossing a trust boundary is parsed into a validated
  model (Pydantic) at the adapter; the core works with typed objects
  (dataclasses or models), never with raw dictionaries from outside.
- **LNG-PY-015** No bare `except:` and no `except Exception` that discards
  the error; exceptions are re-raised with `raise ... from err` when wrapped
  (`ARC-027`).
- **LNG-PY-016** Async code makes no blocking calls (synchronous I/O,
  `time.sleep`, blocking subprocess calls); Ruff's `ASYNC` rules are enabled.
- **LNG-PY-017** Subprocesses are started with an argument list, never with
  `shell=True` except where `SEC-008` permits a reviewed shell command
  string; input safety follows the
  [application security standard](../application-security.md).
- **LNG-PY-018** No mutable default arguments and no import-time side
  effects beyond definitions; entry points use `if __name__ == "__main__":`
  or a `pyproject.toml` script.
- **LNG-PY-019** Paths use `pathlib.Path`; text files are opened with an
  explicit `encoding`.

## Agent briefing

> Python: PEP 8, PEP 257, *Effective Python*; Google-style docstrings. uv,
> `ruff format`, `ruff check`, mypy `--strict` or Pyright strict, pytest.
> Type hints everywhere; validate with Pydantic at trust boundaries; no bare
> `except`, wrap with `raise ... from`; no blocking calls in async code; no
> `shell=True` unless reviewed (`SEC-008`).
