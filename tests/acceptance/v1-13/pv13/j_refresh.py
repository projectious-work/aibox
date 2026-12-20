"""J-PV-23: refresh with the preview part (terminal-workspace@v3 TW-290 to TW-292) driven by the REAL assets and pins of this Feature,
and the result schemas of every JSON command of this phase. The cases and the checks are those of J-TW-29 (tests/acceptance/v1-11,
imported, not copied); this journey replaces the synthetic asset set of that journey by the Feature's own yazi/ tree and its
yaziPin (READINGS PV-R13)."""

from __future__ import annotations

import json
from pathlib import Path

from .j_latex import jres, tex_box, tbuild
from .j_vim_yazi import find_assets
from .lib import Box, T, journey, pv, exe_of
from tw11.sandbox import Home
from tw11 import fakes
from tw11.core import write
from tw11 import j_preview as twprev


def _assets(t: T) -> tuple[dict[str, bytes], str]:
    root = find_assets(t)
    y = root / "yazi"
    files = {p.relative_to(y).as_posix(): p.read_bytes() for p in sorted(y.rglob("*")) if p.is_file()}
    pins = json.loads(next(iter(sorted((t.tools.repo / "features/src/workspace/preview").glob("pins.json")))).read_text())
    pin = next(i for i in pins["items"] if i["name"] == "yazi-assets")["yaziPin"]
    return files, pin


@journey("J-PV-23", "offline", ["PV-005", "PV-035", "PV-073", "PV-074", "PV-126", "PV-221", "PV-237"])
def j23(t: T) -> None:
    c = pv(t)
    files, pin = _assets(t)
    orig_files, orig_write = Home.PREVIEW_FILES, Home.write_preview_marker
    Home.PREVIEW_FILES = files

    def write_marker(self, kind="compatible", *, pin=pin, version="1.0.0"):
        return orig_write(self, kind, pin=pin, version=version)
    Home.write_preview_marker = write_marker
    orig_terminal = Home.write_marker

    def write_terminal_marker(self, **kw):
        """The Yazi that terminal-workspace pins and observes is the Yazi of this Feature's yaziPin (PV-074: the part applies where the two are equal):
        the harness of V1-11 pins and prints 25.5.31, the pin of its own synthetic assets, so with the Feature's own pin (26.9.1) every
        compatible case would be skipped by the harness and not by the product (READINGS PV-R25)."""
        m = orig_terminal(self, **kw)
        if kw.get("install_observables", True):
            for it in m["items"]:
                if it.get("name") == "yazi":
                    it["value"] = pin
            if not kw.get("omit"):
                write(self.marker_root / "terminal" / "feature.json", json.dumps(m, indent=1))
            fakes.install(self.bin / "yazi", fakes.SHEBANG + f"print({chr(10).join(['Yazi', '    Version: ' + pin + ' (8dd895c 2026-09-01)', '    Debug  : false'])!r})\n")
        return m
    Home.write_marker = write_terminal_marker
    try:
        with t.case("the cases of J-TW-29 with the Feature's assets"):
            twprev.j29(t)
    finally:
        Home.PREVIEW_FILES, Home.write_preview_marker, Home.write_marker = orig_files, orig_write, orig_terminal
    with t.case("no file below ~/.config/yazi"):
        h = Home(t)
        h.definition({"name": "demo", "image": "debian:13", "features": {"ghcr.io/projectious-work/aibox-features/workspace/preview:1": {}}, "customizations": {"aibox": {"schemaVersion": "1"}}})
        h.run([h.exe("aibox"), "refresh", "--project", str(h.project), "--format", "json"], timeout=60)
        t.check(not (h.config / "yazi").exists() and not list(h.home.glob(".config/yazi*")), "nothing is written below ~/.config/yazi", reqs=["PV-073", "PV-221"])
    with t.case("result schemas of every JSON command"):
        box = Box(t, label="schemas", fakes=["glow", "latexmk", "pdflatex"], seccomp=None)
        p = box.file("m.md", "# x\n")
        r = box.preview(["render", str(p), "--format", "json"])
        t.eq(c.validate("preview-result", jres(r) or {}), [], "render --format json validates", reqs=["PV-035", "PV-005"], result=r)
        r = box.preview(["check", "--format", "json"])
        t.eq(c.validate("preview-check", jres(r) or {}), [], "check --format json validates", reqs="PV-035", result=r)
        tb = tex_box(t, "sch", {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]})
        for cmd in ("list", "build", "check", "clean"):
            args = ["--all"] if cmd == "clean" else []
            r = tbuild(tb, args, cmd=cmd)
            t.eq(c.validate("tex-result", jres(r) or {}), [], f"aibox-tex {cmd} --format json validates", reqs="PV-126", result=r)
        # PV-005: the preview works without Yazi and without workspace/terminal
        r = box.preview(["render", str(p), "--format", "json"])
        t.check(r.exit == 0 and (jres(r) or {}).get("status") in ("rendered", "fallback"), "render works where Yazi and workspace/terminal are absent", reqs="PV-005", result=r)
