#!/usr/bin/env python3
"""Write the goldens of spec/workspace-theme/v1/fixtures from workspace_theme_reference.py (J-TH-01).

Usage: build-theme-goldens.py [--check]
"""
import json
import sys
from pathlib import Path

import workspace_theme_reference as r
from spec_paths import WORKSPACE_THEME as ROOT

FX = ROOT / "fixtures"
CHECK = "--check" in sys.argv
out = {}


def put(rel, obj):
    out["fixtures/" + rel] = (obj if isinstance(obj, str) else json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


# 1. selection: the exhaustive resolution table and named cases
table = []
for fam in sorted(r.FAMILIES):
    names = sorted({k for m in r.FAMILIES[fam]["modes"].values() for k in m["variants"]})
    for mode in ("auto", "light", "dark"):
        for variant in [None] + names + ["no-such-variant"]:
            for fg in ((None, "0;15") if mode == "auto" else (None,)):
                row = {"family": fam, "mode": mode, "variant": variant}
                if fg:
                    row["colorfgbg"] = fg
                try:
                    s = r.resolve_selection(fam, mode, variant, fg)
                    row["expected"] = {k: s[k] for k in ("id", "effectiveMode", "modeSource", "variantApplied")}
                except r.ThemeError as e:
                    row["error"] = {"code": e.code}
                table.append(row)
put("selection/resolution-table.json", {"note": "every family x mode x variant (plus an unknown variant); auto rows are given without and with COLORFGBG 0;15 (light)", "rows": table})
reach = sorted({row["expected"]["id"] for row in table if "expected" in row})
put("selection/reachable.json", {"ids": reach, "count": len(reach), "unreachableByFamilySelection": sorted(set(r.VARIANTS) - set(reach))})

# 2. emphasis
em = []
for req in ("auto", "full", "standard", "minimal", "none"):
    for minimum in ("none", "standard", "full"):
        for nc in (False, True):
            for ti in (None, {"italic": True, "dim": True}, {"italic": False, "dim": True}):
                row = {"requested": req, "minimum": minimum, "noColor": nc, "terminfo": ti}
                try:
                    lv, raised = r.resolve_emphasis(req, minimum, nc, ti)
                    row["expected"] = {"level": lv, "raised": raised}
                except r.ThemeError as e:
                    row["error"] = {"code": e.code}
                em.append(row)
roles = {lv: {role: r.role_attrs(lv, role, {}) for role in r.ROLES} for lv in ("full", "standard", "minimal", "none")}
put("emphasis/cases.json", {"resolution": em, "roleAttributes": roles,
                            "overrideClamp": [{"level": lv, "override": {"code_comment": "italic underline strikethrough"}, "expected": r.role_attrs(lv, "code_comment", {"code_comment": "italic underline strikethrough"})} for lv in ("full", "standard", "minimal", "none")]})

# 3. accessibility
rows, failures = r.contrast_report()
put("accessibility/contrast.json", {"floors": r.THEMES["floors"], "selectionFloor": r.THEMES["selectionFloor"], "rows": rows, "exceptions": failures,
                                      "families": {fid: sorted(v["id"] for v in r.THEMES["variants"] if v["family"] == fid and v["emphasisMin"] != "none") for fid in ("mono", "contrast", "contrast-mono", "borland", "norton", "phosphor")}})

# 4. render goldens
CASES = {
    "r01-gruvbox-auto": {"theme": "gruvbox"},
    "r02-contrast-mono-max-nocolor": {"theme": "contrast-mono", "mode": "light", "variant": "max", "noColor": True},
    "r03-snazzy-plain-none": {"theme": "snazzy", "prompt": "plain", "emphasis": "none"},
    "r04-catppuccin-macchiato-arrow-overrides": {"theme": "catppuccin", "mode": "dark", "variant": "macchiato", "prompt": "arrow",
                                                  "overrides": {"code_comment": "italic dim", "status_error": "bold underline"}},
    "r05-projectious-deep-nerd-minimal": {"theme": "projectious", "variant": "deep", "mode": "dark", "prompt": "nerd-font", "emphasis": "auto",
                                           "terminfo": {"italic": False, "dim": True}},
    "r06-phosphor-classic-bracketed-chooser-off": {"theme": "phosphor", "variant": "classic", "prompt": "bracketed", "themeSwitch": {"enabled": False}},
    "r07-light-auto-colorfgbg": {"theme": "solarized", "mode": "auto", "colorfgbg": "0;15", "prompt": "pastel", "themeSwitch": {"prefix-key": "Y", "themes": ["nord", "solarized-light"], "include-mode-toggle": False, "confirm-restart-tuis": False}},
    "r08-choice-over-settings": {"theme": "gruvbox", "choice": "tokyo-night-storm", "prompt": "minimal"},
}
for name, inp in CASES.items():
    res = r.render(inp)
    put(f"render/{name}/input.json", inp)
    for rel, text in res["files"].items():
        put(f"render/{name}/files/{rel}", text)
    put(f"render/{name}/sha256.json", {rel: r.sha(text) for rel, text in sorted(res["files"].items())})
bad = [{"input": {"theme": "dracula", "mode": "light"}}, {"input": {"theme": "snazzy", "mode": "dark"}}, {"input": {"theme": "nope"}},
       {"input": {"theme": "gruvbox", "variant": "ocean", "mode": "dark"}}, {"input": {"theme": "gruvbox", "prompt": "fancy"}},
       {"input": {"theme": "contrast-mono", "variant": "max", "mode": "dark", "emphasis": "none"}},
       {"input": {"theme": "gruvbox", "overrides": {"code_nothing": "bold"}}}, {"input": {"theme": "gruvbox", "overrides": {"code_comment": "blink"}}},
       {"input": {"theme": "gruvbox", "emphasis": "loud"}}, {"input": {"theme": "gruvbox", "themeSwitch": {"themes": ["not-a-theme"]}}}]
for b in bad:
    try:
        r.render(b["input"])
        raise SystemExit("expected an error for " + json.dumps(b))
    except r.ThemeError as e:
        b["error"] = {"code": e.code}
put("render/invalid-inputs.json", bad)

# 5. chooser
put("chooser/cases.json", {"apply": [
    {"current": None, "action": "theme", "target": "dracula", "expected": r.choice_apply(None, "theme", "dracula")},
    {"current": None, "action": "theme", "target": "projectious-hc-light", "expected": r.choice_apply(None, "theme", "projectious-hc-light")},
    {"current": {"family": "gruvbox", "mode": "dark", "variant": None}, "action": "toggle", "expected": r.choice_apply({"family": "gruvbox", "mode": "dark", "variant": None}, "toggle")},
    {"current": {"family": "ayu", "mode": "light", "variant": None}, "action": "toggle", "expected": r.choice_apply({"family": "ayu", "mode": "light", "variant": None}, "toggle")},
    {"current": {"family": "nord", "mode": "dark", "variant": None}, "action": "toggle", "error": {"code": "invalid_input"}}],
    "menus": {"default": r.chooser_binding({}), "disabled": r.chooser_binding({"enabled": False}),
              "shortcutCollision": r.chooser_binding({"themes": ["dracula", "dracula-soft", "red"], "include-mode-toggle": True})}})

# 6. liveness and overrides
cases = []
for name, change, state in [
    ("theme-edit-live", "workspace.theme", {"featureInstalled": True, "featureSelected": True, "tmuxServer": True, "nativeOverrides": []}),
    ("prompt-edit-no-server", "workspace.prompt", {"featureInstalled": True, "featureSelected": True, "tmuxServer": False, "nativeOverrides": []}),
    ("native-starship-and-yazi", "workspace.prompt", {"featureInstalled": True, "featureSelected": True, "tmuxServer": True, "nativeOverrides": ["starship", "yazi"]}),
    ("feature-added-needs-rebuild", "features", {"featureInstalled": False, "featureSelected": True, "tmuxServer": True, "nativeOverrides": []}),
    ("feature-not-selected", "workspace.theme", {"featureInstalled": False, "featureSelected": False, "tmuxServer": True, "nativeOverrides": []}),
]:
    cases.append({"name": name, "change": change, "state": state, "expected": r.liveness(change, state)})
put("liveness/cases.json", cases)
oc = []
for name, existing in [("none", {}), ("starship-file", {"starship.toml": "file"}), ("yazi-dir-and-user-conf", {"yazi": "directory", "tmux/user.conf": "file"}),
                       ("starship-is-directory", {"starship.toml": "directory"}), ("starship-symlink", {"starship.toml": "symlink"}), ("lnav-config", {"lnav/config.json": "file"})]:
    oc.append({"name": name, "existing": existing, "expected": r.override_state(existing)})
put("overrides/cases.json", oc)

# 7. docs gallery plan
put("docs/gallery.json", {"schemaVersion": "aibox.theme-gallery/v1", "count": len(r.VARIANTS),
                           "entries": [{"id": v["id"], "family": v["family"], "mode": v["mode"], "variant": v["variant"], "minTextRatio": min(rr for n, rr, _ in r.contrast_checks(v) if n.startswith("text.")),
                                        "emphasisMin": v["emphasisMin"], "specimen": {k: r.effective(v)[k] for k in ("bg", "fg", "accent", "green", "red", "yellow", "orange", "cyan", "muted", "magenta")}} for v in r.THEMES["variants"]],
                           "prompts": [{"id": p["id"], "fontClass": r.font_class((r.CAT / p["template"]).read_text()), "lines": p["lines"]} for p in r.PROMPTS.values()]})


# 8. intent, choice, status, pins, evidence, results
put("intent/valid-demo.json", {"theme": "projectious", "mode": "dark", "variant": "deep", "prompt": "powerline-pastel", "emphasis": "auto",
                               "emphasis_overrides": {"code_comment": "italic dim"}, "tmux": {"theme_switch": {"themes": ["gruvbox-dark", "nord"], "prefix-key": "T"}}})
put("intent/valid-minimal.json", {"theme": "gruvbox"})
for name, doc in {"unknown-family": {"theme": "gruvbox-dark"}, "unknown-prompt": {"prompt": "pastel-powerline"}, "bad-role": {"emphasis_overrides": {"code_nothing": "bold"}},
                  "bad-attribute": {"emphasis_overrides": {"code_comment": "blink"}}, "null-value": {"variant": None}, "bad-emphasis": {"emphasis": "loud"},
                  "extra-key": {"theme": "gruvbox", "palette": {"bg": "#000000"}}, "bad-switch-theme": {"tmux": {"theme_switch": {"themes": ["Gruvbox Dark"]}}}}.items():
    put(f"intent/invalid/{name}.json", doc)
put("choice/valid.json", {"schemaVersion": "aibox.theme-choice/v1", "family": "tokyo-night", "mode": "dark", "variant": "storm"})
put("choice/invalid/auto-mode.json", {"schemaVersion": "aibox.theme-choice/v1", "family": "tokyo-night", "mode": "auto", "variant": None})
put("choice/invalid/extra.json", {"schemaVersion": "aibox.theme-choice/v1", "family": "nord", "mode": "dark", "variant": None, "note": "x"})


def status_doc(case, state, gen="3f9a1c7e5b20"):
    live = r.liveness("x", state)
    sel = r.render(case)["selection"] if live["renders"] else None
    ov = r.override_state({"starship.toml": "file"} if "starship" in state["nativeOverrides"] else {})
    surf = {}
    for k, v in live["surfaces"].items():
        o = ov.get(k, {"source": "generated", "rule": None, "path": None})
        surf[k] = {"state": v["state"], "source": o["source"], "rule": o["rule"], "path": o["path"]}
    return {"schemaVersion": "aibox.theme-status/v1", "installed": state["featureInstalled"], "featureVersion": "1.0.0" if state["featureInstalled"] else None,
            "generation": gen if live["renders"] else None, "selection": sel, "rebuildRequired": live["rebuildRequired"], "sessionRestartRequired": False, "surfaces": surf}


st = {"featureInstalled": True, "featureSelected": True, "tmuxServer": True, "nativeOverrides": []}
put("status/live.json", status_doc({"theme": "projectious", "mode": "dark", "variant": "deep", "prompt": "powerline-pastel"}, st))
put("status/native-starship.json", status_doc({"theme": "gruvbox"}, {**st, "nativeOverrides": ["starship"]}))
put("status/rebuild.json", status_doc({"theme": "gruvbox"}, {"featureInstalled": False, "featureSelected": True, "tmuxServer": True, "nativeOverrides": []}))
put("delivery/pins.draft.json", {"schemaVersion": "aibox.theme-pins/v1", "items": [{"name": "starship", "kind": "release-archive", "source": "producer release archive, linux amd64 and arm64 (musl builds): confirm the repository and the asset names", "version": None,
      "status": "unverified", "check": "at the Feature build: download the archive for amd64 and arm64, compare each SHA-256 with the checksum the producer publishes, record version and both digests; set status verified", "sha256": {"amd64": None, "arm64": None}}]})
put("delivery/invalid/verified-with-null.json", {"schemaVersion": "aibox.theme-pins/v1", "items": [{"name": "starship", "kind": "release-archive", "source": "x", "version": None, "status": "verified", "check": "x", "sha256": {"amd64": None, "arm64": None}}]})
put("delivery/invalid/unknown-item.json", {"schemaVersion": "aibox.theme-pins/v1", "items": [{"name": "yazi", "kind": "release-archive", "source": "x", "status": "unverified", "check": "x"}]})
ev = {"schemaVersion": "aibox.workspace-theme-evidence/v1", "journey": "J-TH-30", "commit": "0" * 40, "host": {"os": "linux", "arch": "amd64", "engine": "docker", "tmuxVersion": "3.5a", "disposable": True},
      "terminal": {"id": "ghostty", "version": "1.2.0"}, "results": {"paletteVisible": True, "promptChanged": True, "rebuildTruthful": True}, "counts": {"surfacesChecked": 5}}
put("evidence/host-evidence.example.json", ev)
put("evidence/invalid/not-disposable.json", {**ev, "host": {**ev["host"], "disposable": False}})
put("evidence/invalid/free-text.json", {**ev, "results": {"note": "looked fine"}})
put("evidence/invalid/extra-member.json", {**ev, "screenshot": "x.png"})
base_result = {"schemaVersion": "aibox.operation-result/v1", "operation": "refresh_workspace", "requestId": "refresh-12", "actors": {"initiator": "cli", "executor": "aibox"}, "outcome": "succeeded",
               "changedResources": [], "warnings": [], "evidence": ["operation-record:refresh-12"], "target": {"scope": "local", "workspaceRoot": "/ROOT"},
               "inputDigest": "sha256:" + "0" * 64}
g = "aibox/generated/3f9a1c7e5b20/"
put("results/refresh-theme-succeeded.json", {**base_result, "data": {"changedFiles": sorted([g + "manifest.json", g + "theme/env.sh", g + "theme/lnav/configs/aibox/theme.json", g + "theme/selection.json", g + "theme/starship.toml", g + "theme/yazi/theme.toml", g + "tmux/palette.conf", g + "tmux/powerkit-theme.sh", g + "tmux/tmux.conf"]), "rebuildRequired": False, "sessionRestartRequired": False}})
put("results/refresh-theme-rebuild-required.json", {**base_result, "requestId": "refresh-13", "evidence": ["operation-record:refresh-13"], "data": {"changedFiles": [], "rebuildRequired": True, "sessionRestartRequired": False}})
put("results/refresh-theme-no-change.json", {**base_result, "requestId": "refresh-14", "evidence": ["operation-record:refresh-14"], "outcome": "no_change", "data": {"changedFiles": [], "rebuildRequired": False, "sessionRestartRequired": False}})
put("results/invalid/extra-data-member.json", {**base_result, "data": {"changedFiles": [], "rebuildRequired": False, "sessionRestartRequired": False, "surfaces": {}}})

rels = sorted(k[len("fixtures/"):] for k in out)
def grp(schema, valid, invalid=()):
    return {"schema": schema, "valid": sorted(valid), "invalid": sorted(invalid)}
def under(prefix, suffix=""):
    return [x for x in rels if x.startswith(prefix) and x.endswith(suffix)]
index = {"description": "Inventory of the fixtures of workspace-theme@v1; validated by scripts/spec/check-theme-fixtures.py (J-TH-01). Goldens are computed by scripts/spec/workspace_theme_reference.py and written by scripts/spec/build-theme-goldens.py.",
         "files": rels,
         "validate": [
             grp("intent", [x for x in under("intent/") if "invalid" not in x], under("intent/invalid/")),
             grp("render-input", [x for x in rels if x.startswith("render/") and x.endswith("/input.json")]),
             grp("selection-record", [x for x in rels if x.endswith("/files/theme/selection.json")]),
             grp("theme-choice", ["choice/valid.json"], under("choice/invalid/")),
             grp("theme-status", under("status/")),
             grp("pins", ["delivery/pins.draft.json"], under("delivery/invalid/")),
             grp("host-evidence", ["evidence/host-evidence.example.json"], under("evidence/invalid/")),
             grp("terminal-workspace:local-operation-result", [x for x in under("results/") if "invalid" not in x], under("results/invalid/"))]}
out["fixtures/INDEX.json"] = json.dumps(index, indent=2) + "\n"

bad_files = []
for rel, text in out.items():
    p = ROOT / rel
    if CHECK:
        if not p.exists() or p.read_text() != text:
            bad_files.append(rel)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
if CHECK:
    if bad_files:
        print("goldens differ:", bad_files[:5])
        sys.exit(1)
else:
    print(len(out), "golden files")
