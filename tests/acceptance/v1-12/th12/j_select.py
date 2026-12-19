"""J-TH-04 (selection), J-TH-05 (emphasis and decoration roles) and J-TH-16 (invalid input is refused first)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from tw11 import mcp
from tw11.core import T, canon, tree_files
from tw11.refresh_lib import input_digest

from .lib import FEAT, THEME, ThemeHome, ThTools, journey, refusal, theme_def, th


def sel(h: ThemeHome) -> dict | None:
    p = h.generation_dir() / "theme" / "selection.json"
    return json.loads(p.read_text()) if p.is_file() else None


def refresh(h: ThemeHome, *extra: str):
    return h.refresh_json("--scope", "tmux", *extra)


def row_home(t: T, h: ThemeHome | None) -> ThemeHome:
    return h or ThemeHome(t)


@journey("J-TH-04", "offline", ["TH-005", "TH-013", "TH-020", "TH-021", "TH-022", "TH-023", "TH-024", "TH-026", "TH-053"])
def j04(t: T) -> None:
    """J-TH-04: the resolution table, the default, legacy names, the layers and the choice file."""
    c = th(t)
    table = c.fixture("selection/resolution-table.json")["rows"]
    reach = c.fixture("selection/reachable.json")
    reached: set[str] = set()
    h = ThemeHome(t)
    for i, row in enumerate(table):
        label = f"row {i}: {row['family']}/{row['mode']}/{row['variant']}/{row.get('colorfgbg')}"
        with t.case(label):
            inp = {"theme": row["family"], "mode": row["mode"], "signals": {"colorfgbg": row.get("colorfgbg"), "italic": True}}
            if row["variant"] is not None:
                inp["variant"] = row["variant"]
            h.apply_input(inp)
            r, doc, rid = refresh(h)
            if "error" in row:
                ok, msg = refusal(doc, r)
                t.check(ok, "refused with invalid_input", reqs=["TH-022", "TH-024"], result=r)
                low = msg.lower()
                key = "variant" if row["variant"] is not None and row["mode"] != "light" or (row["variant"] and not _mode_missing(c, row)) else "mode"
                t.check(key in low or "theme" in low, f"the message names the key ({key})", reqs=["TH-020"], actual=msg)
                avail = _available(c, row, key)
                if avail:
                    t.check(any(a in msg for a in avail), "the message lists the available values", reqs=["TH-020", "TH-022"], expected=avail, actual=msg)
            else:
                t.check(r.exit == 0 and doc is not None and doc.get("outcome") in ("succeeded", "no_change"), "the refresh succeeds", reqs="TH-022", result=r)
                s = sel(h) or {}
                e = row["expected"]
                t.eq({k: s.get(k) for k in ("id", "effectiveMode", "modeSource", "variantApplied")}, e, "selection.json equals the golden row", reqs=["TH-022", "TH-023", "TH-024"])
                reached.add(e["id"])
    t.eq(sorted(reached), sorted(reach["ids"]), "every catalog id (82) is reached by exactly the rows", reqs="TH-013")
    t.eq(len(reach["ids"]), 82, "82 reachable ids", reqs="TH-013")
    with t.case("legacy and alias names"):
        for bad, key in (("ayu-dark", "theme"), ("catppuccin-mocha", "theme"), ("nope", "theme")):
            h.apply_input({"theme": bad})
            r, doc, _ = refresh(h)
            ok, msg = refusal(doc, r)
            t.check(ok, f"theme {bad} is refused with invalid_input", reqs=["TH-026", "TH-020"], result=r)
            t.check(f"workspace.{key}" in msg and "gruvbox" in msg, f"the message for {bad} names the key and the available values", reqs="TH-020", actual=msg)
        h.apply_input({"theme": "gruvbox", "prompt": "pastel-powerline"})
        r, doc, _ = refresh(h)
        t.check(refusal(doc, r)[0], "prompt pastel-powerline is refused", reqs="TH-053", result=r)
    with t.case("default selection"):
        h2 = ThemeHome(t)
        h2.write_signals(None, False, True)
        h2.definition(theme_def(None))
        r, doc, _ = refresh(h2)
        t.check(r.exit == 0, "a project with the Feature and no theme setting refreshes", reqs="TH-021", result=r)
        s = sel(h2) or {}
        t.eq({k: s.get(k) for k in ("family", "mode", "prompt", "emphasis", "from")}, {"family": "gruvbox", "mode": "auto", "prompt": "default", "emphasis": "standard", "from": "settings"},
             "default: gruvbox, auto, default, standard", reqs="TH-021")
    with t.case("layers (cases r08, r09)"):
        for case in ("r08-choice-over-project-settings", "r09-environment-over-choice"):
            inp = json.loads((c.path("fixtures/render") / case / "input.json").read_text())
            h3 = ThemeHome(t)
            h3.apply_input(inp)
            r, doc, _ = refresh(h3)
            t.check(r.exit == 0, f"{case}: refresh succeeds", reqs="TH-025", result=r)
            gold = json.loads((c.path("fixtures/render") / case / "files/theme/selection.json").read_text())
            t.eq(sel(h3), gold, f"{case}: selection.json equals the golden (from {gold['from']})", reqs=["TH-025", "TH-022"])
    with t.case("recorded signal, not the environment"):
        h4 = ThemeHome(t)
        h4.apply_input({"theme": "solarized", "mode": "auto", "signals": {"colorfgbg": "0;15", "italic": True}})
        r, _doc, _ = h4.refresh_json("--scope", "tmux", extra_env={"COLORFGBG": "15;0", "NO_COLOR": "1", "AIBOX_HOST_THEME_MODE": "dark"})
        s = sel(h4) or {}
        t.eq((s.get("effectiveMode"), s.get("modeSource")), ("light", "terminal_signal"), "the recorded signal decides; COLORFGBG, NO_COLOR and AIBOX_HOST_THEME_MODE of the process change nothing", reqs=["TH-023"], result=r)
        t.eq((s.get("signals") or {}).get("noColor"), False, "NO_COLOR of the process is not read", reqs="TH-023")


def _mode_missing(c, row) -> bool:
    fam = next(f for f in c.json("catalog/families.json")["families"] if f["id"] == row["family"])
    return row["mode"] not in fam["modes"] and row["mode"] != "auto"


def _available(c, row, key) -> list[str]:
    fam = next(f for f in c.json("catalog/families.json")["families"] if f["id"] == row["family"])
    if key == "mode" or _mode_missing(c, row):
        return list(fam["modes"])
    mode = row["mode"] if row["mode"] in fam["modes"] else next(iter(fam["modes"]))
    return list(fam["modes"][mode]["variants"])


@journey("J-TH-05", "offline", ["TH-040", "TH-041", "TH-042", "TH-043", "TH-044", "TH-048", "TH-084"])
def j05(t: T) -> None:
    """J-TH-05: emphasis resolution, minima, noColor, override clamping and refusal of unknown roles and attributes."""
    c = th(t)
    cases = c.fixture("emphasis/cases.json")
    by_min = {"none": ("gruvbox", "dark", None), "standard": ("mono", "dark", None), "full": ("contrast-mono", "dark", "max")}
    h = ThemeHome(t)
    for i, row in enumerate(cases["resolution"]):
        with t.case(f"resolution {i}: {row['requested']} min {row['minimum']} noColor {row['noColor']} italic {row['italic']}"):
            fam, mode, var = by_min[row["minimum"]]
            inp = {"theme": fam, "mode": mode, "emphasis": row["requested"], "signals": {"noColor": row["noColor"], "italic": row["italic"]}}
            if var:
                inp["variant"] = var
            h.apply_input(inp)
            r, doc, _ = refresh(h)
            if "error" in row:
                t.check(refusal(doc, r)[0], "refused with invalid_input", reqs=["TH-043"], result=r)
            else:
                t.check(r.exit == 0, "the refresh succeeds", reqs=["TH-040", "TH-043"], result=r)
                s = sel(h) or {}
                t.eq((s.get("emphasis"), s.get("emphasisRaised")), (row["expected"]["level"], row["expected"]["raised"]), "level and raised equal the golden", reqs=["TH-040", "TH-043", "TH-044"])
    with t.case("noneAllowed false refuses none even for the minimum full"):
        for vid in ("contrast-dark-max", "contrast-mono-light-max"):
            v = c.variant(vid)
            h.apply_input({"theme": v["family"], "mode": v["mode"], "variant": v["variant"], "emphasis": "none"})
            r, doc, _ = refresh(h)
            t.check(refusal(doc, r)[0], f"{vid}: none is refused", reqs="TH-043", result=r)
    with t.case("phosphor-classic (minimum full, none allowed): none is refused by the minimum"):
        v = c.variant("phosphor-classic")
        h.apply_input({"theme": v["family"], "mode": v["mode"], "variant": v["variant"], "emphasis": "none"})
        r, doc, _ = refresh(h)
        t.check(refusal(doc, r)[0], "emphasis none below the variant minimum is refused", reqs="TH-043", result=r)
    # TH-041, TH-084: the override is clamped to the level; render(level, O) must equal render(level, clamped O) (the clamp is idempotent) and, at
    # the level none, equal render without overrides ("none disables the overrides").
    for row in cases["overrideClamp"]:
        with t.case(f"clamp at {row['level']}"):
            base = {"theme": "gruvbox", "mode": "dark", "emphasis": row["level"], "signals": {"italic": True}}
            outs = []
            variants = [{**base, "overrides": row["override"]}]
            variants.append({**base, "overrides": {k: row["expected"] for k in row["override"]}} if row["expected"] else dict(base))
            for inp in variants:
                h.apply_input(inp)
                r, doc, _ = refresh(h)
                t.check(r.exit == 0, "the refresh succeeds", reqs=["TH-041", "TH-084"], result=r)
                files = h.theme_files()
                files.pop("theme/selection.json", None)
                outs.append(files)
            t.check(bool(outs[0]) and outs[0] == outs[1], "the clamped override renders the same files as its clamped value" if row["expected"] else "at the level none the overrides are disabled", reqs=["TH-041", "TH-084", "TH-042"])
    with t.case("an override is applied over the authored attribute"):
        base = {"theme": "gruvbox", "mode": "dark", "emphasis": "full"}
        h.apply_input(base)
        refresh(h)
        plain = h.theme_files()
        h.apply_input({**base, "overrides": {"code_comment": "bold"}})
        r, doc, _ = refresh(h)
        t.check(r.exit == 0 and h.theme_files() != plain, "emphasis_overrides change the rendered files (project level override, TH-084)", reqs="TH-084", result=r)
        s = sel(h) or {}
        t.eq(s.get("emphasisOverrides"), {"code_comment": "bold"}, "selection.json records the overrides", reqs="TH-084")
    with t.case("unknown roles and attributes"):
        for ov in ({"code_nothing": "bold"}, {"code_comment": "blink"}, {"code_comment": "bold bold2"}):
            h.apply_input({"theme": "gruvbox", "overrides": ov})
            r, doc, _ = refresh(h)
            t.check(refusal(doc, r)[0], f"{ov} is refused with invalid_input", reqs="TH-042", result=r)
    with t.case("noColor keeps decoration (case r02)"):
        h.apply_input({"theme": "gruvbox", "mode": "dark", "signals": {"noColor": True, "italic": True}})
        r, doc, _ = refresh(h)
        s = sel(h) or {}
        t.eq((s.get("emphasis"), (s.get("signals") or {}).get("noColor")), ("standard", True), "noColor: auto is standard, never none", reqs=["TH-044"], result=r)
        tm = (h.generation_dir() / "tmux" / "palette.conf").read_text() if (h.generation_dir() / "tmux" / "palette.conf").is_file() else ""
        t.check("#" in tm, "the palette colours of tmux are kept under NO_COLOR", reqs="TH-044")
        env = (h.generation_dir() / "theme" / "env.sh").read_text() if (h.generation_dir() / "theme" / "env.sh").is_file() else ""
        t.check(bool(env), "env.sh exists", reqs="TH-044")
    with t.case("shared colours are told apart by decoration (TH-048)"):
        for vid in ("mono-dark", "contrast-mono-dark-max", "phosphor-classic"):
            v = c.variant(vid)
            t.check(bool(v.get("attributes")), f"{vid} defines the attributes that tell its roles apart", reqs="TH-048", actual=list(v.get("attributes", {}))[:4])
            for lvl in ("standard", "full"):
                inp = {"theme": v["family"], "mode": v["mode"], "emphasis": lvl, **({"variant": v["variant"]} if v["variant"] else {})}
                h.apply_input(inp)
                r, doc, _ = refresh(h)
                if lvl == "standard" and v["emphasisMin"] == "full":
                    t.check(refusal(doc, r)[0], f"{vid}: standard is below the minimum", reqs="TH-043", result=r)
                    continue
                y = h.generation_dir() / "yazi" / "theme.toml"
                body = y.read_text() if y.is_file() else ""
                t.check(any(a in body for a in ("bold", "italic", "underline", "dim", "reversed", "crossed")) , f"{vid} at {lvl}: decoration attributes are present in the Yazi file", reqs=["TH-048", "TH-044"], result=r)


@journey("J-TH-16", "offline", ["TH-005", "TH-020", "TH-037", "TH-042", "TH-053", "TH-069", "TH-093"])
def j16(t: T) -> None:
    """J-TH-16: invalid intents are refused before any change, through the CLI and through MCP."""
    c = th(t)
    invalid = sorted((c.path("fixtures/intent/invalid")).glob("*.json"))
    rows = c.fixture("render/invalid-inputs.json")
    cases = [(p.name, json.loads(p.read_text()), "intent") for p in invalid] + [(f"render row {i}", r["input"], "render") for i, r in enumerate(rows)]
    cases += [(f"injected {k}", {"theme": "gruvbox", k: v}, "intent") for k, v in
              (("prompt", "default\"; rm -rf /"), ("emphasis", "$(id)"), ("variant", "`id`"), ("mode", "dark\nbold"), ("theme", "../../x"))]
    cases += [("injected prefix-key", {"theme": "gruvbox", "themeSwitch": {"prefix-key": "T;run-shell x"}}, "render"),
              ("injected theme id", {"theme": "gruvbox", "themeSwitch": {"themes": ["nord'; id #{x}"]}}, "render"),
              ("too many themes", {"theme": "gruvbox", "themeSwitch": {"themes": [f"nord" for _ in range(33)]}}, "render"),
              ("duplicate themes", {"theme": "gruvbox", "themeSwitch": {"themes": ["nord", "nord"]}}, "render"),
              ("two-key prefix", {"theme": "gruvbox", "themeSwitch": {"prefix-key": "TT"}}, "render")]
    for name, body, kind in cases:
        with t.case(name):
            h = ThemeHome(t)
            if kind == "render":
                h.apply_input({k: v for k, v in body.items() if k != "note"})
            else:  # the raw object of customizations.aibox.workspace, exactly as the fixture has it (extra keys and nulls included)
                h.write_signals(None, False, True)
                h.definition(theme_def({k: v for k, v in body.items() if k != "note"}))
            before = tree_files(h.root / "home")
            r, doc, rid = refresh(h)
            ok, msg = refusal(doc, r)
            t.check(ok, "the CLI refuses with invalid_input", reqs=["TH-020", "TH-037", "TH-069", "TH-093"], result=r)
            t.check(r.exit == 2, "the exit status is 2", reqs=["TH-020"], actual=r.exit)
            after = tree_files(h.root / "home")
            gens = [k for k in after if k.startswith(".config/aibox/generated/")]
            t.eq({k: v for k, v in after.items() if k not in before and "local-operations" not in k and "logs" not in k}, {}, "no file was created (no partial generation)", reqs=["TH-069"])
            t.check(not gens, "no generation exists", reqs=["TH-069"], actual=gens[:3])
            cl = mcp.Client([h.exe("aibox"), "mcp", "serve", "--context", "local"], h.env(), str(h.project))
            try:
                reply = cl.call("refresh_workspace", {"requestId": h.rid("m"), "projectRoot": str(h.project), "scope": "tmux", "expectedInputDigest": input_digest(h) or "sha256:" + "0" * 64})
            finally:
                cl.close()
            res = mcp.structured(reply) if "result" in reply else None
            ok2 = bool(res and (res.get("error") or {}).get("code") == "invalid_input") or (reply.get("error") or {}).get("data", {}).get("code") == "invalid_input"
            t.check(ok2, "the MCP server refuses as well", reqs=["TH-020", "TH-069"], actual=str(reply)[:300])
            if msg:
                t.check(any(k in msg for k in ("theme", "mode", "variant", "prompt", "emphasis", "theme_switch", "emphasis_overrides", "prefix", "themes", "overrides", *body)), "the message names a key", reqs="TH-020", actual=msg)
