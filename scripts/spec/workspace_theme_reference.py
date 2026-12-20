"""Reference model of workspace-theme@v1 (stdlib only).

It computes, from docs/specs/workspace-theme/v1/catalog and the rules of interfaces.json,
every golden of the fixtures: selection, emphasis, contrast, rendered consumer
files, liveness and chooser menus. A Go implementation is compared to the goldens,
not to this code. Run `python3 workspace_theme_reference.py --write` to rewrite goldens.
"""
import hashlib
import json
import re
from pathlib import Path

from spec_paths import WORKSPACE_THEME as ROOT

CAT = ROOT / "catalog"
LEVELS = ["none", "minimal", "standard", "full"]  # order used by emphasisMin
ATTRS = ["bold", "italic", "dim", "underline", "strikethrough"]
ROLES = ["code_keyword", "code_type", "code_function", "code_string", "code_number", "code_operator", "code_comment",
         "code_decorator", "code_invalid", "code_deprecated", "diff_add", "diff_delete", "diff_change", "diff_emphasis",
         "diff_header", "diff_hunk", "status_error", "status_warning", "status_success", "status_info", "status_ok",
         "status_disabled", "active_foreground", "pane_active_foreground", "inactive_foreground",
         "pane_inactive_foreground", "border_active", "border_inactive", "search_match", "search_current", "git_modified",
         "git_staged", "git_untracked", "git_ignored", "git_conflicted"]
BOLD = {"code_keyword", "code_type", "code_invalid", "diff_emphasis", "diff_header", "status_error", "status_warning",
        "active_foreground", "pane_active_foreground", "search_current", "git_modified", "git_staged", "git_conflicted"}
DIM = {"diff_hunk", "status_disabled", "inactive_foreground", "pane_inactive_foreground", "git_ignored"}
AUTHORED_SLOT = {"code_function": "accent", "code_string": "green", "code_invalid": "red", "code_type": "yellow",
                 "code_number": "orange", "code_operator": "cyan", "code_comment": "muted", "code_keyword": "magenta"}
FAMILY_DEFAULT_THEME = "gruvbox"  # (Q5)
DEFAULT_PROMPT = "default"
DEFAULT_THEME_SWITCH = {"enabled": True, "prefix-key": "T", "themes": ["gruvbox-dark", "catppuccin-mocha", "tokyo-night", "dracula", "projectious"],
                        "include-mode-toggle": True, "confirm-restart-tuis": True}


class ThemeError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _load(name):
    return json.loads((CAT / name).read_text())


THEMES = _load("themes.json")
FAMILIES = {f["id"]: f for f in _load("families.json")["families"]}
PROMPTS = {p["id"]: p for p in _load("prompts.json")["presets"]}
VARIANTS = {v["id"]: v for v in THEMES["variants"]}


# ---------------------------------------------------------------- colour maths
def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def lin(c):
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def lum(h):
    r, g, b = rgb(h)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def ratio(a, b):
    la, lb = lum(a), lum(b)
    if la < lb:
        la, lb = lb, la
    return (la + 0.05) / (lb + 0.05)


def mix(p, s, pc):
    return "#" + "".join("%02X" % ((a * pc + b * (100 - pc)) // 100) for a, b in zip(rgb(p), rgb(s)))


def sgr(h):
    r, g, b = rgb(h)
    return f"38;2;{r};{g};{b}"


# ---------------------------------------------------------------- selection
def resolve_mode(mode, colorfgbg=None):
    """Return (effective mode, source). `auto` reads the recorded COLORFGBG signal ('fg;bg', background index 7 or 15 = light)."""
    if mode in ("light", "dark"):
        return mode, "configured"
    if mode != "auto":
        raise ThemeError("invalid_input", f"mode {mode!r} is not auto, light or dark")
    if colorfgbg:
        last = colorfgbg.split(";")[-1]
        if last.isdigit():
            return ("light" if int(last) in (7, 15) else "dark"), "terminal_signal"
    return "dark", "fallback"


def resolve_selection(family, mode="auto", variant=None, colorfgbg=None):
    if family not in FAMILIES:
        raise ThemeError("invalid_input", f"unknown theme family {family!r}")
    fam = FAMILIES[family]
    modes = sorted(fam["modes"])
    if mode != "auto" and mode not in fam["modes"]:
        raise ThemeError("invalid_input", f"theme family {family!r} does not support mode {mode!r}; available mode: {', '.join(modes)}")
    eff, source = resolve_mode(mode, colorfgbg)
    if eff not in fam["modes"]:  # auto on a single-mode family keeps the family's mode
        eff, source = modes[0], "family"
    entry = fam["modes"][eff]
    applied = True
    if variant is None:
        cid = entry["default"]
    elif variant in entry["variants"]:
        cid = entry["variants"][variant]
    else:
        other = any(variant in m["variants"] for m in fam["modes"].values())
        if mode == "auto" and other:
            cid, applied = entry["default"], False
        else:
            avail = sorted({k for m in fam["modes"].values() for k in m["variants"]}) or ["no named variants"]
            raise ThemeError("invalid_input", f"theme family {family!r} does not support variant {variant!r} with mode {mode!r}; available variants: {', '.join(avail)}")
    return {"family": family, "mode": mode, "effectiveMode": eff, "modeSource": source, "variant": variant, "variantApplied": applied, "id": cid}


def selection_from_id(cid):
    v = VARIANTS[cid]
    return {"family": v["family"], "mode": v["mode"], "variant": v["variant"]}


# ---------------------------------------------------------------- emphasis
def resolve_emphasis(requested, minimum="none", no_color=False, italic=None):
    """italic: None (probe failed or TERM unset), True or False (recorded signal). NO_COLOR keeps decoration (standard)."""
    if requested not in ("auto", "full", "standard", "minimal", "none"):
        raise ThemeError("invalid_input", f"emphasis {requested!r} is not auto, full, standard, minimal or none")
    if requested == "auto":
        if no_color or italic is None or italic:
            level = "standard"
        else:
            level = "minimal"
        raised = LEVELS.index(level) < LEVELS.index(minimum)
        return (minimum if raised else level), raised
    if LEVELS.index(requested) < LEVELS.index(minimum):
        raise ThemeError("invalid_input", f"emphasis {requested!r} is below the minimum {minimum!r} of this theme")
    return requested, False


def fallback_attrs(level, role):
    if level == "none":
        return ""
    if level == "full" and role in ("code_invalid", "search_current", "git_conflicted"):
        return "bold underline"
    if level == "full" and role == "code_deprecated":
        return "strikethrough dim"
    if level in ("standard", "minimal") and role == "code_deprecated":
        return "dim"
    if level in ("full", "standard") and role in ("code_comment", "code_decorator", "git_untracked"):
        return "italic"
    if level == "minimal" and role in ("code_comment", "code_decorator"):
        return "dim"
    if role in BOLD:
        return "bold"
    if role in DIM:
        return "dim"
    return ""


def clamp(level, attrs):
    if level == "none":
        return ""
    out = []
    for a in attrs.split():
        if level == "full":
            d = a
        elif level == "standard":
            d = {"underline": "bold", "strikethrough": "dim"}.get(a, a if a in ("bold", "italic", "dim") else None)
        else:
            d = {"italic": "dim", "strikethrough": "dim", "underline": "bold"}.get(a, a if a in ("bold", "dim") else None)
        if d and d not in out:
            out.append(d)
    return " ".join(out)


def role_attrs(level, role, overrides, authored=None):
    requested = overrides.get(role)
    if requested is None and authored is not None and role in AUTHORED_SLOT:
        requested = authored.get(AUTHORED_SLOT[role])
    if requested is None:
        requested = fallback_attrs(level, role)
    return clamp(level, requested)


def validate_overrides(overrides):
    for role, value in overrides.items():
        if role not in ROLES:
            raise ThemeError("invalid_input", f"unknown emphasis_overrides role {role!r}")
        for a in value.split():
            if a not in ATTRS:
                raise ThemeError("invalid_input", f"unknown decoration {a!r} for emphasis_overrides.{role}")


# ---------------------------------------------------------------- contrast
def effective(v):
    p, c = v["palette"], v["chrome"]
    e = dict(p)
    e["accent"] = c["accent_text"]
    e.update({k: c[k] for k in ("accent_fill", "surface", "selection_bg", "selection_fg", "border_active", "border_inactive",
                                "pane_inactive_bg", "pane_inactive_fg", "status_active_ink", "cursor", "cursor_text")})
    return e


def round2(x):
    """Display rounding: half away from zero to two decimals (never used for the pass rule)."""
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def contrast_checks(v):
    """Every named check of the variant: (name, exact ratio, floor). A check passes iff the exact ratio >= floor."""
    e, fl = effective(v), THEMES["floors"]
    bg = e["bg"]
    theme_floor, per_slot = v["contrastFloor"], v["contrastFloors"]

    def floor(slot):
        if slot in per_slot:
            return per_slot[slot]
        return theme_floor if theme_floor is not None else fl[slot]

    out = []
    for slot in ("fg", "muted", "accent", "green", "red", "yellow", "orange", "cyan", "magenta"):
        out.append((f"text.{slot}", ratio(e[slot], bg), floor(slot)))
    out.append(("surface.step", ratio(e["surface"], bg), fl["surface"]))
    out.append(("border.active", ratio(e["border_active"], bg), fl["border"]))
    out.append(("border.inactive", ratio(e["border_inactive"], bg), fl["border"]))
    out.append(("pane_inactive.text", ratio(e["pane_inactive_fg"], e["pane_inactive_bg"]), fl["pane_inactive_fg"]))
    out.append(("selection.step", ratio(e["selection_bg"], bg), THEMES["selectionFloor"][v["mode"]]))
    out.append(("status.text", ratio(e["fg"], e["surface"]), 4.5))
    out.append(("selection.text", ratio(e["selection_fg"], e["selection_bg"]), 4.5))
    out.append(("accent.ink", ratio(e["status_active_ink"], e["accent_fill"]), 4.5))
    out.append(("cursor.text", ratio(e["cursor_text"], e["cursor"]), 3))
    return out


def contrast_report():
    rows, failures = [], []
    for v in THEMES["variants"]:
        checks = contrast_checks(v)
        rows.append({"id": v["id"], "checks": {n: round2(r) for n, r, _ in checks},
                     "minTextRatio": min(round2(r) for n, r, _ in checks if n.startswith("text."))})
        for n, r, f in checks:
            if r < f:
                failures.append({"id": v["id"], "check": n, "ratio": round2(r), "exact": round(r, 6), "floor": f})
    return rows, failures


# ---------------------------------------------------------------- rendering
def fill(template, values):
    def sub(m):
        return str(values[m.group(1)])
    return re.sub(r"\{\{(\w+)\}\}", sub, template)


def tmux_attrs(level, role, overrides):
    return ",".join({"italic": "italics", "underline": "underscore"}.get(a, a) for a in role_attrs(level, role, overrides).split())


def yazi_flags(level, role, overrides):
    return "".join(", crossed = true" if a == "strikethrough" else f", {a} = true" for a in role_attrs(level, role, overrides).split())


def fzf_spec(e, level, overrides):
    active = ":bold" if "bold" in role_attrs(level, "active_foreground", overrides) else ""
    inactive = ":dim" if "dim" in role_attrs(level, "inactive_foreground", overrides) else ""
    return (f"bg+:{e['selection_bg']},bg:{e['bg']},fg:{e['fg']},fg+:{e['selection_fg']}{active},hl:{e['accent']},hl+:{e['accent']}{active},"
            f"pointer:{e['accent']},marker:{e['green']},spinner:{e['accent']},info:{e['muted']},header:{e['muted']},"
            f"border:{e['muted']},prompt:{e['accent']}{active},query:{e['fg']},disabled:{e['muted']}{inactive},gutter:{e['bg']},"
            f"preview-bg:{e['bg']},preview-fg:{e['fg']},separator:{e['muted']},label:{e['accent']}")


def eza_spec(e, level, overrides):
    a, g, r, y, o, c, m = (sgr(e[k]) for k in ("accent", "green", "red", "yellow", "orange", "cyan", "muted"))
    bold = ";1" if "bold" in role_attrs(level, "git_modified", overrides) else ""
    italic = ";3" if "italic" in role_attrs(level, "git_untracked", overrides) else ""
    dim = ";2" if "dim" in role_attrs(level, "git_ignored", overrides) else ""
    return (f"di={a}{bold}:ex={g}:ln={c}:fi=0:or={r}{bold}:mi={r}{bold}:da={m}{dim}:sn={a}:sb={a}:uu={m}:un={m}:gu={m}:gn={m}:"
            f"ga={g}{bold}:gm={y}{bold}:gd={r}{bold}:gv={y}:gt={o}{italic}:xx={m}{dim}:da={m}{dim}")


def lnav_json(e, level, overrides):
    has = lambda role, attr: attr in role_attrs(level, role, overrides)
    doc = {"$schema": "https://lnav.org/schemas/config-v1.schema.json", "ui": {"theme": "aibox", "theme-defs": {"aibox": {
        "vars": {"black": e["bg"], "red": e["red"], "green": e["green"], "yellow": e["yellow"], "blue": e["accent"], "magenta": e["orange"], "cyan": e["cyan"], "white": e["fg"]},
        "styles": {
            "text": {"color": e["fg"], "background-color": e["bg"]},
            "selected-text": {"color": e["selection_fg"], "background-color": e["selection_bg"]},
            "identifier": {"color": e["accent"]},
            "alt-text": {"color": e["muted"], "italic": has("code_comment", "italic")},
            "ok": {"color": e["green"]}, "info": {"color": e["cyan"]},
            "warning": {"color": e["yellow"], "bold": has("status_warning", "bold")},
            "error": {"color": e["red"], "bold": has("status_error", "bold")},
            "invalid-msg": {"color": e["red"], "bold": has("code_invalid", "bold"), "underline": has("code_invalid", "underline")},
            "popup": {"color": e["fg"], "background-color": e["surface"]},
            "table-border": {"color": e["accent"]},
            "focused": {"color": e["selection_fg"], "background-color": e["selection_bg"]},
            "disabled-focused": {"color": e["muted"], "background-color": e["surface"]}},
        "status-styles": {
            "title": {"color": e["status_active_ink"], "background-color": e["accent_fill"], "bold": has("active_foreground", "bold")},
            "text": {"color": e["fg"], "background-color": e["surface"]},
            "warn": {"color": e["yellow"], "background-color": e["surface"], "bold": has("status_warning", "bold")},
            "alert": {"color": e["red"], "background-color": e["surface"], "bold": has("status_error", "bold")},
            "active": {"color": e["green"], "background-color": e["surface"]},
            "info": {"color": e["cyan"], "background-color": e["surface"]},
            "inactive": {"color": e["muted"], "background-color": e["surface"]}}}}}}
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def shortcut(label, used):
    """First unused ASCII letter of the label, lower case, then upper case, then '?'. `used` holds the reserved keys q and R first."""
    for ch in (c for c in label if c.isascii() and c.isalpha()):
        if ch.lower() not in used:
            used.add(ch.lower())
            return ch.lower()
    for ch in (c for c in label if c.isascii() and c.isalpha()):
        if ch.upper() not in used:
            used.add(ch.upper())
            return ch.upper()
    return "?"


def chooser_menu(switch):
    """The content of theme/chooser.tmux: one display-menu command ('' when the chooser is disabled).
    Reserved keys: q (Cancel) and R (Restart open tools) are put into `used` first."""
    sw = {**DEFAULT_THEME_SWITCH, **switch}
    if not sw["enabled"]:
        return ""
    if len(sw["themes"]) > 32 or len(set(sw["themes"])) != len(sw["themes"]):
        raise ThemeError("invalid_input", "theme_switch.themes holds more than 32 entries or a duplicate")
    if not re.fullmatch(r"[A-Za-z0-9]", sw["prefix-key"]):
        raise ThemeError("invalid_input", f"theme_switch.prefix-key {sw['prefix-key']!r} is not one ASCII letter or digit")
    for t in sw["themes"]:
        if t not in VARIANTS:
            raise ThemeError("invalid_input", f"theme_switch.themes entry {t!r} is not a theme variant id")
    used = {"q", "R"}
    lines = ['display-menu -T "#[align=centre]Theme" -x C -y C \\']
    for t in sw["themes"]:
        lines.append(f'  "{t.replace("-", " ")}" {shortcut(t, used)} "run-shell -b \'aibox-theme choose --theme {t}\'" \\')
    if sw["include-mode-toggle"]:
        lines.append('  "" \\')
        lines.append(f'  "Toggle light/dark" {shortcut("light_dark_toggle", used)} "run-shell -b \'aibox-theme choose --toggle-mode\'" \\')
    lines.append('  "" \\')
    flag = "true" if sw["confirm-restart-tuis"] else "false"
    lines.append(f'  "Restart open yazi and lnav" R "run-shell -b \'aibox-theme restart-tools --confirm {flag}\'" \\')
    lines.append('  "" \\')
    lines.append('  "Cancel" q ""')
    return "\n".join(lines) + "\n"


ENV_LAYERS = ("environment", "env_file")


def render(inputs):
    """inputs: theme, mode, variant, prompt, emphasis, overrides, signals{colorfgbg,noColor,italic}, themeSwitch, choice,
    themeLayer (the settings layer that supplied theme/mode: default, system, user, project, env_file, environment).
    Returns {selection, files}; files maps generation-relative paths to text."""
    sig = {"colorfgbg": None, "noColor": False, "italic": None, **(inputs.get("signals") or {})}
    choice = inputs.get("choice")
    layer = inputs.get("themeLayer") or "default"
    if choice and layer not in ENV_LAYERS:  # (Q16) the choice ranks above system, user and project, below env_file and environment
        sel_in = selection_from_id(choice)
        sel = resolve_selection(sel_in["family"], sel_in["mode"], sel_in["variant"], sig["colorfgbg"])
        sel["from"] = "choice"
    else:
        sel = resolve_selection(inputs.get("theme") or FAMILY_DEFAULT_THEME, inputs.get("mode") or "auto", inputs.get("variant"), sig["colorfgbg"])
        sel["from"] = "settings"
    v = VARIANTS[sel["id"]]
    ov = inputs.get("overrides") or {}
    validate_overrides(ov)
    level, raised = resolve_emphasis(inputs.get("emphasis") or "auto", v["emphasisMin"], sig["noColor"], sig["italic"])
    prompt = inputs.get("prompt") or DEFAULT_PROMPT
    if prompt not in PROMPTS:
        raise ThemeError("invalid_input", f"unknown prompt preset {prompt!r}")
    chooser = chooser_menu(inputs.get("themeSwitch") or {})
    e = effective(v)
    base = dict(e)
    base["id"] = v["id"]
    files = {}
    # Starship
    t = (CAT / PROMPTS[prompt]["template"]).read_text()
    body = fill(t, base)
    if "bold" not in role_attrs(level, "active_foreground", ov):
        for w in ("bold ", "italic ", "underline ", "dimmed ", "strikethrough "):
            body = body.replace(w, "")
    files["theme/starship.toml"] = body
    # Yazi
    y = dict(base, sep_open="", sep_close="", active_attrs=yazi_flags(level, "active_foreground", ov),
             inactive_attrs=yazi_flags(level, "inactive_foreground", ov), modified_attrs=yazi_flags(level, "git_modified", ov),
             untracked_attrs=yazi_flags(level, "git_untracked", ov), ignored_attrs=yazi_flags(level, "git_ignored", ov),
             search_attrs=yazi_flags(level, "search_current", ov), error_attrs=yazi_flags(level, "status_error", ov))
    y["active_ink"] = e["status_active_ink"]
    files["yazi/theme.toml"] = fill((CAT / "consumers/yazi.theme.toml.tmpl").read_text(), y)
    # lnav
    files["theme/lnav/configs/aibox/theme.json"] = lnav_json(e, level, ov)
    # shell: under NO_COLOR the ANSI colour of fzf, eza and less is dropped and only attributes remain (Q14)
    none = level == "none"
    bold = "" if none else "1"
    nc = sig["noColor"]
    fzf = (f"__aibox_theme_set FZF_DEFAULT_OPTS \"${{AIBOX_FZF_BASE}} --color={fzf_spec(e, level, ov)}\" \"${{AIBOX_FZF_BASE}}\"" if not nc else
           ": # NO_COLOR is present: no fzf colour")
    eza = (f"__aibox_theme_set EZA_COLORS \"{eza_spec(e, level, ov)}\"" if not nc else ": # NO_COLOR is present: no eza colour")
    def sgrs(*parts):
        return ";".join(p for p in parts if p)
    less = []
    for var, colour, attr in (("md", sgr(e["accent"]), bold), ("us", sgr(e["yellow"]), "" if none else "4"), ("so", sgr(e["accent"]), "" if none else "7")):
        code = sgrs("" if nc else colour, attr)
        less.append(f"__aibox_theme_set LESS_TERMCAP_{var} $'\\e[{code}m'" if code else f": # level none: no decoration for LESS_TERMCAP_{var}")
    sh = dict(base, fzf_line=fzf, eza_line=eza, less_block="\n".join(less), error_sgr=sgr(e["red"]))
    files["theme/env.sh"] = fill((CAT / "consumers/env.sh.tmpl").read_text(), sh)
    # tmux
    pk = dict(base, active_ink=e["status_active_ink"], active_style=tmux_attrs(level, "active_foreground", ov),
              inactive_style=tmux_attrs(level, "inactive_foreground", ov), error_style=tmux_attrs(level, "status_error", ov),
              ok=mix(e["accent"], e["muted"], 35))
    files["tmux/powerkit-theme.sh"] = fill((CAT / "consumers/powerkit-theme.sh.tmpl").read_text(), pk)
    ms = tmux_attrs(level, "active_foreground", ov)
    pal = dict(base, active_ink=e["status_active_ink"], message_style=("," + ms) if ms else "")
    files["tmux/palette.conf"] = fill((CAT / "consumers/palette.conf.tmpl").read_text(), pal)
    files["theme/chooser.tmux"] = chooser if chooser else "# the theme chooser is disabled (workspace.tmux.theme_switch.enabled is false)\n"
    record = {"schemaVersion": "aibox.theme-selection/v1", "id": v["id"], "family": sel["family"], "mode": sel["mode"],
              "effectiveMode": sel["effectiveMode"], "modeSource": sel["modeSource"], "variant": sel["variant"],
              "variantApplied": sel["variantApplied"], "from": sel["from"], "prompt": prompt, "promptFontClass": font_class(files["theme/starship.toml"]),
              "emphasis": level, "emphasisRaised": raised, "emphasisOverrides": dict(sorted(ov.items())),
              "signals": {"colorfgbg": sig["colorfgbg"], "noColor": sig["noColor"], "italic": sig["italic"]}}
    files["theme/selection.json"] = json.dumps(record, indent=2, sort_keys=True) + "\n"
    return {"selection": record, "files": files}


def font_class(text):
    cps = [ord(c) for c in text]
    if all(c < 0x80 for c in cps):
        return "ascii"
    pua = [c for c in cps if 0xE000 <= c <= 0xF8FF or c >= 0xF0000]
    if not pua:
        return "unicode"
    return "powerline" if all(0xE0A0 <= c <= 0xE0D4 for c in pua) else "nerd-font"


# ---------------------------------------------------------------- liveness
SURFACES = ["tmux", "starship", "shell", "yazi", "lnav"]


def liveness(change, state):
    """state: {featureSelected, markerState: absent|compatible|incompatible, tmuxServer, nativeOverrides:[...]}.
    Returns the refresh flags and the report of `aibox-theme status` (None where the helper is not installed)."""
    marker = state.get("markerState", "absent")
    selected = state.get("featureSelected", False)
    if selected and marker != "compatible":
        status = None if marker == "absent" else {s: {"state": "rebuild"} for s in SURFACES}
        return {"rebuildRequired": True, "sessionRestartRequired": False, "renders": False, "statusAvailable": marker == "incompatible", "surfaces": status}
    if not selected:
        status = {s: {"state": "unavailable"} for s in SURFACES} if marker == "compatible" else None
        return {"rebuildRequired": False, "sessionRestartRequired": False, "renders": False, "statusAvailable": marker == "compatible", "surfaces": status}
    surf = {"tmux": {"state": "live" if state.get("tmuxServer") else "next_session"},
            "starship": {"state": "native_override" if "starship" in state.get("nativeOverrides", []) else "next_prompt"},
            "shell": {"state": "next_prompt"},
            "yazi": {"state": "native_override" if "yazi" in state.get("nativeOverrides", []) else "next_start"},
            "lnav": {"state": "next_start"}}
    return {"rebuildRequired": False, "sessionRestartRequired": False, "renders": True, "statusAvailable": True, "surfaces": surf}


COMPATIBLE_MAJOR = 1


def feature_selects(key):
    """Does a key of the `features` object of the definition select workspace/theme (terminal-workspace@v2 TW-281)?
    Returns (selects, tag major or None)."""
    k = key.rstrip("/")
    k = re.sub(r"@sha256:[0-9a-f]+$", "", k)
    head, _, last = k.rpartition("/")
    tag = None
    if ":" in last:
        last, _, tag = last.partition(":")
    last = re.sub(r"\.tgz$", "", last)
    path = (head + "/" + last) if head else last
    selects = path == "workspace/theme" or path.endswith("/workspace/theme")
    major = int(tag.split(".")[0]) if tag and re.fullmatch(r"[0-9]+(\.[0-9]+)*", tag) else None
    return selects, (major if selects else None)


def theme_part_cases(selects, marker):
    """TW-281, TW-194, TW-199: marker is absent, compatible or incompatible."""
    rendered = selects and marker == "compatible"
    return {"themePartRendered": rendered, "rebuildRequired": bool(selects and marker != "compatible"), "themeDeferredOnAll": not rendered}


def sha(b):
    return hashlib.sha256(b.encode() if isinstance(b, str) else b).hexdigest()


# ---------------------------------------------------------------- overrides
OVERRIDES = {  # consumer -> (native path relative to $XDG_CONFIG_HOME, kind, rule)
    "tmux": ("tmux/user.conf", "file", "layered"),
    "starship": ("starship.toml", "file", "replaces"),
    "yazi": ("yazi", "directory", "replaces"),
    "lnav": ("lnav/config.json", "file", "layered"),
}


def override_state(existing):
    """existing: {relative path: kind} of the native paths, kind one of file, directory, symlink-file, symlink-directory,
    symlink-broken, other. A symbolic link that resolves to the expected kind counts as native (it is only stat-ed)."""
    out = {}
    for c, (path, kind, rule) in OVERRIDES.items():
        have = existing.get(path)
        if have is None:
            out[c] = {"source": "generated", "rule": None, "path": path, "symlink": False}
        elif have in (kind, "symlink-" + kind):
            out[c] = {"source": "native", "rule": rule, "path": path, "symlink": have.startswith("symlink-")}
        else:
            out[c] = {"source": "ignored", "rule": None, "path": path, "symlink": have.startswith("symlink-"), "reason": "not_a_regular_" + kind}
    out["shell"] = {"source": "generated", "rule": None, "path": None, "symlink": False}
    return out


def choice_apply(current, action, target=None):
    """The theme choice after `aibox-theme choose`. current: {family, mode, variant}|None, effective mode for toggle in `effective`."""
    if action == "theme":
        s = selection_from_id(target)
        return {"family": s["family"], "mode": s["mode"], "variant": s["variant"]}
    if action == "toggle":
        cur = current or {"family": FAMILY_DEFAULT_THEME, "mode": "dark", "variant": None}
        eff = cur["mode"] if cur["mode"] in ("light", "dark") else "dark"
        new = "light" if eff == "dark" else "dark"
        if new not in FAMILIES[cur["family"]]["modes"]:
            raise ThemeError("invalid_input", f"theme family {cur['family']!r} has no {new} variant")
        return {"family": cur["family"], "mode": new, "variant": None}
    raise ThemeError("invalid_input", "unknown action")


# ---------------------------------------------------------------- preview part (terminal-workspace@v2 TW-290 to TW-292)
PREVIEW_SKIP_REASONS = {"assets_unverified": "assets_unverified", "asset_symlink": "assets_unverified", "asset_too_large": "assets_unverified", "asset_too_many": "assets_unverified", "asset_root_mismatch": "assets_unverified", "marker_invalid": "assets_unverified", "collision": "assets_unverified", "yazi_file_unlisted": "assets_unverified",
                        "yazi_file_missing": "assets_unverified", "yazi_pin_mismatch": "yazi_version_mismatch", "yazi_pin_null": "yazi_version_mismatch"}


def parse_yazi_version(output):
    """TW-290: the first token <digits>.<digits>.<digits> of the standard output of `yazi --version`, or None."""
    m = re.search(r"(?<![0-9.])[0-9]+\.[0-9]+\.[0-9]+(?![0-9.])", output)
    return m.group(0) if m else None


def yazi_pin_matches(pin, output):
    v = parse_yazi_version(output)
    return bool(pin is not None and v is not None and pin == v)


def preview_part_cases(marker, selects=False):
    """TW-290, TW-292. marker: absent (feature_absent, silent), compatible, sums_outside_entries (SHA256SUMS lists files outside yazi/; ignored),
    assets_unverified, yazi_file_unlisted, yazi_file_missing, collision (an asset named yazi/theme.toml), yazi_pin_mismatch or yazi_pin_null.
    The marker alone decides; the definition does not."""
    rendered = marker in ("compatible", "sums_outside_entries")
    skipped = marker != "absent" and not rendered
    return {"previewPartRendered": rendered, "warning": "preview_part_skipped" if skipped else None,
            "reason": PREVIEW_SKIP_REASONS.get(marker) if skipped else ("feature_absent" if marker == "absent" else None),
            "rebuildRequired": bool(selects and marker == "absent"), "sessionRestartRequired": False}


def yazi_config_home(theme_rendered, preview_rendered, native):
    """TW-291. native: none, directory, link-to-directory, regular-file, link-to-file or broken-link of $XDG_CONFIG_HOME/yazi."""
    has_dir = bool(theme_rendered or preview_rendered)
    native_dir = native in ("directory", "link-to-directory")
    return {"generationHasYazi": has_dir, "exported": not native_dir}
