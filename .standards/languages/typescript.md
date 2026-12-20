# TypeScript and JavaScript language guide

## Purpose and scope

TypeScript and JavaScript rules for repositories that declare `typescript`
in `standards.toml`. The general rules are in the
[language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-TS-001** | Style sources | Effective TypeScript (Vanderkam) and the typescript-eslint `strictTypeChecked` and `stylisticTypeChecked` configurations |
| **LNG-TS-002** | Doc comments | TSDoc (`/** ... */`), presence checked by `eslint-plugin-jsdoc` on exported declarations |
| **LNG-TS-003** | Versions and packages | Node.js version in `.nvmrc` or `engines`; pnpm, recorded in `packageManager`; `pnpm-lock.yaml` committed |
| **LNG-TS-004** | Formatter | Prettier |
| **LNG-TS-005** | Linter | ESLint with typescript-eslint |
| **LNG-TS-006** | Type checker | `tsc --noEmit` |
| **LNG-TS-007** | Test runner | Vitest; Playwright for browser end-to-end tests |
| **LNG-TS-008** | Function length | ESLint `max-lines-per-function`, starting at 100 lines without blank lines and comments |

## Verification commands

**LNG-TS-009** The local-fast gate runs:

```sh
pnpm exec prettier --check .
pnpm exec eslint .
pnpm exec tsc --noEmit
pnpm exec vitest run
```

## Libraries

| ID | Class | Libraries |
|---|---|---|
| **LNG-TS-010** | Use | Zod (validation at trust boundaries), Vitest, the built-in `fetch` (HTTP clients), pino (logging), `@modelcontextprotocol/server` (MCP servers) |
| **LNG-TS-011** | Allowed | React (UI), Playwright (browser tests), date-fns (dates), commander (CLIs), Kysely (typed SQL query builder) with `pg` or postgres.js (PostgreSQL drivers) |
| **LNG-TS-012** | Avoid | Moment.js (in maintenance mode), `request` (deprecated) |

## Rules

- **LNG-TS-013** `tsconfig.json` enables `strict`, `noUncheckedIndexedAccess`,
  `exactOptionalPropertyTypes`, `noImplicitOverride`,
  `noFallthroughCasesInSwitch`, and `verbatimModuleSyntax`.
- **LNG-TS-014** No `any`: `@typescript-eslint/no-explicit-any` is an error;
  unknown data is typed `unknown` and narrowed.
- **LNG-TS-015** No floating promises: `@typescript-eslint/no-floating-promises`
  and `@typescript-eslint/no-misused-promises` are errors; every promise is awaited, returned,
  or handled.
- **LNG-TS-016** Data crossing a trust boundary (HTTP bodies, files,
  environment, messages) is parsed with a Zod schema at the adapter; type
  assertions (`as`) never stand in for validation.
- **LNG-TS-017** No `enum`: use a union of string literals or an `as const`
  object; enforced with `no-restricted-syntax` on `TSEnumDeclaration`.
- **LNG-TS-018** No default exports; enforced with `import/no-default-export`
  except where a framework requires one.
- **LNG-TS-019** New code is TypeScript. JavaScript files are limited to
  configuration a tool requires and are type-checked with `checkJs`.
- **LNG-TS-020** Errors thrown are `Error` instances; a wrapping error passes
  the original as `cause` (`ARC-027`).

## Agent briefing

> TypeScript: Effective TypeScript, typescript-eslint strict configs, TSDoc.
> pnpm, Prettier, ESLint, `tsc --noEmit`, Vitest. Strict compiler options; no
> `any`, no floating promises, no `enum`, no default exports. Validate with
> Zod at trust boundaries; `as` is not validation. New code is TypeScript.
