# HTML result pages

## Purpose and scope

This standard defines when an agent or a person presents a result of their work as
an HTML page, and what makes such a page good: a comparison, a plan, the
walk-through of a change, an explanation, a report, a prototype to try, or a small
editor for one decision. The reader opens it once or for a few days, not as a
product.

- **HTM-001** A page that ships to users, such as a product interface, a
  documentation site, or a website, is not a result page. It follows the
  [user-interface standard](user-interface-design.md) and the
  [documentation strategy](open-source-documentation-strategy.md) in full. For a
  result page, the rules on the product design file, the brand breakpoints, and the
  evidence of a user-interface change do not apply; `UID-008`, `UID-025` to
  `UID-027`, and `UID-037` to `UID-039` do.
- **HTM-002** The page for the approval of a specification is made by the command of
  `SDD-052` and never written by hand.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Principles

- **HTM-003** A result SHOULD become an HTML page when the reader has to compare
  things side by side, see a structure or a flow, find a way through long material,
  judge a look or a movement, or sort and tune many items. A short answer stays in
  the conversation. A text that people edit or that is versioned stays in Markdown.
  A format the person asks for wins.
- **HTM-004** A page serves one reader and one purpose. Before building it, name who
  reads it and what they should know, decide, or do afterwards.
- **HTM-005** A page is a view, not a source. A decision, requirement, or number that
  lasts beyond the page stands in the repository or the ticket. A result page is not
  committed unless a standard asks for it, because its changes are hard to review.

## Rules

### Form

- **HTM-006** The form follows the purpose of the reader. A page SHOULD contain what
  its row names:

  | The reader wants to | Form | It contains |
  |---|---|---|
  | choose between options | options side by side, with the same content and criteria | the price of each option, a recommendation with its reason |
  | judge a plan | the decisions most likely to change first, then the steps | the flow of data, risks, open questions with who decides |
  | review a change | walk-through, the riskiest file first | purpose, before and after, notes beside the lines they concern, a severity in words |
  | understand code or a concept | one main path first, details behind it | a drawing, a worked example, terms explained where they occur |
  | judge a look or a movement | the real thing, live, in its variants | controls only for the open values, the current values as text to copy |
  | follow a state or an incident | report, deviations first | date of the data, a timeline, next steps with their owner |
  | sort or tune many items | editor for this one data set | a proposal as the start, reset, export (`HTM-026`) |
  | present to a group | slides, one statement each | arrow keys and visible buttons, a view that prints |

### Views

The form of `HTM-006` says how the page is arranged as a whole. A view is one part of
it, such as a timeline or a drawing. The content decides which views the page has.

- **HTM-007** A page SHOULD have a view of this table when its content meets the
  condition, and then also what the view brings with it. A view whose condition does
  not hold is left out; an empty section is not a view.

  | View | When the content has | It brings with it |
  |---|---|---|
  | `figures` | two to five numbers or facts that carry the result | what each number is compared with |
  | `chart` | a series of about five values or more | its question as the title, a table of the values (`UID-027`) |
  | `options` | two or more ways that were or are open | advantages and disadvantages of each, the same criteria for all, a recommendation with its reason and when another choice would be right |
  | `milestones` | three or more steps that build on each other, or dates | the result of each step; `migration` if a step changes a running system |
  | `migration` | a step that existing users have to take, or that is hard to undo | who has to do what, the sign that stops the step, the way back |
  | `priority` | about five entries or more to put in order | a proposal with its reason, reset, export |
  | `context`, `containers`, `components`, `network` | parts whose relations matter, at the level the reader needs | which part is new or changed |
  | `data` | stored or exchanged data that is new or changes | an example record |
  | `flow` | a sequence with branches | the path of a failure |
  | `sequence` | an exchange between three or more parts, where the order matters | who waits for whom |
  | `prototype` | a movement or a sequence of actions to judge | the open values as controls and as text |
  | `flags` | settings that are on or off | what changes with each one, shown for on and off; what it requires; export |
  | `tuner` | a text, template, or value whose effect must be seen | several samples side by side, reset, export |
  | `walkthrough` | a change or an explanation across several files | the riskiest place first; `flow` if the files call each other |
  | `explainer` | a concept, or a rule with quantities, that the reader has to understand | a worked example, controls for the quantities, the terms explained |
  | `incident` | events whose order explains the result | cause, effect, and remaining work with owner and date |
  | `status` | work of a period, done and open | deviations first, remaining work with owner and date |
  | `review` | findings of a check | severity in words, place, disposition |
  | `costs` | money, time, or load that the result causes | the assumption behind each value |
  | `tests` | a promise that was or will be checked | what was not checked |
  | `matrix` | two lists whose combinations each have a value | the value in words, not only as a color |
  | `history` | versions or changes with branches | the marks explained by a drawing, a filter, the details of each entry |

- **HTM-008** A page that asks for a decision MUST also show three views in every case:
  `open` (what is not decided, by whom and when it will be), `risks` (the main ones, with
  level and response), and `decide` (what the reader decides). If nothing is open or no
  risk is known, one sentence says so. `changes` (before and after with the same points)
  and `look` (how the result looks or behaves) are shown only when they tell the reader
  something that no other view says.
- **HTM-009** A view that another one brings with it follows directly after it. If a
  condition holds and the view is still left out, the handover names the reason.

### Results of other skills

- **HTM-010** When the result of another skill is shown to a person as a page, it SHOULD
  use the views of this table. The record itself stays where its own standard puts it.

  | Result | Skill | Views |
  |---|---|---|
  | Approval of a specification | `s-spec-driven-development` | made by `spec-page` (`HTM-002`) |
  | History of a repository | `s-git-branching` | `history`, `figures`; made by `git-graph.py` |
  | Choice of models | `s-model-routing` | `matrix`, `chart`, `costs`; made by `model-charts` |
  | Architecture style | `s-architecture-decision` | `options`, `matrix`, `decide` |
  | Architecture diagram | `s-architecture-diagram` | `context`, `containers`, `components`, `network`, `data`, `flow`, `sequence` |
  | Interface drafts and look review | `s-ui-design` | `look`, `options`, `prototype`, `review` |
  | Security review or test | `s-security-review`, `s-security-test` | `figures`, `review`, `risks`, `tests` |
  | Evidence audit for ISO 27001 | `s-iso-audit` | `figures`, `review`, `open`, `decide` |
  | Learning run | `s-learn` | `figures`, `review`, `priority`, `decide` |
  | Evidence-led result | `s-evidence` | `changes` (reference beside result), `review`, `open` |
  | Proof of a change or a release | `s-release-engineering` | `walkthrough`, `tests`, `migration` |
  | Host phase | `s-host-gated-release` | `milestones`, `flow`, `migration` |
  | Roadmap | `s-roadmap` | `status`, `milestones`, `priority` |

- **HTM-011** A page that a command generates follows these rules like a page made by
  hand, `HTM-006` to `HTM-009` as far as its data allows. It takes the theme of the
  repository, and the command holds only the neutral theme.

### Structure

- **HTM-012** The first screen MUST say what the page is about, the main result, and
  what the reader is asked to do, or that nothing is asked (*BLUF*).
- **HTM-013** The page names the date, the version of what it describes (for example a
  commit), and links its sources. Statements about something existing carry the labels
  of `EVD-007`.
- **HTM-014** Each section has a heading, one sentence that says what the reader sees
  there, and then one view. Text runs in a narrow column of at most 75 characters;
  drawings, tables, and columns beside each other use the full width.
- **HTM-015** Details MAY stand behind a fold whose label says what it holds. Risks,
  errors, open points, and what the reader has to decide MUST NOT be folded away
  (`UID-002`).
- **HTM-016** What the reader compares stands side by side in columns of equal width.
  A note stands beside the thing it explains. An ID that stands for a text appears
  together with that text.
- **HTM-017** From about five sections upwards, the page has a table of contents with
  links, and each section has a stable `id`, so that a comment or a link can point to
  it.

### Technique

- **HTM-018** A page MUST be one HTML file with its styles, scripts, and drawings
  inside. It loads nothing from the network, so that it opens offline, looks the same
  next year, and tells no third party who reads it. If it needs live data or a
  library that is too large to embed, it says so and shows what is missing when the
  request fails.
- **HTM-019** The content MUST be readable without JavaScript. A script only adds
  interaction. An editor or a prototype that cannot work without a script says so.
- **HTM-020** Drawings are inline SVG or HTML with real text. A drawing is laid out for
  this page and this reader, not exported from a diagram tool: names a reader knows
  instead of file names, one accent for the part that matters, a failure path with its
  own line style, a label at each line, and no label under 13 CSS pixels at the shown
  size. No box or label covers another. A text or table says the same. The source of
  an architecture diagram in the repository keeps the format of `ARC-051`.
- **HTM-021** Screenshots are the only raster images.
- **HTM-022** The page works in light and dark, from 320 CSS pixels upwards, and in
  print. Wide tables and code scroll in their own frame, not with the page, and the
  name of a table row stays in sight. Body text has at least 16 CSS pixels, other text
  at least 13.

### Appearance

The look of a page belongs to the company, its content to the task. Both are kept
apart, so that a company can use the same pages with its own corporate identity.

- **HTM-023** A page MUST keep three layers apart: the content in HTML, the layout in
  one style block, and the theme in another one with the `id` `theme`. The theme only
  sets the roles below. Content and layout use roles and never name a color or a
  typeface. A page with another theme has the same content, order, and layout.
- **HTM-024** The theme has the format of `UID-046`. Its roles are used like this:

  | Role | Used for |
  |---|---|
  | `ground`, `surface` | ground of the page; ground of a panel or a field |
  | `ink`, `heading`, `soft` | text; headings; supporting text |
  | `line` | borders and lines in drawings |
  | `link` | links and focus |
  | `accent` | the one part that matters |
  | `accent-soft`, `on-accent-soft` | filled ground of a button or a marked part; text on it |
  | `good`, `warn`, `bad`, each also with `-soft` | states, always together with a word; `-soft` is the ground for text in `ink` |
  | `code-ground`, `code-ink` | code |
  | `series-1`, `series-2`, `series-3` | lines and marks of a chart or a history; a fourth series is grouped or labelled, not colored |
  | `font-heading`, `font-body`, `font-code` | typefaces, with a system font as the last choice |
  | `heading-weight`, `radius` | weight of headings; corners |

  In CSS each role is a custom property, such as `--ground`. Every color has a value for
  light and one for dark. Each text role reaches the contrast of `UID-008` on every
  ground it is used on.
- **HTM-025** A page takes its values unchanged from the file that `theme.file` names, or
  from the neutral `theme.toml` of the bundle (`UID-045`). The logo stands at the top of
  the page with its text alternative. Logo and typefaces are embedded only if their
  licence allows it.

### Interaction

- **HTM-026** A control exists only if the reader has to try or decide something with
  it. A page on which the reader decides MUST offer the result as text to copy,
  written so that an agent or a colleague understands it without the page, and shown
  in a visible field in case copying is blocked. It says that nothing is saved or
  sent.
- **HTM-027** Everything works with the keyboard. Dragging has a second way, such as
  buttons or a list to choose from.

### Safety and handover

- **HTM-028** Text from files, tickets, logs, or users MUST be escaped before it goes
  into the page, also inside a `<script>` element (`SEC-030`). In scripts, use
  `textContent`, not `innerHTML`.
- **HTM-029** A page has the highest data class of its sources (`SDC-010`). It
  contains no secrets, and a service for hosting pages receives it only if it may
  receive that class (`SDC-026`). It stays private to the person who asked for it;
  only a person makes it visible to more people (`WRK-003`).
- **HTM-030** The agent hands over the file, or a private page where the environment
  offers one, with one sentence that gives the main result. A new version keeps the
  same address and says what changed.
- **HTM-031** A page costs several times the tokens of the same text. Summarize large
  data instead of embedding all of it, leave out decoration and controls nobody needs,
  and change an existing page in place instead of writing it again.

## Starting point

This frame meets `HTM-018` to `HTM-027`. Replace the content, put the theme of the
company in place of the neutral one, and delete what the page does not need.

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>What the page is about</title>
<style id="theme">
:root {
  --ground: light-dark(#fafaf8, #161716); --surface: light-dark(#ffffff, #1f2120);
  --ink: light-dark(#33352f, #dcddd8); --heading: light-dark(#141512, #f3f4ef);
  --soft: light-dark(#62655c, #a9aca3); --line: light-dark(#d2d3cb, #3b3e39);
  --accent: light-dark(#2f5d62, #8fc4c9); --accent-soft: light-dark(#e1ecec, #223b3d);
  --on-accent-soft: light-dark(#1c3f43, #d3ebed); --good: light-dark(#17734c, #6cc090);
  --good-soft: light-dark(#d1ebe0, #16302a); --warn: light-dark(#8f4207, #eda44a);
  --warn-soft: light-dark(#fff1e0, #3a2611); --bad: light-dark(#b3261e, #f08b80);
  --bad-soft: light-dark(#fce8e8, #3a1c19); --code-ground: light-dark(#1b1d22, #0d0e10);
  --code-ink: light-dark(#e6e8ec, #dfe2e6); --link: light-dark(#2f5d62, #8fc4c9);
  --series-1: light-dark(#2f5d62, #8fc4c9); --series-2: light-dark(#a4622a, #dda06b);
  --series-3: light-dark(#62655c, #a9aca3);
  --font-heading: "Georgia", "Cambria", system-ui, sans-serif;
  --font-body: "Segoe UI", "Roboto", system-ui, sans-serif;
  --font-code: "Menlo", "Consolas", ui-monospace, monospace; --heading-weight: 500; --radius: 10px; }
</style>
<style id="layout">
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--ground); color: var(--ink); font: 1.0625rem/1.55 var(--font-body); }
main { max-width: 70rem; margin: auto; padding: 2.5rem 1rem 4rem; }
section { margin-top: 3.5rem; }
h1, h2, h3 { font-family: var(--font-heading); color: var(--heading); font-weight: var(--heading-weight); line-height: 1.2; margin: 0 0 .5rem; }
h1 { font-size: 2.25rem; max-width: 24em; } h2 { font-size: 1.5rem; } h3 { font-size: 1.125rem; }
p, li { max-width: 70ch; }
h2 + p, .soft { color: var(--soft); }
a { color: var(--link); }
code, pre, textarea { font-family: var(--font-code); font-size: .9375rem; }
.sides { display: grid; gap: 1.5rem; grid-template-columns: repeat(auto-fit, minmax(min(17rem, 100%), 1fr)); }
.panel, pre, textarea { background: var(--surface); color: inherit; border: 1px solid var(--line); border-radius: var(--radius); padding: 1rem; }
pre { background: var(--code-ground); color: var(--code-ink); }
.frame, pre { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid var(--line); padding: .5rem .75rem .5rem 0; text-align: left; vertical-align: top; }
tbody th { position: sticky; left: 0; max-width: 40vw; background: var(--ground); }
textarea { width: 100%; border-color: var(--soft); }
button { font: inherit; min-height: 2.75rem; padding: 0 1rem; border: 0; border-radius: var(--radius); background: var(--accent-soft); color: var(--on-accent-soft); }
:focus-visible { outline: 3px solid var(--link); outline-offset: 2px; }
@media print { nav, button { display: none; } }
</style>
</head>
<body>
<main>
  <h1>The main result as a sentence</h1>
  <p>What it means for the reader, and what they are asked to do.</p>
  <p class="soft">State of 2026-01-31, commit <code>abc1234</code></p>

  <section aria-labelledby="options"><h2 id="options">Two ways to do it</h2>
    <p>One sentence that says what the reader sees here.</p>
    <div class="sides">
      <div class="panel"><h3>Option A</h3><p>What it gives and what it costs.</p></div>
      <div class="panel"><h3>Option B</h3><p>The same points in the same order.</p></div>
    </div></section>

  <section aria-labelledby="changes"><h2 id="changes">What changes</h2>
    <p>One sentence that says what the reader sees here.</p>
    <div class="frame" tabindex="0" role="region" aria-labelledby="changes">
      <table><thead><tr><th scope="col">Topic</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
        <tbody><tr><th scope="row">…</th><td>…</td><td>…</td></tr></tbody></table>
    </div></section>

  <section aria-labelledby="result"><h2 id="result">Your decision as text</h2>
    <p>Nothing is saved or sent. Copy the text into your reply.</p>
    <textarea id="out" rows="4" readonly aria-labelledby="result">Decision: option A</textarea>
    <p><button type="button" id="copy">Copy</button> <span id="said" role="status"></span></p></section>
</main>
<script>
document.getElementById("copy").addEventListener("click", async () => {
  const out = document.getElementById("out"), said = document.getElementById("said");
  try { await navigator.clipboard.writeText(out.value); said.textContent = "Copied"; }
  catch { out.focus(); out.select(); said.textContent = "Selected. Copy with the keyboard."; }
});
</script>
</body>
</html>
```

## Verification

- **HTM-032** Before handover, the author opens the page in a browser and checks:
  1. in light and dark, at 390 and 1,440 CSS pixels: nothing is cut off, overlaps, or
     scrolls sideways outside its frame;
  2. offline: no failed request and no message in the console;
  3. each control, once with the keyboard only, and the exported text;
  4. each number and quotation against its source.

  Without a browser, the handover says that the page was not looked at.
- **HTM-033** The author then reads only the first screen. If it does not answer the
  purpose of `HTM-004`, the order changes, not the decoration.
- **HTM-034** A page that supports a decision that is hard to reverse SHOULD be read
  before handover by a person or an agent that did not write it, who says what it asks
  for.

## Agent briefing

> A result becomes one self-contained HTML file when the reader must compare, see a
> structure, judge a look, or sort many items; else text. One reader, one purpose.
> First screen: result and what is asked. The content decides the views (`HTM-007`);
> decisions always show open points, risks, what to decide. Theme separate from content.
> SVG drawn for the reader. No network; light, dark, 320 px, keyboard; decisions export
> as text. Escape foreign text. Check in a browser.
