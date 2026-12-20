# User-interface design standard

## Purpose and scope

This standard defines how projectious.work products look and behave for the
people who use them. It applies to graphical user interfaces, terminal user
interfaces, human-readable CLI output, documentation sites, and websites.

**UID-009** Brand identity (logo, colors, typefaces, voice, imagery) comes
from the [brand repository](https://github.com/projectious-work/brand), which
is authoritative: its released brand contract (documentation, structured data,
generated tokens, and brand MCP server) wins over any other source. Standards
and skills reference it and never restate brand values. This standard governs
only how the brand is applied in interfaces.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Principles

- **UID-001** Design reviews use *Dieter Rams' 10 Principles of Good Design* as
  criteria. "As little design as possible" decides between otherwise equal
  options.
- **UID-028** Usability reviews evaluate each primary journey against
  *Nielsen's 10 Usability Heuristics*; each finding names the heuristic it
  violates.
- **UID-002** Interfaces show the primary task and its state first; advanced options
  unfold on demand (*Progressive Disclosure*). Destructive consequences,
  security state, and errors are never hidden behind disclosure.
- **UID-003** Interface text follows the
  [writing quality rules](repository-documentation.md#writing-quality).

## Product design file

The brand defines the company's visual language; the product design file
records how one product applies it. Agents and people read it before they
change the interface.

- **UID-010** A repository with the `ui` profile has a product design file.
  A documentation site or website that departs from the company theme has one
  too. The file is `DESIGN.md` in the repository root, unless `design.file`
  in `standards.toml` names another path.
- **UID-011** The design file records product decisions only: which brand
  role tokens the product uses for which purpose, and the choices the brand
  leaves open. It names brand tokens and never copies brand values (`UID-009`).
  It records the brand release it follows in `design.brand` of
  `standards.toml`, or, without that key, in a line
  `Brand version: <version>` in its Overview.
- **UID-012** The design file has these level-2 sections in this order:
  `Overview`, `Tokens`, `Layout`, `Components and states`, `Content`,
  `Data visualization`, `Motion`, `Do and don't`, `Known gaps`. A section that
  does not apply says why in one sentence.
- **UID-013** Before user-interface work, read the design file and the brand
  release it names. Where they conflict, the brand wins: correct the design
  file in the same change, or record the conflict under `Known gaps` with a
  ticket. Where the brand lacks something the product needs, record it under
  `Known gaps` with a ticket in the brand repository; never invent a value.

### Authoring and maintenance

- **UID-014** A change that alters the product's visual language (a token
  role, a component or its states, a layout rule, a chart type, or motion)
  updates the design file in the same change. Adopting a new brand release
  updates the recorded brand version in the same change and rechecks
  `Known gaps`.

To create or update the design file:

1. Look up the current brand release in the brand repository or through the
   brand MCP server, and read the product's specification.
2. Create the file at the path of `UID-010` with the sections of `UID-012`,
   and record the brand version (`UID-011`).
3. Fill each section with the product's decisions: role tokens by purpose,
   layout and density, components with their states (`UID-017`, `UID-018`),
   product terms, chart types, motion, and do and don't. Name tokens; copy no
   values.
4. Record each gap or conflict under `Known gaps` with its ticket (`UID-013`).
5. Run `python3 .standards/standards.py check`. It checks that the file
   exists, has the sections in order, and records a brand version, and it
   warns on color literals.

## Tokens

- **UID-015** Product code and styles take colors, type, spacing, radii,
  shadows, and durations from the brand's design tokens
  (*Design Tokens (W3C DTCG)*), never from literal values.
- **UID-016** Code references role tokens (for example "accent background"),
  not palette steps. Where the toolchain allows, a lint in the local fast gate
  (`VER-017`) enforces `UID-015` and `UID-016`.

## Interaction and components

- **UID-004** Native Apple-platform interfaces follow the *Apple Human Interface
  Guidelines*.
- **UID-005** Other graphical and web interfaces use *Adobe Spectrum* as the reference for
  component behavior, states, and accessibility where the brand system is
  silent. The reference covers behavior, not Spectrum's visual identity or
  libraries.
- **UID-017** Every interactive component defines and renders each state that
  applies to it: default, hover, focus, pressed, selected, disabled, loading,
  and error.
- **UID-018** Every view that shows data designs its empty, loading, partial,
  error, and no-permission states. An error state says what happened and what
  the user can do next.
- **UID-006** Terminal interfaces follow their platform's keyboard conventions
  and work at 80 columns.
- **UID-036** Terminal output SHOULD use only the 16 standard ANSI colors, so
  the user's terminal theme applies. 24-bit brand colors are used only when
  the user opts in.

## Appearances and layout

- **UID-019** Graphical and web interfaces support every appearance the brand
  defines, at least light and dark. They follow the system preference by
  default and remember a choice the user makes. Terminal output follows
  `UID-036`.
- **UID-020** Layouts are designed *Mobile First* and change only at the brand
  breakpoints.
- **UID-021** Spacing from the brand scale groups related elements and
  separates unrelated ones (*Gestalt Principles*). Touch targets for primary
  actions SHOULD be at least 44 by 44 CSS pixels.

## Typography

- **UID-007** Typography follows *The Elements of Typographic Style
  (Bringhurst)* for measure, a consistent type scale, vertical rhythm, and
  typographic characters in prose.
- **UID-022** Numbers that are compared or that change in place (table
  columns, counters, timers) use tabular figures; numeric table columns are
  right-aligned.

## Motion, icons, and imagery

- **UID-023** Motion uses the brand's duration and easing tokens and serves
  feedback or orientation. It never carries information alone.
- **UID-024** Icons come from the brand icon set. Decorative icons are hidden
  from assistive technology.
- **UID-025** Screenshots, recordings, demos, and design files show only
  synthetic data: reserved domains, synthetic identities, and placeholders,
  never copies of real data.

## Data visualization

- **UID-026** Each chart answers one stated question, and its type fits the
  data: bars for comparison, lines for change over time, no pie charts with
  more than five parts. Bar axes start at zero. Axes, units, and series carry
  direct labels; extra decoration is removed (*Tufte Style*).
- **UID-027** Charts use the brand chart palette, with series that stay
  distinguishable under common color-vision deficiencies and in grayscale.
  Every chart has a text summary or data table as an alternative.

## Accessibility

**UID-008** Every graphical and web interface, including documentation sites,
conforms to *WCAG 2.2 AA*. In addition, non-essential motion stops when the
user asks for reduced motion. Terminal output provides keyboard operation,
meaning independent of color, and `NO_COLOR` support. This standard owns
accessibility; other standards point here.

## Prohibited patterns

- **UID-030** Interfaces MUST NOT use deceptive patterns: disguised ads,
  confirmshaming, preselected consent, hidden costs, or cancellation that is
  harder than sign-up.
- **UID-031** A placeholder MUST NOT be the only label of a field.
- **UID-032** An error that needs the user's action MUST NOT appear only in a
  toast or other message that disappears on its own.
- **UID-033** Password and one-time-code fields MUST NOT block paste or
  autofill.
- **UID-034** A modal dialog MUST NOT be used for information that does not
  block the task.
- **UID-035** An indeterminate wait MUST NOT continue without status or a way
  out: it shows what is happening and offers cancel or recovery, or it ends
  in an error state with a next step.

## User-interface evidence

**UID-029** The evidence of a user-interface change (`VER-014`, `VER-016`)
contains, for graphical and web interfaces, screenshots of each changed view
in every appearance at the narrowest and widest brand breakpoint, the results
of automated accessibility checks, and, for changed primary journeys, a
keyboard-only and a screen-reader pass. For terminal interfaces and CLI
output, it contains captures at 80 columns and at a wide terminal width, and
a keyboard-only pass of changed TUI journeys. The verification standard owns
the evidence format.

## Agent briefing

> Brand release wins; never restate its values. Read `DESIGN.md` first; keep
> it current, sections in order, brand version recorded. Role tokens, never
> literals. Design every state and empty/loading/error view; support every
> appearance. *WCAG 2.2 AA* plus reduced motion; terminals: 80 columns,
> `NO_COLOR`. Review with *Nielsen's 10 Usability Heuristics*; no deceptive
> patterns; evidence per appearance.
