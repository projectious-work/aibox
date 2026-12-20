#!/usr/bin/env python3
"""Generate the generated parts of the theme documentation of workspace-theme@v1 (TH-049, TH-110, TH-111).

Usage: build-theme-docs.py [--check]

* docs-site/content/docs/workspace/theme-gallery.md: the 82 variants of the catalog with the minimum text ratio,
  the emphasis minimum, the exceptions, the suspect flag, a specimen of the ten palette colours as HTML, an accessible
  name and the colour values as text (owner Q18);
* the family table between the markers of docs-site/content/docs/workspace/themes.md.
With --check the files are compared and nothing is written.
"""
import html
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/workspace-theme/v1"
PAGES = REPO / "docs-site/content/docs/workspace"
themes = json.loads((SPEC / "catalog/themes.json").read_text())
families = json.loads((SPEC / "catalog/families.json").read_text())["families"]
gallery = json.loads((SPEC / "fixtures/docs/gallery.json").read_text())
SLOTS = ["bg", "fg", "accent", "green", "red", "yellow", "orange", "cyan", "muted", "magenta"]
by_id = {e["id"]: e for e in gallery["entries"]}
exceptions = {}
for item in gallery["exceptions"]:
    exceptions.setdefault(item["id"], []).append(item)


def gallery_page() -> str:
    out = [
        "---",
        'title: "Theme gallery"',
        'description: "All 82 theme variants of aibox with their id, mode, minimum text contrast, emphasis minimum and a specimen of the ten palette colours."',
        "weight: 62",
        "---",
        "",
        "# Theme gallery",
        "",
        "This page is generated from the theme catalog (`scripts/spec/build-theme-docs.py`) and lists exactly the 82 variants that `aibox-theme list --format json` prints. "
        "Choose one with its **id**: `aibox-theme choose --theme ID`, or set the family, the mode and the variant in the definition (see [themes](themes.md)). "
        "No screenshot is needed: each specimen is HTML, and every colour is also written as text, so a reader of the text needs no colour vision.",
        "",
        "The **minimum text ratio** is the lowest WCAG contrast ratio of a text colour against the background (rounded to two decimals); the **emphasis minimum** is the lowest decoration level that the variant allows (see [emphasis](themes.md#emphasis)); "
        "an **exception** is an accessibility check whose ratio is below its floor; the flag **suspect** marks a variant whose palette the old catalog could not verify.",
        "",
    ]
    for family in families:
        out += [f"## {family['id']} {{#{family['id']}}}", ""]
        for variant in themes["variants"]:
            if variant["family"] != family["id"]:
                continue
            entry = by_id[variant["id"]]
            spec = entry["specimen"]
            ex = exceptions.get(variant["id"], [])
            suspect = variant.get("v0Suspect")
            label = entry["accessibleName"]
            cells = "".join(
                f'<span class="swatch" style="display:inline-block;width:2.2em;height:1.4em;background:{spec[s]};border:1px solid #888" title="{s} {spec[s]}"></span>'
                for s in SLOTS
            )
            out.append(f'### `{variant["id"]}` {{#{variant["id"]}}}')
            out.append("")
            out.append(f'<div class="specimen" role="img" aria-label="{html.escape(label)}; colours: ' + ", ".join(f"{s} {spec[s]}" for s in SLOTS) + f'" style="background:{spec["bg"]};color:{spec["fg"]};padding:.4em">{cells}</div>')
            out.append("")
            out.append(f"- Family: `{variant['family']}`; mode: `{variant['mode']}`; variant: " + (f"`{variant['variant']}`" if variant["variant"] else "none (the default of the mode)"))
            out.append(f"- Minimum text ratio: {entry['minTextRatio']:.2f}:1; emphasis minimum: `{entry['emphasisMin']}`")
            if ex:
                out.append("- Accessibility exceptions: " + "; ".join(f"`{e['check']}` {e['ratio']:.2f}:1 below the floor {e['floor']}:1" for e in ex))
            else:
                out.append("- Accessibility exceptions: none")
            if suspect:
                out.append(f"- Suspect: yes. {suspect}")
            out.append(f"- Accessible name: {label}")
            out.append("- Colours: " + ", ".join(f"`{s}` {spec[s]}" for s in SLOTS))
            out.append("")
    return "\n".join(out)


def family_table() -> str:
    rows = ["| Family | Dark | Light |", "|---|---|---|"]
    for f in families:
        cells = []
        for mode in ("dark", "light"):
            m = f["modes"].get(mode)
            if not m:
                cells.append("none")
                continue
            names = [m["default"]] + [v for v in m["variants"].values() if v != m["default"]]
            cells.append(", ".join(f"`{n}`" for n in names))
        rows.append(f"| `{f['id']}` | {cells[0]} | {cells[1]} |")
    return "\n".join(rows)


prompts = json.loads((SPEC / "catalog/prompts.json").read_text())
FONT = {p["id"]: p["fontClass"] for p in gallery["prompts"]}


def prompts_table() -> str:
    rows = ["| Preset | Lines | Font class | What it shows |", "|---|---|---|---|"]
    for pr in prompts["presets"]:
        rows.append(f"| `{pr['id']}` | {pr['lines']} | `{FONT[pr['id']]}` | {pr['summary']} |")
    return "\n".join(rows)


def prompt_samples() -> str:
    out = []
    for pr in prompts["presets"]:
        text = (SPEC / "catalog" / pr["template"]).read_text().splitlines()
        sample = "\n".join(text[:14])
        out += [f"### `{pr['id']}` {{#{pr['id']}}}", "", f"Font class `{FONT[pr['id']]}`, {pr['lines']} line(s). {pr['summary']} The start of its Starship template (the `{{{{slot}}}}` names are replaced by the colours of the selected theme):", "", "```toml", sample, "```", ""]
    return "\n".join(out)


BEGIN, END = "<!-- families:begin -->", "<!-- families:end -->"


def themes_page(current: str) -> str:
    a, rest = current.split(BEGIN)
    _, b = rest.split(END)
    return f"{a}{BEGIN}\n{family_table()}\n{END}{b}"


def main():
    check = "--check" in sys.argv
    wanted = {PAGES / "theme-gallery.md": gallery_page() + "\n"}
    prompts_md = PAGES / "prompts.md"
    if prompts_md.exists():
        text = prompts_md.read_text()
        for tag, body in (("presets", prompts_table()), ("samples", prompt_samples())):
            a, rest = text.split(f"<!-- {tag}:begin -->")
            _, b = rest.split(f"<!-- {tag}:end -->")
            text = f"{a}<!-- {tag}:begin -->\n{body}\n<!-- {tag}:end -->{b}"
        wanted[prompts_md] = text
    themes_md = PAGES / "themes.md"
    if themes_md.exists():
        wanted[themes_md] = themes_page(themes_md.read_text())
    bad = 0
    for path, text in wanted.items():
        if check:
            if not path.exists() or path.read_text() != text:
                print(f"{path.relative_to(REPO)} differs from the catalog; run scripts/spec/build-theme-docs.py", file=sys.stderr)
                bad += 1
        else:
            path.write_text(text)
            print(f"wrote {path.relative_to(REPO)}")
    sys.exit(1 if bad else 0)


main()
