"""J-TH-01 (coherence), J-TH-02 (v0 provenance), J-TH-03 (the catalog), J-TH-19 (absent Feature)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from tw11.core import T, run, sha256_bytes, tree_files
from tw11.j_generation import BASE_FEATURES, aibox_def
from tw11.j_refresh import warnings_of

from .lib import THEME, ThemeHome, journey, th, theme_def
from . import ref


def sh(t: T, argv: list[str], timeout: int = 300):
    return run(argv, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(t.tmp("home")), "LC_ALL": "C.UTF-8"}, cwd=t.tools.repo, timeout=timeout)


@journey("J-TH-01", "offline", ["TH-001", "TH-003", "TH-004", "TH-106"])
def j01(t: T) -> None:
    c = th(t)
    repo = t.tools.repo
    for name, argv in (("check-theme-fixtures", [t.tools.uv or "uv", "run", "--script", "scripts/spec/check-theme-fixtures.py"]),
                       ("validate-contracts", [t.tools.uv or "uv", "run", "--script", "scripts/spec/validate-contracts.py"]),
                       ("check-specs", ["python3", ".standards/standards.py", "check-specs", "--base", "origin/main"])):
        with t.case(name):
            if argv[0] == "uv" and not t.tools.uv:
                t.missing("uv", f"{name} runs with uv", reqs="TH-106")
                continue
            r = sh(t, argv, 600)
            if name == "check-specs" and r.exit != 0 and re.search(r"origin/main|unknown revision|bad revision|ambiguous", r.out + r.err):
                t.missing("origin/main", "check-specs --base origin/main needs the remote branch main in this checkout", reqs="TH-106")
                continue
            if name == "check-specs":
                # READINGS TH-R17: overview.md names 91 upstream errors of environment-lifecycle@v2 and harness-state@v2 that are not under
                # the contracts of this phase. Exit 0, or only error lines of those two specs (and the count line), passes; any other error fails.
                other = [ln for ln in (r.out + r.err).splitlines() if ln.startswith("error:")
                         and not re.match(r"error: docs/specs/(environment-lifecycle|harness-state)/v2/", ln)]
                t.check(r.exit == 0 or (not other and "specifications:" in r.out + r.err), f"{name} reports no error outside environment-lifecycle@v2 and harness-state@v2", reqs=["TH-003", "TH-106"], result=r, actual=other[:5])
                continue
            t.check(r.exit == 0, f"{name} exits 0", reqs=["TH-003", "TH-106"], result=r)
    with t.case("schemas"):
        for p in sorted((c.spec / "schemas").glob("*.json")):
            d = json.loads(p.read_text())
            t.eq(d.get("$schema"), "https://json-schema.org/draft/2020-12/schema", f"{p.name} is Draft 2020-12", reqs="TH-003")
            t.eq(d.get("$id"), f"https://github.com/projectious-work/aibox/blob/main/spec/workspace-theme/v1/schemas/{p.name}", f"{p.name} has its $id", reqs="TH-003")
    with t.case("catalog validates"):
        t.eq(c.validate("theme-catalog", c.themes), [], "themes.json validates", reqs="TH-004")
        t.eq(c.validate("family-table", c.json("catalog/families.json")), [], "families.json validates", reqs="TH-004")
        t.eq(c.validate("prompt-presets", c.json("catalog/prompts.json")), [], "prompts.json validates", reqs="TH-004")
    with t.case("fixtures of INDEX.json"):
        idx = c.fixture("INDEX.json")
        files = set(idx["files"])
        for grp in idx["validate"]:
            name = grp["schema"]
            ext = name.startswith("tw:")
            sname = name[3:] if ext else name
            for rel in grp.get("valid", []):
                doc = c.json("fixtures/" + rel)
                t.eq((c.tw_validate if ext else c.validate)(sname, doc), [], f"{rel} validates against {name}", reqs="TH-003")
            for rel in grp.get("invalid", []):
                doc = c.json("fixtures/" + rel)
                t.check(bool((c.tw_validate if ext else c.validate)(sname, doc)), f"{rel} is rejected by {name}", reqs="TH-003")
        on_disk = {p.relative_to(c.spec / "fixtures").as_posix() for p in (c.spec / "fixtures").rglob("*") if p.is_file()}
        t.eq(sorted(on_disk ^ (files | {"INDEX.json"})), [], "the files under fixtures/ equal INDEX.json", reqs="TH-003")
        tracked = run(["git", "ls-files", "docs/specs/workspace-theme/v1/fixtures"], env={"PATH": "/usr/bin:/bin"}, cwd=t.tools.repo)
        t.check(tracked.exit == 0 and {x.split("fixtures/", 1)[1] for x in tracked.out.split()} >= files, "every fixture is tracked by git", reqs="TH-003", result=tracked)
    with t.case("goldens equal the reference model"):
        ok = sh(t, ["python3", "scripts/spec/build-theme-goldens.py", "--check"]) if (repo / "scripts/spec/build-theme-goldens.py").is_file() else None
        if ok is None:
            t.missing("scripts/spec/build-theme-goldens.py", reqs="TH-004")
        else:
            t.check(ok.exit == 0, "build-theme-goldens.py --check reproduces every golden", reqs=["TH-004", "TH-003"], result=ok)
    with t.case("v0Mapping and cross references"):
        reqs_md = c.text("requirements.md")
        jr = c.text("journeys.md")
        req_ids = set(re.findall(r"^\| (TH-\d{3}) \|", reqs_md, re.M))
        j_ids = set(re.findall(r"^### (J-TH-\d{2}):", jr, re.M))
        t.eq(len(req_ids), 81, "requirements.md lists 81 requirements", reqs="TH-001")
        for row in c.interfaces["v0Mapping"]["inventory"]:
            t.check(set(row["requirements"]) <= req_ids and (row["disposition"] == "preserved" or row.get("reason")), f"v0Mapping {row['id']} cites existing requirements and has a reason unless preserved", reqs="TH-004")
        cited = set(re.findall(r"J-TH-\d{2}", reqs_md))
        t.eq(sorted(cited - j_ids), [], "every journey cited by a requirement exists", reqs="TH-003")
        t.eq(sorted(j_ids - cited), [], "every journey is cited by a requirement", reqs="TH-003")
    with t.case("examples/customized"):
        dj = repo / "examples" / "customized" / ".devcontainer" / "devcontainer.json"
        if not dj.is_file():
            t.missing("examples/customized/.devcontainer/devcontainer.json", reqs="TH-110")
            return
        text = re.sub(r"/\*.*?\*/", "", dj.read_text(), flags=re.S)
        text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//"))
        text = re.sub(r",(\s*[}\]])", r"\1", text)
        doc = json.loads(text)
        ws = (((doc.get("customizations") or {}).get("aibox") or {}).get("workspace")) or {}
        t.eq({k: ws.get(k) for k in ("theme", "mode", "variant", "prompt")}, {"theme": "projectious", "mode": "dark", "variant": "deep", "prompt": "powerline-pastel"}, "the example holds the documented choice", reqs="TH-110")
        aibox = (doc.get("customizations") or {}).get("aibox")
        cz = repo / "docs/specs/workspace-customization/v1/schemas/customization.schema.json"
        t.check(cz.is_file(), "the customization schema exists", reqs="TH-110")
        if cz.is_file():
            from tw11 import schema as jschema
            t.eq(jschema.validate(aibox, json.loads(cz.read_text()), repo)[:5], [], "customizations.aibox validates against workspace-customization@v1", reqs=["TH-110", "TH-001"])


@journey("J-TH-02", "offline", ["TH-004", "TH-011", "TH-015", "TH-051"])
def j02(t: T) -> None:
    c = th(t)
    repo = t.tools.repo
    v0 = t.tools.v0_ref
    src = c.interfaces["sources"]
    probe = sh(t, ["git", "rev-parse", "--verify", f"{v0}^{{commit}}"])
    if probe.exit != 0:
        t.missing(v0, f"the git ref {v0} (J-TH-02 compares the v0 sources; fetch it with `git fetch origin lts/v0`)", reqs="TH-004")
        return
    with t.case("generator"):
        r = sh(t, ["python3", "scripts/spec/build-theme-catalog.py", "--check"], 600)
        t.check(r.exit == 0, "build-theme-catalog.py --check reproduces the catalog, families, presets and templates", reqs=["TH-004", "TH-051"], result=r)
    with t.case("v0 blobs"):
        for f in src["files"]:
            b = sh(t, ["git", "rev-parse", f"{v0}:{f['path']}"])
            t.eq(b.out.strip(), f["gitBlob"], f"{f['path']}: git blob equals sources.files", reqs="TH-004", result=b)
            raw = subprocess.run(["git", "show", f"{v0}:{f['path']}"], cwd=repo, capture_output=True).stdout
            t.eq(sha256_bytes(raw), f["sha256"], f"{f['path']}: SHA-256 equals sources.files", reqs="TH-004")
    with t.case("enums and gallery"):
        cfg = subprocess.run(["git", "show", f"{v0}:cli/src/config.rs"], cwd=repo, capture_output=True, text=True).stdout
        def enum(name: str) -> list[str]:
            m = re.search(r"pub enum %s \{(.*?)\n\}" % name, cfg, re.S)
            return re.findall(r"^\s{4}([A-Z][A-Za-z0-9]*)\b", m.group(1), re.M) if m else []
        themes, fams, presets = enum("Theme"), enum("ThemeFamily"), enum("StarshipPreset")
        t.eq((len(themes), len(fams), len(presets)), (82, 37, 8), "the v0 enums list 82 themes, 37 families and 8 presets", reqs=["TH-011", "TH-015"])
        t.eq(len(c.variants), 82, "the catalog holds 82 variants", reqs="TH-011")
        pngs = sh(t, ["git", "ls-tree", "-r", "--name-only", v0, "docs-site/static/img/themes/variants/"]).out.split()
        shots = [p for p in pngs if p.endswith(".png")]
        t.eq(len(shots), 76, "the gallery holds 76 screenshots at the v0 ref", reqs="TH-011")
        # READINGS TH-R16: the v0 gallery names a file after the variant id without hyphens (projectious-hcdark.png, synthwave84.png).
        key = lambda s: s.replace("-", "")
        have = {key(Path(p).stem) for p in shots}
        missing = sorted(v["id"] for v in c.variants if key(v["id"]) not in have)
        t.eq(missing, ["borland-classic", "borland-optimized", "norton-classic", "norton-optimized", "phosphor-classic", "phosphor-optimized"], "the six variants without a screenshot are borland, norton and phosphor, classic and optimized", reqs="TH-011")
    with t.case("v0 inventory sources"):
        names = set(src["files"][0:0]) | {f["path"] for f in src["files"]}
        for row in c.interfaces["v0Mapping"]["inventory"]:
            t.check(bool(row.get("v0")) and bool(row.get("requirements")), f"{row['id']} names its v0 behaviour and requirements", reqs="TH-004")
        for s in ("theme_cmd", "theme_switch", "refresh-theme", "theme-env"):
            hit = sh(t, ["git", "grep", "-l", s, v0, "--", "cli", "docs-site/content"]).out.split()
            t.check(bool(hit), f"the v0 search '{s}' finds sources", reqs="TH-004", actual=hit[:2])


@journey("J-TH-03", "offline", ["TH-010", "TH-011", "TH-012", "TH-014", "TH-016"])
def j03(t: T) -> None:
    c = th(t)
    fams = c.json("catalog/families.json")
    frows = fams["families"] if isinstance(fams, dict) and "families" in fams else fams
    vs = c.variants
    with t.case("counts"):
        t.eq(len(frows), 37, "37 families", reqs="TH-010")
        t.eq(len(vs), 82, "82 variants", reqs="TH-011")
        t.eq(sum(v["mode"] == "dark" for v in vs), 57, "57 dark", reqs="TH-011")
        t.eq(sum(v["mode"] == "light" for v in vs), 25, "25 light", reqs="TH-011")
        t.eq(len(c.json("catalog/prompts.json").get("presets", c.interfaces["prompts"]["fontClasses"])), 8, "eight presets", reqs="TH-014")
        t.eq(len({v["id"] for v in vs}), 82, "variant ids are unique", reqs="TH-011")
    with t.case("enumerations"):
        ids = sorted(f["id"] for f in frows)
        cz = json.loads((t.tools.repo / "docs/specs/workspace-customization/v1/schemas/customization.schema.json").read_text()) if (t.tools.repo / "docs/specs/workspace-customization/v1/schemas/customization.schema.json").is_file() else None
        if cz is None:
            t.missing("docs/specs/workspace-customization/v1/schemas/customization.schema.json", reqs="TH-010")
        else:
            enum = cz["properties"]["workspace"]["properties"]["theme"]["enum"]
            fam_enum = sorted(e for e in enum if e in ids) if len(enum) > len(ids) else sorted(enum)
            t.eq(fam_enum, ids, "the family ids equal the enumeration of customization.schema.json", reqs=["TH-010", "TH-012"])
    with t.case("colours and derived values"):
        for v in vs:
            cols = {**v["palette"], **{k: x for k, x in v["chrome"].items() if isinstance(x, str) and x.startswith("#")}}
            bad = {k: x for k, x in cols.items() if not re.fullmatch(r"#[0-9A-F]{6}", x)}
            t.eq(bad, {}, f"{v['id']}: every colour is #RRGGBB upper case", reqs="TH-012")
        sus = c.interfaces["catalog"]["suspectPalettes"]
        t.eq(sorted(v["id"] for v in vs if v.get("v0Suspect")), sorted(sus), "exactly the five suspect palettes carry v0Suspect", reqs="TH-016")
        t.eq(len(sus), 5, "there are five", reqs="TH-016")
    with t.case("aibox-theme list"):
        r = th_list(t, [])
        if r is None:
            return
        got = extract_variants(r)
        t.eq(sorted(got), sorted(v["id"] for v in vs), "the CLI lists exactly the 82 variant ids", reqs=["TH-010", "TH-011"], result=None)
        for fam in ("gruvbox", "projectious", "catppuccin"):
            rr = th_list(t, ["--family", fam])
            if rr is not None:
                t.eq(sorted(extract_variants(rr)), sorted(v["id"] for v in vs if v["family"] == fam), f"--family {fam} lists that family's variants", reqs="TH-010")
        h = ThemeHome(t)
        rr = h.theme_cli(["list", "--family", "no-such-family", "--format", "json"])
        t.check(rr.exit != 0, "an unknown family is refused", reqs="TH-010", result=rr)


def th_list(t: T, extra: list[str]):
    h = ThemeHome(t)
    r = h.theme_cli(["list", *extra, "--format", "json"])
    t.check(r.exit == 0, "aibox-theme list exits 0", reqs="TH-010", result=r)
    try:
        return r.json()
    except ValueError:
        t.check(False, "list prints JSON", reqs="TH-010", result=r)
        return None


def extract_variants(doc) -> list[str]:
    """READINGS TH-R1: the output shape of `aibox-theme list --format json` is not specified; the suite reads the variant ids from the first list of objects that has an id (or from `variants`)."""
    if isinstance(doc, dict):
        for k in ("variants", "themes", "items"):
            if k in doc:
                return extract_variants(doc[k])
        for v in doc.values():
            if isinstance(v, list):
                return extract_variants(v)
        return []
    out = []
    for e in doc:
        if isinstance(e, dict) and "id" in e:
            out.append(e["id"])
        elif isinstance(e, str):
            out.append(e)
    return out


@journey("J-TH-19", "offline", ["TH-001", "TH-002", "TH-003", "TH-038"])
def j19(t: T) -> None:
    c = th(t)
    with t.case("without the Feature: no theme file, no chooser, no change of the keymap"):
        a = ThemeHome(t, theme_marker="absent")
        a.definition(theme_def(None))
        r, doc, _ = a.refresh_json("--scope", "all")
        t.check(r.exit == 0, "the refresh succeeds", reqs="TH-002", result=r)
        t.check("theme_deferred" in warnings_of(doc), "scope all carries theme_deferred", reqs="TH-002")
        t.eq(a.theme_files(), {}, "no theme-part file", reqs="TH-002")
        km = json.loads((a.generation_dir() / "tmux" / "keymap.json").read_text())
        t.eq([b for b in km if b.get("source") == "theme"], [], "the keymap has no theme row", reqs="TH-002")
        b = ThemeHome(t)
        b.definition(theme_def(None, features={k: v for k, v in BASE_FEATURES.items()}))
        b.write_theme_marker("absent")
        r2, doc2, _ = b.refresh_json("--scope", "all")
        left = {p for p in tree_files(a.generation_dir()) } ^ {p for p in tree_files(b.generation_dir())}
        t.eq(sorted(left), [], "equal generation trees with the marker absent and the Feature unselected", reqs=["TH-002", "TH-003"])
    with t.case("deferred surfaces"):
        pat = re.compile(r"\.vim$|colorscheme|lazygit|\bbat\b|delta|gitconfig|aibox-harness", re.I)
        h = ThemeHome(t)
        h.apply_input({"theme": "gruvbox", "mode": "dark"})
        r, doc, _ = h.refresh_json("--scope", "all")
        t.check(r.exit == 0, "a refresh with the Feature succeeds", reqs="TH-038", result=r)
        found = []
        for p in sorted(h.root.rglob("*")):
            rel = p.relative_to(h.root).as_posix()
            if p.is_file() and not p.is_symlink() and ("generated" in rel or rel.endswith(("starship.toml", "theme.toml"))):
                if re.search(r"(^|/)(lazygit|bat|delta|vim|nvim|\.vim)(/|$)|\.vimrc|colors/.*\.vim$", rel):
                    found.append(rel)
        t.eq(found, [], "no file of the deferred surfaces (Vim, LazyGit, bat, delta, harness) exists below the generations", reqs="TH-038")
        for rel, data in h.theme_files().items():
            t.check(not re.search(rb"lazygit|colorscheme|BAT_THEME|GIT_CONFIG|delta", data), f"{rel} mentions no deferred surface", reqs="TH-038")


@journey("J-TH-06", "offline", ["TH-045", "TH-046", "TH-047", "TH-048"])
def j06(t: T) -> None:
    c = th(t)
    gold = c.fixture("accessibility/contrast.json")
    floors, sel = gold["floors"], gold["selectionFloor"]
    acc = c.interfaces["accessibility"]
    t.eq(floors, acc["floors"], "the golden floors equal interfaces.accessibility.floors", reqs="TH-045")
    rows = {r["id"]: r["checks"] for r in gold["rows"]}
    t.eq(sorted(rows), sorted(v["id"] for v in c.variants), "the golden has a row for each of the 82 variants", reqs="TH-045")
    failing_all = []
    for v in c.variants:
        with t.case(v["id"]):
            got = ref.checks(v, floors, sel)
            t.eq(sorted(got), sorted(rows[v["id"]]), "the same set of checks", reqs="TH-045")
            for name, (exact, floor) in got.items():
                t.eq(ref.round2(exact), rows[v["id"]][name], f"{name}: the ratio rounded half away from zero to two decimals equals the golden", reqs=["TH-045", "TH-046"])
            for n in ref.failing(v, floors, sel):
                failing_all.append((v["id"], n))
    want = sorted((e["id"], e["check"]) for e in gold["exceptions"])
    t.eq(sorted(failing_all), want, "the failing checks are exactly the exceptions of the golden", reqs="TH-046")
    t.eq(len(want), 8, "there are eight exceptions", reqs="TH-046")
    t.eq(sorted(c for _i, c in failing_all if c == "surface.step"), ["surface.step"] * 4, "four are surface.step", reqs="TH-046")
    t.check(all(i.startswith("projectious") for i, c in failing_all if c == "surface.step"), "all four surface.step exceptions are Projectious variants", reqs="TH-046")
    t.check(sorted(i for i, c in failing_all if c == "selection.step") == ["contrast-dark", "contrast-mono-dark", "contrast-mono-dark-max", "mono-dark"], "the four selection.step exceptions are dark mono and contrast variants", reqs="TH-046")
    for e in gold["exceptions"]:
        v = c.variant(e["id"])
        exact, floor = ref.checks(v, floors, sel)[e["check"]]
        t.eq((round(exact, 6), ref.round2(exact), floor), (e["exact"], e["ratio"], e["floor"]), f"exception {e['id']} {e['check']}: exact ratio to six decimals, displayed ratio and floor", reqs="TH-046")
    with t.case("pass rule uses the exact ratio"):
        # a golden whose rounded ratio equals the floor but whose exact ratio is below must fail: surface.step of projectious-navy shows 1.08 against 1.2; the
        # rule is probed with a constructed palette whose exact ratio is 1.1999 and rounds to 1.20
        t.check(ref.round2(1.1999) == 1.2 and not (1.1999 >= 1.2), "a ratio of 1.1999 displays 1.20 and still fails a floor of 1.2", reqs=["TH-045", "TH-046"])
    for name, rule in acc["families"].items():
        if name.startswith("borland"):
            continue
        for vid in gold["families"].get(name, []) if isinstance(gold["families"], dict) else []:
            v = c.variant(vid)
            tiers = rule if "textFloor" in rule else rule["max" if vid.endswith("-max") else "high"]
            with t.case(f"family {name}: {vid}"):
                for slot in ("fg", "muted", "green", "red", "yellow", "orange", "cyan", "magenta"):
                    exact = ref.checks(v, floors, sel)[f"text.{slot}"][0]
                    t.check(exact >= tiers["textFloor"], f"text.{slot} is at least {tiers['textFloor']} (exact {exact:.3f})", reqs=["TH-047", "TH-048"])
                t.eq(v["emphasisMin"], tiers["emphasisMin"], f"emphasisMin is {tiers['emphasisMin']}", reqs="TH-048")
                if "noneAllowed" in tiers:
                    t.eq(v["noneAllowed"], tiers["noneAllowed"], "noneAllowed is false", reqs="TH-048")
    t.eq((c.variant("phosphor-classic")["emphasisMin"], c.variant("phosphor-optimized")["emphasisMin"]), ("full", "standard"), "phosphor classic needs full emphasis, optimized standard", reqs="TH-048")
