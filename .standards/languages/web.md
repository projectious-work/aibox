# HTML and CSS language guide

## Purpose and scope

HTML and CSS rules for repositories that declare `web` in `standards.toml`: static pages
and the markup and styles of applications. Scripts follow the
[TypeScript guide](typescript.md); how an interface looks and behaves follows the
[user-interface design standard](../user-interface-design.md). The general rules are in
the [language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-WEB-001** | Style sources | HTML Living Standard of the WHATWG; Google HTML/CSS Style Guide where it is silent |
| **LNG-WEB-002** | Comments | A comment says why a value or a workaround is needed (`ARC-031`); a shared custom property gets one line on its purpose |
| **LNG-WEB-003** | Versions and packages | Node.js version in `.nvmrc` or `engines`; pnpm, recorded in `packageManager`; `pnpm-lock.yaml` committed |
| **LNG-WEB-004** | Formatter | Prettier |
| **LNG-WEB-005** | Linter | html-validate with `html-validate:recommended`; Stylelint with `stylelint-config-standard` and the rules of `LNG-WEB-017` |
| **LNG-WEB-006** | Test runner | Playwright with `@axe-core/playwright`, at 320 and 1280 CSS pixels, in light and dark |

## Verification commands

**LNG-WEB-007** The local-fast gate runs:

```sh
pnpm exec prettier --check .
pnpm exec html-validate --ext html .
pnpm exec stylelint '**/*.css'
pnpm exec playwright test
```

## Profiling

The rules are in [Finding bottlenecks](../software-architecture-and-code-design.md#finding-bottlenecks).

| ID | Measurement | Choice |
|---|---|---|
| **LNG-WEB-008** | Loading and rendering | The Performance panel of the developer tools of the browser; Lighthouse for a report |

## Libraries

**LNG-WEB-009** This guide recommends no library: HTML and CSS as browsers provide them
are the default. A CSS framework or a set of components is a decision of the project and
follows the [software supply-chain standard](../software-supply-chain.md).

## Rules

- **LNG-WEB-010** An element SHOULD be chosen for its meaning: `button` for an action, `a`
  for a link, `main`, `nav`, and headings in order. ARIA comes only where no element fits.
- **LNG-WEB-011** Every page SHOULD have `lang`, a character set, a `viewport` that allows
  zooming, and a title of its own.
- **LNG-WEB-012** Colors, distances, and font sizes that occur more than once SHOULD be
  custom properties in one place, each color with a value for light and for dark.
- **LNG-WEB-013** Selectors SHOULD be classes with low specificity. `!important` and IDs
  in selectors are not used, and styles do not stand in `style` attributes.
- **LNG-WEB-014** Layout SHOULD use grid and flexbox, with sizes that follow the text
  (`rem`, `ch`). A page does not scroll sideways at 320 CSS pixels.
- **LNG-WEB-015** A feature of the browser SHOULD be used without a fallback only when it
  is Baseline "widely available"; otherwise the page works without it.
- **LNG-WEB-016** Scripts, styles, and fonts SHOULD come from the own host. A file from
  another host carries `integrity`.
- **LNG-WEB-017** Stylelint SHOULD check `LNG-WEB-013`: `declaration-no-important`,
  `selector-max-id: 0`, `selector-max-specificity: "0,3,0"`, and `max-nesting-depth: 3` as
  starting values. `reportNeedlessDisables` and `reportDescriptionlessDisables` check the
  suppressions (`LNG-012`).

## Agent briefing

> HTML and CSS: HTML Living Standard, Google HTML/CSS Style Guide. Prettier,
> html-validate, Stylelint, Playwright with axe at 320 and 1280 pixels in light and dark.
> Elements by meaning, ARIA last; colors and distances as custom properties; classes, no
> `!important`; no sideways scrolling; only widely available features without a fallback;
> no library by default.
