"""Independent reference computations of the V1-12 suite (no product code, no spec script): the WCAG 2.1 contrast ratio, the
derived palette rules, the checks of `accessibility.checks`, the font class of a rendered prompt and the clamping of decoration
attributes. They are used by the journeys and proven able to fail by `unit/test_ref.py`."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

TEXT_SLOTS = ["fg", "muted", "accent", "green", "red", "yellow", "orange", "cyan", "magenta"]
PUA = [(0xE000, 0xF8FF), (0xF0000, 0xFFFFD), (0x100000, 0x10FFFD)]
LEVEL_ORDER = ["none", "minimal", "standard", "full"]


def rgb(hexcolor: str) -> tuple[int, int, int]:
    if len(hexcolor) != 7 or hexcolor[0] != "#":
        raise ValueError(f"not #RRGGBB: {hexcolor!r}")
    return int(hexcolor[1:3], 16), int(hexcolor[3:5], 16), int(hexcolor[5:7], 16)


def lin(c: int) -> float:
    s = c / 255
    return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4


def luminance(hexcolor: str) -> float:
    r, g, b = (lin(c) for c in rgb(hexcolor))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def round2(x: float) -> float:
    """Two decimals, half away from zero, on the decimal expansion of the float (TH-045)."""
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def mix(a: str, b: str, p: int) -> str:
    """Per channel (a*p + b*(100-p)) / 100 with integer division, upper-case hexadecimal (roles.derived.mix)."""
    ra, rb = rgb(a), rgb(b)
    return "#" + "".join(f"{(x * p + y * (100 - p)) // 100:02X}" for x, y in zip(ra, rb))


def checks(v: dict, floors: dict, sel_floor: dict) -> dict[str, tuple[float, float]]:
    """name -> (exact ratio, floor) for the nine kinds of `accessibility.checks` of one catalog variant."""
    p, c = v["palette"], v["chrome"]
    bg = p["bg"]
    text_floor = v.get("contrastFloor")
    per = v.get("contrastFloors") or {}
    out: dict[str, tuple[float, float]] = {}
    for slot in TEXT_SLOTS:
        colour = c["accent_text"] if slot == "accent" else p[slot]
        fl = per.get(slot, text_floor if text_floor is not None else floors[slot])
        out[f"text.{slot}"] = (ratio(colour, bg), fl)
    out["surface.step"] = (ratio(c["surface"], bg), floors["surface"])
    out["border.active"] = (ratio(c["border_active"], bg), floors["border"])
    out["border.inactive"] = (ratio(c["border_inactive"], bg), floors["border"])
    out["pane_inactive.text"] = (ratio(c["pane_inactive_fg"], c["pane_inactive_bg"]), floors["pane_inactive_fg"])
    out["selection.step"] = (ratio(c["selection_bg"], bg), sel_floor[v["mode"]])
    out["status.text"] = (ratio(p["fg"], c["surface"]), 4.5)
    out["selection.text"] = (ratio(c["selection_fg"], c["selection_bg"]), 4.5)
    out["accent.ink"] = (ratio(c["status_active_ink"], c["accent_fill"]), 4.5)
    out["cursor.text"] = (ratio(c["cursor_text"], c["cursor"]), 3.0)
    return out


def failing(v: dict, floors: dict, sel_floor: dict) -> list[str]:
    """The checks whose exact (unrounded) ratio is below the floor: pass if and only if exact >= floor."""
    return sorted(n for n, (r, f) in checks(v, floors, sel_floor).items() if not r >= f)


def font_class(text: str) -> str:
    """prompts.fontClasses: ascii (all below U+0080), unicode (above, none private use), powerline (private use only in U+E0A0..U+E0D4),
    nerd-font (private use outside it)."""
    pua = [ord(ch) for ch in text if any(lo <= ord(ch) <= hi for lo, hi in PUA)]
    if pua:
        return "powerline" if all(0xE0A0 <= cp <= 0xE0D4 for cp in pua) else "nerd-font"
    return "unicode" if any(ord(ch) >= 0x80 for ch in text) else "ascii"


def clamp(attrs: list[str], level: str) -> list[str]:
    """emphasis.roleRule clamp: full keeps all; standard turns underline into bold and strikethrough into dim; minimal turns italic and
    strikethrough into dim and underline into bold; none removes all; duplicates are removed keeping the order."""
    if level == "none":
        return []
    mp = {"full": {}, "standard": {"underline": "bold", "strikethrough": "dim"},
          "minimal": {"italic": "dim", "strikethrough": "dim", "underline": "bold"}}[level]
    out: list[str] = []
    for a in attrs:
        a = mp.get(a, a)
        if a not in out:
            out.append(a)
    return out


def resolve_auto(requested: str, minimum: str, no_color: bool, italic: Any) -> tuple[str, bool]:
    """TH-040, TH-043, TH-044: (level, raised) for a request without an explicit refusal."""
    level = requested
    if requested == "auto":
        level = "minimal" if (italic is False and not no_color) else "standard"
    raised = False
    if requested == "auto" and LEVEL_ORDER.index(level) < LEVEL_ORDER.index(minimum):
        level, raised = minimum, True
    return level, raised
