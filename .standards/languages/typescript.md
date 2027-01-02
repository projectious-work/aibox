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
| **LNG-TS-003** | Versions and packages | Node.js version in `.nvmrc` or `engines`, 22.18 or newer to run TypeScript without a build; pnpm, recorded in `packageManager`; `pnpm-lock.yaml` committed |
| **LNG-TS-004** | Formatter | Prettier |
| **LNG-TS-005** | Linter | ESLint with typescript-eslint; `eslint-plugin-import-x` for the rules on imports and exports |
| **LNG-TS-006** | Type checker | `tsc --noEmit` of TypeScript 7 (`LNG-TS-023`) |
| **LNG-TS-007** | Test runner | Vitest; Playwright for browser end-to-end tests |
| **LNG-TS-008** | Function length | ESLint `max-lines-per-function`, starting at 100 lines without blank lines and comments |
| **LNG-TS-024** | Branches | ESLint `complexity`, starting at 15; it also counts `&&`, `??`, and `?.` |

## Verification commands

**LNG-TS-009** The local-fast gate runs:

```sh
pnpm exec prettier --check .
pnpm exec eslint .
pnpm exec tsc --noEmit
pnpm exec vitest run
```

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-TS-021** | Time | Node.js: `node --cpu-prof app.js`; browser: the Performance panel of the developer tools |
| **LNG-TS-022** | Memory | Node.js: `node --heap-prof app.js`; browser: the Memory panel |

The profile opens in the developer tools of Chromium. Waiting appears there as `(idle)`. V8
merges small functions into their caller, so the line counts more than the function name.

## Libraries

`LNG-004` explains the table. A project replaces a default in `[libraries.typescript]` of
`standards.toml` (`LNG-016`).

| Topic | Default (**LNG-TS-010**) | Allowed (**LNG-TS-011**) |
|---|---|---|
| `command-line` | `parseArgs` of `node:util` | commander |
| `configuration` | Zod over `process.env` | – |
| `validation` | Zod | Valibot |
| `http-client` | the built-in `fetch` | – |
| `web-service` | Fastify | Hono |
| `database` | Kysely (typed SQL query builder) with `pg` | postgres.js |
| `migrations` | Kysely | – |
| `logging` | pino | – |
| `dates` | date-fns | temporal-polyfill |
| `ui` | React | – |
| `mcp-server` | `@modelcontextprotocol/server` | – |
| `tests` | Vitest | Playwright (browser tests) |
| `property-tests` | fast-check | – |

| ID | Avoid |
|---|---|
| **LNG-TS-012** | Moment.js (in maintenance mode), `request` (deprecated) |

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
- **LNG-TS-018** No default exports; enforced with `import-x/no-default-export`
  except where a framework requires one.
- **LNG-TS-019** New code is TypeScript. JavaScript files are limited to
  configuration a tool requires and are type-checked with `checkJs`.
- **LNG-TS-020** Errors thrown are `Error` instances; a wrapping error passes
  the original as `cause` (`ARC-027`).
- **LNG-TS-023** As long as typescript-eslint refuses TypeScript 7, `package.json` SHOULD
  hold both versions: `tsc` comes from version 7, and the linter finds version 6 under the
  name `typescript`. This is the
  [arrangement of Microsoft](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/):

  ```json
  "@typescript/native": "npm:typescript@^7.0.2",
  "typescript": "npm:@typescript/typescript6@^6.0.2"
  ```
- **LNG-TS-025** A library that this guide or the project avoids altogether SHOULD be
  banned with ESLint's `no-restricted-imports`, so that the linter reports the import. A
  place that still needs it carries a suppression with a reason (`LNG-012`):

  ```js
  "no-restricted-imports": ["error", { paths: [
    { name: "moment", message: "LNG-TS-012: use date-fns" },
    { name: "request", message: "LNG-TS-012: use fetch" },
  ] }],
  ```

- **LNG-TS-026** A point in time SHOULD NOT depend on the time zone of the machine:
  `new Date(2026, 0, 5)` does, `new Date("2026-01-05T00:00:00Z")` and `Date.UTC` do not.
  `no-restricted-syntax` on `NewExpression[callee.name='Date'][arguments.length>1]` reports
  the first form. No rule finds a text without a zone, so the schema at the adapter asks
  for one (`z.iso.datetime()`).
- **LNG-TS-027** `linterOptions.reportUnusedDisableDirectives` SHOULD be `"error"`, so that a
  suppression that is no longer needed fails the gate.

## Agent briefing

> TypeScript: Effective TypeScript, typescript-eslint strict configs, TSDoc.
> pnpm, Prettier, ESLint, `tsc --noEmit`, Vitest. Strict compiler options; no
> `any`, no floating promises, no `enum`, no default exports. Validate with
> Zod at trust boundaries; `as` is not validation. New code is TypeScript.
> Ban avoided libraries with `no-restricted-imports`; times carry a time zone.
