# Markdown language guide

## Purpose and scope

Markdown rules for repositories that declare `markdown` in `standards.toml`: documents that
are a product, such as a documentation site, guides, or specifications. A README and the
usual community files alone need no declaration (`LNG-007`). What a document says and how it
is worded follow the [repository documentation standard](../repository-documentation.md).
The general rules are in the [language guides standard](../language-guides.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-MD-001** | Style sources | CommonMark and GitHub Flavored Markdown; the rules `MD001` to `MD059` of markdownlint |
| **LNG-MD-002** | Formatter | `rumdl fmt`; Prettier where the repository already uses it |
| **LNG-MD-003** | Linter | rumdl, a single program without dependencies, with a committed `.rumdl.toml`; markdownlint-cli2 MAY replace it in a repository that runs on Node.js |

## Verification commands

**LNG-MD-004** The local-fast gate runs:

```sh
rumdl check .
```

## Libraries

**LNG-MD-005** This guide recommends no library: Markdown needs none, and a site generator
is a decision of the project.

## Rules

- **LNG-MD-006** Links to files and headings of the repository SHOULD be checked: `MD057`
  reports a missing file, `MD051` a missing heading. Links to other hosts are not part of
  the gate, because their failures do not come from the change.
- **LNG-MD-007** The configuration SHOULD start with this, and each further rule that is
  switched off has a comment with the reason:

  ```toml
  [global]
  disable = [
    "MD013", # line length: tables and links do not wrap
    "MD076", # blank lines between list items: a matter of taste
  ]
  ```

- **LNG-MD-008** A code block SHOULD name its language (`MD040`), and an image SHOULD have
  an alternative text (`MD045`).
- **LNG-MD-009** Vendored and generated documents are excluded (`LNG-013`), for example
  `.standards/`.

## Agent briefing

> Markdown: CommonMark and GitHub Flavored Markdown; rumdl with a committed `.rumdl.toml`.
> Links to files and headings are checked, links to other hosts not in the gate. Code
> blocks name their language, images have an alternative text. Vendored and generated
> documents are excluded.
