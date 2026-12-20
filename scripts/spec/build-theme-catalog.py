#!/usr/bin/env python3
"""Generate the data of docs/specs/workspace-theme/v1/catalog from the v0 line (J-TH-02).

Usage: build-theme-catalog.py [--ref COMMIT] [--check]

Reads, with `git show REF:PATH`, cli/assets/aibox-theme-corrections.toml,
cli/src/themes.rs and cli/src/config.rs, and writes catalog/themes.json,
catalog/families.json, catalog/prompts.json and catalog/presets/*.toml.tmpl.
With --check it compares instead of writing. Stdlib only.
"""
import hashlib, json, re, subprocess, sys, tomllib
from pathlib import Path

import v0_baseline

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "docs/specs/workspace-theme/v1/catalog"
REF = v0_baseline.COMMIT    # the recorded commit, not the moving tip
LABEL = "origin/lts/v0"
if "--ref" in sys.argv:
    REF = sys.argv[sys.argv.index("--ref") + 1]
CHECK = "--check" in sys.argv
SRC = ["cli/assets/aibox-theme-corrections.toml", "cli/src/themes.rs", "cli/src/config.rs"]


def show(p):
    return subprocess.run(["git", "show", f"{REF}:{p}"], cwd=REPO, check=True, capture_output=True).stdout


raw = {p: show(p) for p in SRC}
commit = subprocess.run(["git", "rev-parse", REF], cwd=REPO, check=True, capture_output=True, text=True).stdout.strip()
toml = tomllib.loads(raw[SRC[0]].decode())
themes_rs = raw[SRC[1]].decode()
config_rs = raw[SRC[2]].decode()

# --- legacy concrete names (Display of Theme) -------------------------------
legacy = dict(re.findall(r'Theme::(\w+) => write!\(f, "([a-z0-9-]+)"\)', config_rs))
# --- family table (theme_selection_capabilities) ------------------------------
SCHEMA_FAMILY = {"synthwave-84": "synthwave84", "vscode": "vs-code"}
V0_CONFIG_VARIANT = {  # concrete -> variant name accepted by `variant =`
}

rows = []
for rid, t in toml["themes"].items():
    ch = dict(t["chrome"])
    pal = {k: t[k] for k in ["bg", "fg", "accent", "green", "red", "yellow", "orange", "cyan", "muted"]}
    pal["magenta"] = t.get("magenta") or ch["magenta"]
    rows.append((rid, t, ch, pal))

# variant names as accepted by `variant =` (from the Rust resolver): None = family default of its mode
NAMED = {
    "AyuMirage": "mirage", "CatppuccinMacchiato": "macchiato", "CatppuccinFrappe": "frappe", "DraculaSoft": "soft",
    "GithubDarkDimmed": "dimmed", "GithubDarkHighContrast": "high-contrast-dark", "GithubLightHighContrast": "high-contrast-light",
    "KanagawaDragon": "dragon", "MaterialOcean": "ocean", "MaterialPalenight": "palenight", "MaterialDarker": "darker",
    "ProjectiousDeep": "deep", "ProjectiousHCDark": "high-contrast-dark", "ProjectiousHCLight": "high-contrast-light",
    "ContrastDarkMax": "max", "ContrastLightMax": "max", "ContrastMonoDarkMax": "max", "ContrastMonoLightMax": "max",
    "BorlandClassic": "classic", "NortonClassic": "classic", "PhosphorClassic": "classic",
    "RosePineMoon": "moon", "SlackOchin": "ochin", "TokyoNightStorm": "storm", "VitesseBlack": "black",
    "Projectious": "legacy",  # (Q2): v0 reaches it only by its legacy name `projectious`
}
# concrete themes that are the family default of their mode although they carry a variant word
NAMED_IS_DEFAULT = {"BorlandOptimized", "NortonOptimized", "PhosphorOptimized"}


def mix(p, s, pc):
    P = [int(p[i:i + 2], 16) for i in (1, 3, 5)]
    S = [int(s[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join("%02X" % ((a * pc + b * (100 - pc)) // 100) for a, b in zip(P, S))


variants = []
for rid, t, ch, pal in rows:
    derived = {}
    accent_fill = ch.get("accent_fill", pal["accent"])
    accent_text = ch.get("accent_text", pal["accent"])
    c = {}
    c["accent_text"] = accent_text
    c["accent_fill"] = accent_fill
    c["surface"] = ch["surface"]
    c["selection_bg"] = ch["selection_bg"]
    c["selection_fg"] = ch["selection_fg"]
    c["cursor"] = ch["cursor"]
    c["cursor_text"] = ch["cursor_text"]
    c["status_active_ink"] = ch["status_active_ink"]
    c["border_inactive"] = ch["border_inactive"]
    for k, rule in (("border_active", "accent_fill"),):
        if k in ch:
            c[k] = ch[k]
        else:
            c[k] = accent_fill; derived[k] = rule
    if "pane_inactive_bg" in ch and "pane_inactive_fg" in ch:
        c["pane_inactive_bg"], c["pane_inactive_fg"] = ch["pane_inactive_bg"], ch["pane_inactive_fg"]
    else:
        c["pane_inactive_bg"] = mix(pal["bg"], pal["muted"], 78); derived["pane_inactive_bg"] = "mix(bg,muted,78)"
        c["pane_inactive_fg"] = mix(pal["fg"], pal["muted"], 62); derived["pane_inactive_fg"] = "mix(fg,muted,62)"
    for k in ("diff_add_bg", "diff_del_bg", "diff_change_bg"):
        if k in ch:
            c[k] = ch[k]
    if "magenta" not in t:
        derived["magenta"] = "chrome.magenta"
    mode = t["mode"]
    var = NAMED.get(rid)
    family = SCHEMA_FAMILY.get(t["family"], t["family"])
    v = {
        "id": legacy[rid],
        "v0Name": rid,
        "family": family,
        "v0Family": t["family"],
        "mode": mode,
        "variant": None if (var is None or rid in NAMED_IS_DEFAULT) else var,
        "palette": pal,
        "chrome": c,
        "derived": derived,
        "attributes": t.get("attributes", {}),
        "emphasisMin": t.get("emphasis_min", "none"),
        "noneAllowed": t.get("emphasis_none_allowed", True),
        "contrastFloor": t.get("contrast_floor"),
        "contrastFloors": t.get("contrast_floors", {}),
    }
    if "suspect" in t:
        v["v0Suspect"] = t["suspect"]
    variants.append(v)

# families: modes and variants per mode (theme_selection_capabilities)
fam = {}
for v in variants:
    f = fam.setdefault(v["family"], {"id": v["family"], "v0Id": v["v0Family"], "modes": {}})
    m = f["modes"].setdefault(v["mode"], {"default": None, "variants": {}})
    if v["variant"] is None:
        # first default in file order wins except where a family has a navy-style default
        if m["default"] is None or v["v0Name"] in ("ProjectiousNavy",):
            m["default"] = v["id"]
        else:
            m["variants"].setdefault("high", v["id"]) if v["family"] in ("contrast", "contrast-mono") else None
    else:
        m["variants"][v["variant"]] = v["id"]
# families with an explicit default naming (contrast "high"; retro "optimized")
for v in variants:
    if v["family"] in ("contrast", "contrast-mono") and v["variant"] is None:
        fam[v["family"]]["modes"][v["mode"]]["variants"]["high"] = v["id"]
    if v["v0Name"] in NAMED_IS_DEFAULT:
        fam[v["family"]]["modes"][v["mode"]]["variants"]["optimized"] = v["id"]
    # contrast-mono high default: handled by the generic loop above
for f in fam.values():
    for m in f["modes"].values():
        if m["default"] is None and len(m["variants"]) == 1:
            m["default"] = next(iter(m["variants"].values()))  # slack light: ochin is the mode's only member
        m["variants"] = dict(sorted(m["variants"].items()))
famlist = sorted(fam.values(), key=lambda f: f["id"])
order = re.findall(r"ThemeFamily::(\w+)", "")  # keep deterministic alphabetical order

# --- prompt presets ---------------------------------------------------------
start = themes_rs.index("pub fn starship_config(")
end = themes_rs.index("pub fn starship_config_with_style(")
body = themes_rs[start:end]
arms = re.findall(r'StarshipPreset::([\w:| ]+?) => format!\(\s*r#"(.*?)"#\s*\)', body, re.S)
templates = {}
for names, text in arms:
    text = text.replace("{{", "\u0001").replace("}}", "\u0002")
    text = re.sub(r"\{(\w+)\}", r"{{\1}}", text).replace("\u0001", "{").replace("\u0002", "}")
    # the Rust text writes literal braces as doubled braces; placeholders become {{name}}
    for n in [x.strip().replace("StarshipPreset::", "") for x in names.split("|")]:
        templates[n] = text
PRESET_IDS = [("Default", "default"), ("Plain", "plain"), ("Minimal", "minimal"), ("NerdFont", "nerd-font"), ("Pastel", "pastel"),
              ("PastelPowerline", "powerline-pastel"), ("Bracketed", "bracketed"), ("Arrow", "arrow")]
assert set(templates) == {k for k, _ in PRESET_IDS}, sorted(templates)

final_templates = dict((pid, templates[rust]) for rust, pid in PRESET_IDS)
outputs = {}
outputs["themes.json"] = json.dumps({
    "schemaVersion": "aibox.theme-catalog/v1",
    "source": {"ref": LABEL, "commit": commit,
               "files": [{"path": p, "gitBlob": subprocess.run(["git", "rev-parse", f"{REF}:{p}"], cwd=REPO, capture_output=True, text=True).stdout.strip(),
                          "sha256": hashlib.sha256(raw[p]).hexdigest()} for p in SRC]},
    "floors": {k: v["min"] for k, v in toml["floors"].items()},
    "floorReasons": {k: v["reason"] for k, v in toml["floors"].items()},
    "selectionFloor": {"dark": toml["selection_floor"]["dark"], "light": toml["selection_floor"]["light"]},
    "v0Meta": {k: toml["meta"][k] for k in ("families", "variants", "canonical_corrections", "contrast_corrections", "failing_pairs_before", "failing_pairs_after")},
    "variants": variants}, indent=2, ensure_ascii=False) + "\n"
outputs["families.json"] = json.dumps({"schemaVersion": "aibox.theme-families/v1", "families": famlist}, indent=2) + "\n"
PRESET_ORDER = [i for _, i in PRESET_IDS]
for rust, pid in PRESET_IDS:
    outputs[f"presets/{pid}.toml.tmpl"] = final_templates[pid]

def rust_template(fn_start, marker):
    """The raw string of the first `format!(r#"..."#` after fn_start, placeholders as {{name}}."""
    i = themes_rs.index(fn_start)
    j = themes_rs.index('r#"', themes_rs.index(marker, i)) + 3
    k = themes_rs.index('"#', j)
    text = themes_rs[j:k].replace("{{", "\u0001").replace("}}", "\u0002")
    text = re.sub(r"\{(\w+)\}", r"{{\1}}", text)
    return text.replace("\u0001", "{").replace("\u0002", "}")


outputs["consumers/yazi.theme.toml.tmpl"] = rust_template("pub fn yazi_theme_with_style(", "format!(").replace("generated by aibox CLI", "generated by aibox refresh")
outputs["consumers/powerkit-theme.sh.tmpl"] = rust_template("pub fn tmux_powerkit_custom_theme_with_style(", "format!(").replace("generated by aibox CLI", "generated by aibox refresh").replace("re-run `aibox theme` to regenerate", "run `aibox refresh` to regenerate")
ok = True
for rel, text in outputs.items():
    p = OUT / rel
    if CHECK:
        if not p.exists() or p.read_text() != text:
            print("differs:", rel); ok = False
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
if CHECK:
    sys.exit(0 if ok else 1)
print(len(variants), "variants", len(famlist), "families", len(templates), "preset names")
