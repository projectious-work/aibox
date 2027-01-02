# User-interface design standard

## Purpose and scope

This standard defines how projectious.work products look and behave for the
people who use them. It applies to graphical user interfaces, terminal user
interfaces, human-readable CLI output, documentation sites, and websites. For a page
that presents a result of work and is not a product, `HTM-001` names the rules that
apply.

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

## Design procedure

The other sections say what an interface must meet. This one says how a person or
an agent gets from a task to a reviewed design.

- **UID-041** A design of a new view, or a change to the structure of an existing
  one, SHOULD follow the seven steps below in order. A step starts when the result
  of the previous one exists. A repair, a text change, or one more field in an
  existing pattern needs no procedure.
- **UID-042** The results of steps 1 to 5 SHOULD be kept where the reviewer finds
  them: in the specification version, with the drafts in its `design/` folder, or
  without a specification in the pull request.
- **UID-043** A finding SHOULD go back to the step that caused it: a missed task to
  the brief, a wrong structure to the variants, a wrong detail to the build. Color
  and spacing do not repair a wrong structure. `BUD-008` limits the rounds.

| Step | Result |
|---|---|
| 1. Brief | who does what, and how success is recognized |
| 2. Content | the real content with its extremes |
| 3. Reference | what the look and the behavior come from |
| 4. Variants | drafts that differ in structure |
| 5. Choice | one variant, with the reasons |
| 6. Build | the running interface in all states |
| 7. Review | findings or "no findings", with evidence |

1. **Brief**: on one page, state who uses the view, in which situation and on which
   device, the task that comes first, what the user can do afterwards, how success
   is observed, the limits, and what is out of scope. If the first task or its user
   is unknown, ask before you draw (`SDD-011`).
2. **Content**: collect what the view shows, in the product's terms and ranked by
   importance for the task. Include the extremes: nothing, one, very many, the
   longest text, a missing value, and an error. Use synthetic data with a realistic
   form (`UID-025`), not filler text.
3. **Reference**: name the sources of `UID-037`. For each reference, say what the
   design takes from it and what it does not.
4. **Variants**: `SDD-013` sets the number: at least three for a new mental model,
   one for the extension of an existing feature. Write down in one sentence how the
   variants differ in place, navigation, or attention guidance before you draw the
   first one. Draft all of them with the same content of step 2 before you refine
   any. Variants that differ only in color or decoration count as one.
5. **Choice**: compare the variants with the brief in a *Pugh Matrix*; the existing
   solution, if there is one, is the reference column. Recommend one, and record why
   the others lost. In a specification the owner chooses (`SDD-014`); otherwise the
   choice is approved with the merge.
6. **Build**: build the chosen variant with role tokens, in every state (`UID-017`,
   `UID-018`) and appearance, and check it in the running application (`VER-016`).
   Update the design file (`UID-014`). Record a deviation from the chosen variant;
   if it changes the structure, return to step 5.
7. **Review**: a person or an agent that did not design the view does the first task
   of the brief in the running application, with the extremes of step 2. The same
   reviewer then checks the heuristics (`UID-028`) and the look (`UID-040`). The
   evidence follows `UID-029`.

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

### Forms and reversible actions

These rules follow the validation pattern of the
[GOV.UK Design System](https://design-system.service.gov.uk/patterns/validation/),
the [WCAG 2.2 criterion on error prevention](https://www.w3.org/WAI/WCAG22/Understanding/error-prevention-legal-financial-data.html),
and the Nielsen Norman Group on
[confirmation dialogs](https://www.nngroup.com/articles/confirmation-dialog/).

- **UID-048** A form SHOULD check its fields when the user submits it, not while
  they are still filling them in. Earlier feedback is for limits that the user
  needs while typing, such as the remaining characters or the rules for a password.
  A shown error disappears as soon as the value is correct.
- **UID-049** After a failed submit, also one that the server refused, the form
  SHOULD keep every value as the user entered it, except secrets. The focus moves
  to a summary that links to each wrong field, and each of these fields has its own
  message that says how to correct it.
- **UID-050** The submit button SHOULD stay enabled while fields are missing or
  wrong, so that the errors can say what to do. While a request runs, a second
  click has no second effect, and the server ensures the same.
- **UID-051** A field SHOULD accept every form of a value whose meaning is clear,
  such as spaces in a number or accents in a name, and normalize it.
- **UID-052** Before a view with unsaved changes is left, the interface SHOULD ask
  whether to keep or discard them. Without changes it does not ask.
- **UID-053** An action that can be reversed SHOULD run at once and offer undo. A
  confirmation is for actions that cannot be undone; it names the object, and its
  buttons name what happens, such as "Delete file" and "Keep file".

## Appearances and layout

- **UID-019** Graphical and web interfaces support every appearance the brand
  defines, at least light and dark. They follow the system preference by
  default and remember a choice the user makes. Terminal output follows
  `UID-036`.
- **UID-020** Layouts are designed *Mobile First* and change only at the brand
  breakpoints.
- **UID-021** Spacing from the brand scale groups related elements and
  separates unrelated ones (*Gestalt Principles*). Touch targets for primary
  actions SHOULD be at least 44 by 44 CSS pixels (setting `design.touch_target`,
  [layered settings](application-profiles.md#layered-settings)).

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

## Generic AI look

Generated interfaces tend to look alike, because a model falls back on its most
frequent patterns. The patterns below are not wrong in themselves. They become a
defect when nobody chose them. The brand release wins over this list (`UID-009`).

- **UID-037** Before an interface is designed or generated, the work names what
  its look comes from: the brand release, the design file, and the real content,
  not filler text. A new kind of view also names at least one existing view or
  real product as its reference.
- **UID-038** A graphical or web interface MUST NOT contain a pattern of this
  table, unless the brand defines it or the design file gives a reason under
  `Do and don't`:

  | Area | Pattern |
  |---|---|
  | Color | purple, indigo, or blue gradients; gradient text; glows and blurred color blobs; a cream background with terracotta accents as the replacement |
  | Type | a default font nobody chose; uppercase monospace labels above headings; one italic or colored word in a headline |
  | Layout | a badge, a centered headline, and two buttons as the opening; three equal cards with an icon each; every piece of content in a card; everything centered |
  | Components | a colored stripe on one side of a card; pills and numbering without meaning; the same large radius and shadow everywhere; glass effects |
  | Icons and images | emoji or sparkles as icons; abstract 3D shapes in place of the product |
  | Motion | fade-in of every section on scroll; elements that lift, pulse, or glow without a reason |

- **UID-039** Interface text MUST NOT claim what is not true or say what any
  product could say: invented figures, customers, ratings, or testimonials; status
  dots and "verified" marks without a real state behind them; advertising verbs
  such as "elevate" or "unleash"; and instructions of the developer that ended up
  in the interface.
- **UID-040** A change that adds a view or alters the visual language MUST pass a
  look review before merge, by a person or an agent that did not design it. The
  reviewer works on the screenshots of `UID-029`:
  1. Compare each view with `UID-038` and `UID-039`. Each hit is a finding with
     view, place, and rule.
  2. Cover the name and logo. If the view could belong to any other product, name
     what is missing from the brand, the content, or the task.
  3. Check each repair again. Replacing one default look by the next one is not a
     repair.

  The result, also "no findings", is part of the evidence of `UID-029`.

## Theme of generated pages

The tool generates pages, such as the page for an approval (`SDD-052`). Their content and
their look are kept apart, so that each company can use its own look.

- **UID-044** A theme is one TOML file with the look: colors by role, each for light and
  dark, typefaces, corner radius, and a logo. Content never holds any of these values.
- **UID-045** The setting `theme.file` in `standards.toml` names the theme of a repository.
  Without it, `theme.toml` of the bundle applies. That one is neutral: the standards hold no
  brand value of a company (`UID-009`). A company theme is copied from the brand release.
- **UID-046** A theme has the fields of `theme.toml`, and no others. It MAY add typefaces and
  a logo, with paths relative to its own file:

  ```toml
  [[typeface]]
  family = "Example Sans"
  weight = "400 700"
  file = "fonts/example.woff2"

  [logo]
  file = ["logo-light.svg", "logo-dark.svg"]
  alt = "Example company"
  ```

- **UID-047** The tool refuses a theme with a missing or unknown role, a value in another
  form, a file that is a link, outside its directory, or larger than 1,000,000 bytes, or a
  contrast that is too low in light or dark: 4.5 to 1 for text, 3 to 1 for `accent` and
  `series-1` to `series-3`. A typeface or a logo can still mislead a reader, so a change of a
  theme is reviewed (`SDD-051`), and each page names the theme and its digest. If
  `theme.file` cannot be read from `standards.toml`, no page is made.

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

> Brand release wins; never restate its values. Read `DESIGN.md` first; keep it
> current. New view: brief, real content, reference, variants, choice, build, review
> (`UID-041`). Role tokens, never literals. Design every state and
> empty/loading/error view; support every appearance. *WCAG 2.2 AA* plus reduced
> motion; terminals: 80 columns, `NO_COLOR`. Review with *Nielsen's 10 Usability
> Heuristics*; no deceptive patterns, no generic AI look (`UID-038`); evidence per appearance.
