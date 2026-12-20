#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of workspace-theme@v1 (J-TH-01): schemas, catalog, fixtures, goldens and traceability.

Usage: check-theme-fixtures.py [--v0]

* every schema is Draft 2020-12 with the $id of this version;
* the catalog validates, counts and derivations hold, the contrast audit is recomputed independently;
* every fixture of fixtures/INDEX.json validates (valid) or is rejected (invalid), also against frozen schemas;
* goldens equal workspace_theme_reference.py (build-theme-goldens.py --check);
* requirements, journeys, v0Mapping and gaps cite each other consistently;
* with --v0 (or where origin/lts/v0 exists) the catalog is regenerated from the v0 sources and compared (J-TH-02).
Exits non-zero on any difference.
"""
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from spec_paths import frozen_path, REPO, WORKSPACE_THEME as ROOT, SCRIPTS
import workspace_theme_reference as ref

problems: list[str] = []


def fail(msg):
    problems.append(msg)


def load(p):
    return json.loads((ROOT / p).read_text())


# ---- registry of every schema in the repository (frozen ones are referenced by $id)
resources = []
for p in sorted((REPO / "docs" / "specs").glob("*/v*/schemas/*.json")):
    s = json.loads(p.read_text())
    if "$id" in s:
        resources.append((s["$id"], Resource.from_contents(s)))
registry = Registry().with_resources(resources)

BASE = "https://github.com/projectious-work/aibox/blob/main/spec/workspace-theme/v1/schemas/"
schemas = {}
for p in sorted((ROOT / "schemas").glob("*.schema.json")):
    s = json.loads(p.read_text())
    Draft202012Validator.check_schema(s)
    if s.get("$id") != BASE + p.name:
        fail(f"{p.name}: $id {s.get('$id')}")
    schemas[p.name.removesuffix(".schema.json")] = Draft202012Validator(s, format_checker=FormatChecker(), registry=registry)

I = load("interfaces.json")
themes = load("catalog/themes.json")
families = load("catalog/families.json")
prompts = load("catalog/prompts.json")
for name, doc, sch in (("themes", themes, "theme-catalog"), ("families", families, "family-table"), ("prompts", prompts, "prompt-presets")):
    errs = [e.message for e in schemas[sch].iter_errors(doc)]
    if errs:
        fail(f"catalog {name}: {errs[:2]}")

# ---- catalog facts
V = themes["variants"]
if len(V) != 82 or len({v["id"] for v in V}) != 82:
    fail("catalog: 82 unique variants required")
if len(families["families"]) != 37:
    fail("catalog: 37 families required")
if sum(v["mode"] == "dark" for v in V) != I["catalog"]["counts"]["darkVariants"] or sum(v["mode"] == "light" for v in V) != I["catalog"]["counts"]["lightVariants"]:
    fail("catalog: mode counts differ from interfaces.json")
cust = json.loads((REPO / "docs/specs/workspace-customization/v1/schemas/customization.schema.json").read_text())["properties"]["workspace"]["properties"]
if sorted(f["id"] for f in families["families"]) != sorted(cust["theme"]["enum"]):
    fail("families differ from the workspace-customization enumeration")
if [p["id"] for p in prompts["presets"]] != cust["prompt"]["enum"]:
    fail("prompt presets differ from the workspace-customization enumeration (order included)")
settings = json.loads((REPO / "docs/specs/settings-and-logging/v1/interfaces.json").read_text())
sv = [s for s in settings["settings"]["keys"] if s["key"] == "workspace.theme"][0]["values"]
if sorted(sv) != sorted(cust["theme"]["enum"]):
    fail("families differ from the settings key workspace.theme")
if set(ref.ROLES) != set(I["roles"]["decorationRoles"]) or len(ref.ROLES) != 35:
    fail("decoration roles differ")
for v in V:
    for k, rule in v["derived"].items():
        if rule.startswith("mix("):
            a, b, pc = re.match(r"mix\((\w+),(\w+),(\d+)\)", rule).groups()
            want = ref.mix(v["palette"][a], v["palette"][b], int(pc))
            if v["chrome"][k] != want:
                fail(f"{v['id']}: derived {k} {v['chrome'][k]} != {want}")
        elif rule == "accent_fill" and v["chrome"][k] != v["chrome"]["accent_fill"]:
            fail(f"{v['id']}: derived {k}")
reach = {row["expected"]["id"] for row in load("fixtures/selection/resolution-table.json")["rows"] if "expected" in row}
if reach != {v["id"] for v in V}:
    fail(f"reachable ids differ: {sorted({v['id'] for v in V} ^ reach)}")
for f in families["families"]:
    for mode, m in f["modes"].items():
        ids = {m["default"], *m["variants"].values()}
        for i in ids:
            if ref.VARIANTS[i]["family"] != f["id"] or ref.VARIANTS[i]["mode"] != mode:
                fail(f"family {f['id']}: {i} is not a {mode} variant of it")
if I["catalog"]["suspectPalettes"] != [v["id"] for v in V if "v0Suspect" in v]:
    fail("suspectPalettes differ")

# ---- contrast audit, recomputed independently of the model
def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _L(h):
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _ratio(a, b):
    x, y = sorted((_L(a), _L(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


gold = load("fixtures/accessibility/contrast.json")
_pairs = {"text.fg": ("fg", "bg"), "text.muted": ("muted", "bg"), "text.accent": ("accent", "bg"), "text.green": ("green", "bg"), "text.red": ("red", "bg"),
          "text.yellow": ("yellow", "bg"), "text.orange": ("orange", "bg"), "text.cyan": ("cyan", "bg"), "text.magenta": ("magenta", "bg"),
          "surface.step": ("surface", "bg"), "border.active": ("border_active", "bg"), "border.inactive": ("border_inactive", "bg"),
          "pane_inactive.text": ("pane_inactive_fg", "pane_inactive_bg"), "selection.step": ("selection_bg", "bg"), "status.text": ("fg", "surface"),
          "selection.text": ("selection_fg", "selection_bg"), "accent.ink": ("status_active_ink", "accent_fill"), "cursor.text": ("cursor_text", "cursor")}
from decimal import Decimal, ROUND_HALF_UP
for row, v in zip(gold["rows"], V):
    e = ref.effective(v)
    for name, (a_, b_) in _pairs.items():
        shown = float(Decimal(repr(_ratio(e[a_], e[b_]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if abs(shown - row["checks"][name]) > 0.0001:
            fail(f"{v['id']}: {name} ratio {shown} != {row['checks'][name]}")
for x in gold["exceptions"]:
    if x["exact"] >= x["floor"]:
        fail(f"exception {x} is not below its floor (the pass rule uses the exact ratio)")
if len(gold["exceptions"]) != I["accessibility"]["exceptions"]["count"]:
    fail("exception count differs from interfaces.json")
for v in V:
    f = v["id"]
    if v["family"] in ("contrast", "contrast-mono") and v["variant"] == "max" and (v["emphasisMin"] != "full" or v["noneAllowed"] is not False or v["contrastFloor"] != 12):
        fail(f"{f}: max rules")
    if v["family"] == "contrast-mono" and v["emphasisMin"] != "full" and v["variant"] != "max" and v["emphasisMin"] != "standard":
        fail(f"{f}: contrast-mono emphasisMin")
    if v["family"] == "mono" and v["contrastFloor"] != 4.5:
        fail(f"{f}: mono floor")

# ---- presets
for p in prompts["presets"]:
    t = (ROOT / "catalog" / p["template"]).read_text()
    ph = set(re.findall(r"\{\{(\w+)\}\}", t))
    if not ph <= set(prompts["placeholders"]):
        fail(f"{p['id']}: placeholders {ph - set(prompts['placeholders'])}")
    want = I["prompts"]["fontClasses"][p["id"]]
    got = ref.font_class(ref.fill(t, ref.effective(ref.VARIANTS["gruvbox-dark"]) | {}))
    if got != want:
        fail(f"{p['id']}: font class {got} != {want}")
if (ROOT / "catalog/presets/pastel.toml.tmpl").read_bytes() != (ROOT / "catalog/presets/powerline-pastel.toml.tmpl").read_bytes():
    fail("pastel and powerline-pastel templates differ")
import tomllib as _t
for p in prompts["presets"]:
    for vid in ("gruvbox-dark", "snazzy-light", "contrast-mono-dark-max"):
        for emph in ("standard", "none"):
            if vid == "contrast-mono-dark-max":
                if emph == "none":
                    continue
                emph = "full"
            out = ref.render({"choice": vid, "prompt": p["id"], "emphasis": emph, "signals": {"italic": True}})
            try:
                _t.loads(out["files"]["theme/starship.toml"])
                _t.loads(out["files"]["yazi/theme.toml"])
                json.loads(out["files"]["theme/lnav/configs/aibox/theme.json"])
            except Exception as e:  # noqa: BLE001
                fail(f"{p['id']}/{vid}/{emph}: {e}")
            if emph == "none" and re.search(r"\b(bold|italic|underline|dimmed|strikethrough) ", out["files"]["theme/starship.toml"]):
                fail(f"{p['id']}/{vid}: decoration word at none")

# ---- goldens equal the reference model
r = subprocess.run([sys.executable, str(SCRIPTS / "build-theme-goldens.py"), "--check"], capture_output=True, text=True, cwd=SCRIPTS)
if r.returncode:
    fail("goldens differ from the reference model: " + (r.stdout + r.stderr).strip()[:300])
for d in sorted((ROOT / "fixtures/render").glob("r*")):
    sums = json.loads((d / "sha256.json").read_text())
    for rel, h in sums.items():
        if ref.sha((d / "files" / rel).read_text()) != h:
            fail(f"{d.name}/{rel}: sha256")
    names = {str(p.relative_to(d / "files")) for p in (d / "files").rglob("*") if p.is_file()}
    if names != set(I["generation"]["themePart"]["files"]):
        fail(f"{d.name}: files differ from generation.themePart.files")
    if not (d / "files/tmux/palette.conf").read_text().count("set-environment -g AIBOX_THEME_ID"):
        fail(f"{d.name}: palette.conf")
    if re.search(r"bind-key|display-menu", (d / "files/tmux/palette.conf").read_text()):
        fail(f"{d.name}: palette.conf holds a binding (the chooser is a keymap row of terminal-workspace@v2)")
dg = load("fixtures/render/digests.json")["rows"]
if len(dg) != 164 or {x["id"] for x in dg} != {v["id"] for v in V}:
    fail("digests.json: every variant at two emphasis levels required")

# ---- fixtures
index = load("fixtures/INDEX.json")
on_disk = sorted(str(p.relative_to(ROOT / "fixtures")) for p in (ROOT / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
if on_disk != index["files"]:
    fail(f"INDEX.json differs from disk: {sorted(set(on_disk) ^ set(index['files']))[:5]}")
for group in index["validate"]:
    v = schemas[group["schema"]]
    for f in group["valid"]:
        errs = [e.message for e in v.iter_errors(load("fixtures/" + f))]
        if errs:
            fail(f"{f}: should be valid: {errs[0][:160]}")
    for f in group["invalid"]:
        if not list(v.iter_errors(load("fixtures/" + f))):
            fail(f"{f}: should be invalid")
    if not group["valid"]:
        fail(f"group {group['schema']} has no valid fixture")
gallery = load("fixtures/docs/gallery.json")
if gallery["count"] != 82 or len({e["id"] for e in gallery["entries"]}) != 82 or len(gallery["prompts"]) != 8:
    fail("gallery: 82 entries and 8 prompts required")
bad_render = load("fixtures/render/invalid-inputs.json")
for b in bad_render:
    try:
        ref.render(b["input"])
        fail("render accepted " + json.dumps(b["input"]))
    except ref.ThemeError as e:
        if e.code != b["error"]["code"]:
            fail("error code differs")
st = load("fixtures/status/marker-incompatible.json")
if not (st["rebuildRequired"] and all(s["state"] == "rebuild" for s in st["surfaces"].values())):
    fail("status/marker-incompatible.json: every surface must be rebuild")
st = load("fixtures/status/deselected.json")
if st["rebuildRequired"] or st["selection"] is not None or any(s["state"] != "unavailable" for s in st["surfaces"].values()):
    fail("status/deselected.json: no selection and every surface unavailable")
TW2 = REPO / "docs/specs/terminal-workspace/v2"
for row in json.loads((TW2 / "fixtures/refresh/theme-feature-match.json").read_text())["rows"]:
    sel, major = ref.feature_selects(row["reference"])
    if sel != row["selects"] or major != row["tagMajor"]:
        fail(f"theme-feature-match: {row['reference']}")
    if sel and row["compatibleWithMajor1"] != (major in (None, ref.COMPATIBLE_MAJOR)):
        fail(f"theme-feature-match compatibility: {row['reference']}")
for c in json.loads((TW2 / "fixtures/refresh/theme-cases.json").read_text())["cases"]:
    want = ref.theme_part_cases(c["selects"], c["marker"])
    if any(c[k] != want[k] for k in want):
        fail(f"theme-cases: {c['id']}")
for c in json.loads((TW2 / "fixtures/refresh/preview-cases.json").read_text())["cases"]:
    want = ref.preview_part_cases(c["marker"], c["selects"])
    if any(c[k] != want[k] for k in want) or c["yaziDirectory"] != bool(want["previewPartRendered"] or c["themePartRendered"]):
        fail(f"preview-cases: {c['id']}")
_yv = json.loads((TW2 / "fixtures/refresh/yazi-version-cases.json").read_text())
for c in _yv["parse"]:
    if ref.parse_yazi_version(c["output"]) != c["version"]:
        fail(f"yazi-version-cases parse: {c['output']!r}")
for c in _yv["compare"]:
    if ref.yazi_pin_matches(c["pin"], c["output"]) != c["matches"]:
        fail(f"yazi-version-cases compare: {c['pin']!r}")
for c in json.loads((TW2 / "fixtures/refresh/yazi-config-home-cases.json").read_text())["cases"]:
    want = ref.yazi_config_home(c["themePartRendered"], c["previewPartRendered"], c["nativeYazi"])
    if any(c[k] != want[k] for k in want) or (c["value"] is not None) != want["exported"]:
        fail(f"yazi-config-home-cases: {c['id']}")
if "YAZI_CONFIG_HOME" in (REPO / "docs/specs/workspace-theme/v1/catalog/consumers/env.sh.tmpl").read_text().replace("# Yazi: YAZI_CONFIG_HOME is exported by the login-shell hook", ""):
    fail("env.sh.tmpl must not export or unset YAZI_CONFIG_HOME (TW-291)")
# every fixture path that interfaces.json or journeys.md names must exist (review round 2 R15)
_txt = (ROOT / "interfaces.json").read_text() + (ROOT / "journeys.md").read_text() + (ROOT / "requirements.md").read_text()
for m in re.finditer(r"(?<![A-Za-z0-9_/.-])((?:spec/terminal-workspace/v2/)?fixtures/[A-Za-z0-9_./-]+\.(?:json|md|toml|sh|conf))", _txt):  # standards-v3-paths: keep (frozen text names spec/)
    rel = m.group(1)
    if "<" in rel or "*" in rel:
        continue
    if not (frozen_path(rel).is_file() if rel.startswith("spec/") else (ROOT / rel).is_file()):
        fail(f"named fixture does not exist: {rel}")
for c in load("fixtures/liveness/cases.json"):
    st_ = c["state"]
    if c["expected"]["rebuildRequired"] != ref.theme_part_cases(st_["featureSelected"], st_["markerState"])["rebuildRequired"]:
        fail(f"liveness {c['name']}: rebuildRequired differs from TW-194")
want_files = set(I["generation"]["themePart"]["files"])
tw_files = set(json.loads((TW2 / "interfaces.json").read_text())["files"]["themePart"])
if want_files != tw_files:
    fail("generation.themePart.files differ from terminal-workspace@v2 files.themePart")
# security: no unvalidated input reaches a file (spot check of the generator's closed sets)
for t in ("../x", "$(id)", "a;b", "a b", "X"):
    try:
        ref.chooser_menu({"themes": [t]})
        fail(f"chooser accepted theme id {t!r}")
    except ref.ThemeError:
        pass

# ---- traceability
req = (ROOT / "requirements.md").read_text()
jr = (ROOT / "journeys.md").read_text()
rows = re.findall(r"^\| (TH-\d{3}) \| .*? \| ([^|]*?) \| ((?:J-TH-\d+(?:, )?)+) \|$", req, re.M)
rid = [r_[0] for r_ in rows]
if len(set(rid)) != len(rid):
    fail("duplicate requirement IDs")
if len(rows) != len(re.findall(r"^\| TH-\d{3} \|", req, re.M)):
    fail("a requirement row does not parse")
jids = re.findall(r"^### (J-TH-\d+):", jr, re.M)
if len(set(jids)) != len(jids):
    fail("duplicate journey IDs")
covers = {}
for m in re.finditer(r"^### (J-TH-\d+):.*?^- \*\*Covers:\*\* (.*?)$", jr, re.M | re.S):
    covers[m.group(1)] = set(re.findall(r"TH-\d{3}", m.group(2)))
for r_ in rows:
    for j in r_[2].split(", "):
        if j not in covers:
            fail(f"{r_[0]} cites unknown journey {j}")
        elif r_[0] not in covers[j]:
            fail(f"{r_[0]} not in Covers of {j}")
for j, c in covers.items():
    for x in c:
        if x not in rid:
            fail(f"{j} covers unknown {x}")
        elif j not in [y for r_ in rows if r_[0] == x for y in r_[2].split(", ")]:
            fail(f"{j} covers {x} without Verified by")
if set(covers) != set(jids):
    fail("a journey has no Covers line")
used = set().union(*covers.values())
if used != set(rid):
    fail(f"requirements not covered: {sorted(set(rid) - used)}")
for x in re.findall(r"\bTH-\d{3}\b", json.dumps(I)):
    if x not in rid:
        fail(f"interfaces.json cites unknown {x}")
for row in I["v0Mapping"]["inventory"]:
    if row["disposition"] not in ("preserved", "changed", "dropped"):
        fail(f"{row['id']}: disposition")
    if row["disposition"] != "preserved" and not row.get("reason"):
        fail(f"{row['id']}: reason required")
    for x in row.get("requirements", []):
        if x not in rid:
            fail(f"{row['id']} cites unknown {x}")
    if not row.get("requirements"):
        fail(f"{row['id']}: no requirement")
if len({r_["id"] for r_ in I["v0Mapping"]["inventory"]}) != len(I["v0Mapping"]["inventory"]):
    fail("duplicate v0Mapping ids")
gap_ids = {g["id"] for g in I["gaps"]}
for g in re.findall(r"\(gap (G\d+)\)", req):
    if g not in gap_ids:
        fail(f"unknown gap {g}")
if "supersedes" in json.dumps(I) or "supersede" in req.lower():
    fail("no statement of a frozen version may be superseded from this specification (terminal-workspace@v2 carries the changes)")
qs = set(re.findall(r"\(Q(\d+)", req)) | set(re.findall(r"\bQ(\d+)\b", json.dumps(I)))
spec = tomllib.loads((ROOT / "SPEC.toml").read_text())
if spec["status"] == "draft":
    if (ROOT / "FREEZE.sha256").exists():
        fail("a draft has no FREEZE.sha256")
elif spec["status"] == "frozen":
    import hashlib
    _got = dict(reversed(l.split("  ", 1)) for l in (ROOT / "FREEZE.sha256").read_text().splitlines())
    _files = sorted(str(x.relative_to(ROOT)) for x in ROOT.rglob("*") if x.is_file() and x.name != "FREEZE.sha256")
    if sorted(_got) != _files or any(hashlib.sha256((ROOT / f).read_bytes()).hexdigest() != h for f, h in _got.items()):
        fail("FREEZE.sha256 does not match the frozen tree")
else:
    fail("status must be draft or frozen")
if not all(int(q) <= 18 for q in qs):
    fail(f"owner questions beyond Q18: {sorted(qs)}")
for ex in ("examples/customized/.devcontainer/devcontainer.json",):
    pass

# ---- v0 provenance (J-TH-02)
want_v0 = "--v0" in sys.argv or subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/lts/v0"], cwd=REPO, capture_output=True).returncode == 0
if want_v0:
    r = subprocess.run([sys.executable, str(SCRIPTS / "build-theme-catalog.py"), "--check"], capture_output=True, text=True, cwd=REPO)
    if r.returncode:
        fail("catalog differs from the v0 sources: " + (r.stdout + r.stderr).strip()[:300])
    src = themes["source"]
    for f in src["files"]:
        blob = subprocess.run(["git", "rev-parse", f"{src['ref']}:{f['path']}"], capture_output=True, text=True, cwd=REPO).stdout.strip()
        if blob != f["gitBlob"]:
            fail(f"v0 blob of {f['path']} changed")
    n = len(subprocess.run(["git", "ls-tree", "--name-only", src["ref"], "docs-site/static/img/themes/variants/"], capture_output=True, text=True, cwd=REPO).stdout.split())
    if n - 1 != 76:  # manifest.json is the extra file
        fail(f"v0 gallery screenshot count {n - 1} != 76")
else:
    print("note: origin/lts/v0 not found; provenance (J-TH-02) not run", file=sys.stderr)

if problems:
    print("\n".join(problems))
    sys.exit(1)
print(f"workspace-theme@v1: {len(rid)} requirements, {len(jids)} journeys, {len(schemas)} schemas, {len(index['files']) + 1} fixture files, {len(V)} variants, {len(families['families'])} families, {len(prompts['presets'])} presets ok")
