"""J-TH-07 (rendering every consumer), J-TH-08 (prompt presets), J-TH-10 (the theme part of the generation) and J-TH-15 (CLI and MCP parity)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

from tw11 import evaluator, mcp, seams
from tw11.core import T, canon, run, sha256_bytes, write
from tw11.j_generation import load_manifest
from tw11.j_refresh import warnings_of
from tw11.refresh_lib import compare_result, input_digest, mcp_client, norm

from .lib import THEME, ThemeHome, expect_files, journey, th, theme_def
from . import ref

PRESETS = ["default", "plain", "minimal", "nerd-font", "pastel", "powerline-pastel", "bracketed", "arrow"]
DECOR = re.compile(r"\b(bold|italic|underline|dimmed|strikethrough)\b")


def cases(c) -> list[Path]:
    return sorted(p for p in (c.spec / "fixtures" / "render").iterdir() if p.is_dir())


def bash_n(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True, timeout=20)


def source_env(h: ThemeHome, envsh: Path, snippet: str, env: dict | None = None) -> str:
    e = {"PATH": "/usr/bin:/bin", "HOME": str(h.home), "LANG": "C", **(env or {})}
    cp = subprocess.run(["bash", "--norc", "--noprofile", "-c", f". {envsh}\n{snippet}"], env=e, capture_output=True, text=True, timeout=20)
    return cp.stdout + ("\nERR:" + cp.stderr if cp.stderr.strip() else "")


@journey("J-TH-07", "offline", ["TH-030", "TH-031", "TH-032", "TH-033", "TH-034", "TH-035", "TH-036", "TH-044"])
def j07(t: T) -> None:
    c = th(t)
    h = ThemeHome(t)
    for case in cases(c):
        with t.case(case.name):
            inp = json.loads((case / "input.json").read_text())
            if inp.get("themeSwitch", {}).get("prefix-key") == "7":
                pass
            h.apply_input(inp)
            r, doc, _ = h.refresh_json("--scope", "tmux")
            t.check(r.exit == 0 and doc and doc.get("outcome") == "succeeded", "the refresh succeeds", reqs="TH-031", result=r)
            gold = expect_files(case)
            got = h.theme_files()
            t.eq(sorted(got), sorted(gold), "the theme part holds exactly the golden files", reqs=["TH-031", "TH-060"])
            sums = json.loads((case / "sha256.json").read_text())
            for rel, want in sorted(gold.items()):
                t.check(got.get(rel) == want, f"{rel} is byte-equal to the golden", reqs="TH-031", actual=(got.get(rel) or b"")[:120].decode("utf-8", "replace"))
            for rel, dg in sums.items():
                if rel in got:
                    t.eq(sha256_bytes(got[rel]), dg, f"{rel} has the digest of sha256.json", reqs="TH-031")
            g = h.generation_dir()
            if "yazi/theme.toml" in got:
                try:
                    tomllib.loads(got["yazi/theme.toml"].decode()); ok = True
                except Exception as exc:  # noqa: BLE001
                    ok = False
                t.check(ok, "yazi/theme.toml is valid TOML", reqs="TH-034")
            if "theme/starship.toml" in got:
                try:
                    tomllib.loads(got["theme/starship.toml"].decode()); ok = True
                except Exception:  # noqa: BLE001
                    ok = False
                t.check(ok, "starship.toml is valid TOML", reqs="TH-033")
            if "theme/lnav/configs/aibox/theme.json" in got:
                raw = got["theme/lnav/configs/aibox/theme.json"].decode()
                doc2 = json.loads(raw)
                t.eq(raw, json.dumps(doc2, sort_keys=True, indent=2, ensure_ascii=False) + "\n", "the lnav theme is JSON with sorted keys, indent 2 and a final newline", reqs="TH-035")
                t.eq((doc2.get("ui") or {}).get("theme"), "aibox", "ui.theme is aibox", reqs="TH-035")
            if "theme/selection.json" in got:
                t.eq(c.validate("selection-record", json.loads(got["theme/selection.json"])), [], "selection.json validates", reqs="TH-031")
            if "theme/env.sh" in got:
                cp = bash_n(g / "theme/env.sh")
                t.eq(cp.returncode, 0, "env.sh passes bash -n", reqs="TH-036", actual=cp.stderr[:200])
            pal = got.get("tmux/palette.conf", b"").decode()
            t.check(not re.search(r"^\s*(bind|bind-key|unbind)", pal, re.M), "palette.conf holds no binding", reqs="TH-032")
            for needle in ("@powerkit_theme", "@powerkit_custom_theme_path", "status-style", "message-style", "mode-style", "popup-style", "menu-style", "AIBOX_THEME_ID"):
                t.check(needle in pal, f"palette.conf sets {needle}", reqs="TH-032")
            conf = (g / "tmux" / "tmux.conf").read_text()
            t.eq(evaluator.colour_literals(conf), [], "tmux.conf holds no colour literal", reqs=["TH-032"])
            if t.tools.tmux:
                # One socket for each file: a server without a session exits at once, and the next client could still reach the one that is exiting.
                for n, rel in enumerate(("tmux/palette.conf", "theme/chooser.tmux")):
                    cp = subprocess.run([t.tools.tmux, "-f", "/dev/null", "-L", f"th7{os.getpid()}-{n}", "start-server", ";", "source-file", "-n", str(g / rel)], capture_output=True, text=True, timeout=20, env={"PATH": "/usr/bin:/bin", "HOME": str(h.home)})
                    t.check(cp.returncode == 0 and not cp.stderr.strip(), f"{rel} parses as tmux configuration", reqs=["TH-032", "TH-090"], actual=cp.stderr[:200])
    with t.case("digests of the 82 variants"):
        digests = c.fixture("render/digests.json")["rows"]
        for row in digests:
            # READINGS TH-R15: the digests are those of the choice file naming the variant (scripts/spec/build-theme-goldens.py 4b).
            inp = {"choice": row["id"], "emphasis": row["emphasis"], "signals": {"italic": True}}
            h.apply_input(inp)
            r, doc, _ = h.refresh_json("--scope", "tmux")
            with t.case(f"{row['id']} at {row['emphasis']}"):
                if "error" in row:
                    t.check(doc is not None and (doc.get("error") or {}).get("code") == "invalid_input", "refused with invalid_input", reqs=["TH-043", "TH-031"], result=r)
                    continue
                t.check(r.exit == 0, "the refresh succeeds", reqs="TH-031", result=r)
                got = {k: sha256_bytes(v2) for k, v2 in h.theme_files().items()}
                t.eq(got, row["sha256"], "the SHA-256 of every theme-part file equals digests.json", reqs="TH-031")
    with t.case("env.sh"):
        for name, want_color in (("r01-gruvbox-auto", True), ("r02-contrast-mono-max-nocolor", False)):
            inp = json.loads((c.path("fixtures/render") / name / "input.json").read_text())
            h.apply_input(inp)
            h.refresh_json("--scope", "tmux")
            envsh = h.generation_dir() / "theme" / "env.sh"
            one = source_env(h, envsh, 'printf "%s\\n%s\\n%s\\n%s\\n" "$FZF_DEFAULT_OPTS" "${EZA_COLORS-UNSET}" "${LESS_TERMCAP_md-UNSET}" "${YAZI_CONFIG_HOME-UNSET}"')
            two = source_env(h, envsh, f'. {envsh}\nprintf "%s\\n%s\\n%s\\n%s\\n" "$FZF_DEFAULT_OPTS" "${{EZA_COLORS-UNSET}}" "${{LESS_TERMCAP_md-UNSET}}" "${{YAZI_CONFIG_HOME-UNSET}}"')
            t.eq(one, two, f"{name}: sourced twice gives the same FZF_DEFAULT_OPTS (idempotent)", reqs="TH-036")
            lines = one.splitlines()
            t.eq(lines[3] if len(lines) > 3 else None, "UNSET", f"{name}: env.sh sets no YAZI_CONFIG_HOME", reqs="TH-036")
            if want_color:
                t.check("--color=" in lines[0] and lines[1] != "UNSET", f"{name}: fzf and eza colours are set", reqs="TH-036")
            else:
                t.check("--color=" not in lines[0] and lines[1] == "UNSET", f"{name}: under noColor no fzf or eza colour is set", reqs=["TH-036", "TH-044"], actual=lines[:2])
                t.check(len(lines) > 2 and lines[2] != "UNSET", f"{name}: under noColor LESS_TERMCAP_* is still set (attribute codes only)", reqs=["TH-036", "TH-044"])
                t.check(not re.search(r"\x1b\[[0-9;]*3[0-7]m|38;", lines[2] if len(lines) > 2 else ""), f"{name}: LESS_TERMCAP_md holds no colour code", reqs="TH-044", actual=repr(lines[2:3]))
        out = source_env(h, envsh, 'type lnav | head -1; echo "L=${AIBOX_THEME_LNAV-UNSET}"; echo "ID=${AIBOX_THEME_ID-UNSET}"; echo "SC=${AIBOX_ERROR_SGR-UNSET}"')
        t.check("function" in out and "L=/" in out and "ID=" in out and "ID=UNSET" not in out and "SC=UNSET" not in out, "env.sh defines lnav() and exports AIBOX_THEME_LNAV, AIBOX_THEME_ID and AIBOX_ERROR_SGR", reqs="TH-036", actual=out[:300])
        out = source_env(h, envsh, 'EZA_COLORS=mine; . "$0" 2>/dev/null; echo "E=$EZA_COLORS"'.replace('"$0"', str(envsh)))
        t.check("E=mine" in out, "a variable that the rc files set is not overwritten by a later sourcing", reqs=["TH-036", "TH-081"], actual=out[:200])


@journey("J-TH-08", "offline", ["TH-033", "TH-050", "TH-051", "TH-052", "TH-120"])
def j08(t: T) -> None:
    c = th(t)
    fonts = c.json("catalog/prompts.json")["fontClasses"] if "fontClasses" in c.json("catalog/prompts.json") else {}
    fcmap = fonts if all(isinstance(v, str) and v in ("ascii", "unicode", "powerline", "nerd-font") for v in fonts.values()) else c.interfaces["prompts"]["fontClasses"]
    h = ThemeHome(t)
    rendered: dict[tuple, bytes] = {}
    t.eq(sorted(c.interfaces["prompts"]["fontClasses"]), sorted(PRESETS), "the eight presets are those of workspace.prompt", reqs="TH-050")
    for prompt in PRESETS:
        for vid, level in (("gruvbox-dark", "standard"), ("gruvbox-dark", "none"), ("snazzy-light", "standard"), ("snazzy-light", "none"), ("contrast-mono-dark-max", "full")):
            with t.case(f"{prompt} {vid} {level}"):
                v = c.variant(vid)
                inp = {"theme": v["family"], "mode": v["mode"], "prompt": prompt, "emphasis": level, "signals": {"italic": True}}
                if v["variant"]:
                    inp["variant"] = v["variant"]
                h.apply_input(inp)
                r, doc, _ = h.refresh_json("--scope", "tmux")
                t.check(r.exit == 0, "the refresh succeeds", reqs="TH-050", result=r)
                body = (h.generation_dir() / "theme" / "starship.toml")
                if not body.is_file():
                    t.check(False, "theme/starship.toml exists", reqs="TH-033")
                    continue
                data = body.read_bytes()
                rendered[(prompt, vid, level)] = data
                try:
                    tomllib.loads(data.decode()); ok = True
                except Exception:  # noqa: BLE001
                    ok = False
                t.check(ok, "the file parses as TOML", reqs="TH-051")
                t.eq(ref.font_class(data.decode()), fcmap[prompt], "the font class over the rendered bytes equals prompts.fontClasses", reqs="TH-052")
                s = json.loads((h.generation_dir() / "theme" / "selection.json").read_text())
                t.eq(s.get("promptFontClass"), fcmap[prompt], "selection.json records promptFontClass", reqs="TH-052")
                if level == "none":
                    t.eq(DECOR.findall(data.decode()), [], "at emphasis none no decoration word remains", reqs="TH-033")
    for key in {(v, lv) for (_, v, lv) in rendered}:
        a, b = rendered.get(("pastel", *key)), rendered.get(("powerline-pastel", *key))
        t.check(a is not None and a == b, f"pastel and powerline-pastel render byte-equal files ({key[0]} {key[1]})", reqs=["TH-051"])
    distinct = {rendered[(p, "gruvbox-dark", "standard")] for p in PRESETS if (p, "gruvbox-dark", "standard") in rendered}
    t.eq(len(distinct), 7, "the eight presets render seven distinct files", reqs="TH-051")
    # the generated file is the template with the slots substituted
    for p in PRESETS:
        tmpl = c.text(f"catalog/presets/{p}.toml.tmpl")
        got = rendered.get((p, "gruvbox-dark", "standard"), b"").decode()
        t.check(bool(got) and "{{" not in got, f"{p}: no placeholder remains", reqs="TH-051")
        keep = [ln for ln in tmpl.splitlines() if "{{" not in ln and ln.strip()]
        t.check(all(ln in got for ln in keep), f"{p}: every line of the template without a slot appears in the rendered file", reqs="TH-051", actual=[ln for ln in keep if ln not in got][:2])
    sp = t.tools.starship
    if not sp:
        t.missing("starship (the pinned Starship of pins.json)", "J-TH-08 needs it in the gate image (TH-120); pass --starship PATH", reqs="TH-120")
    else:
        for (p, vid, level), data in sorted(rendered.items()):
            with t.case(f"starship {p} {vid} {level}"):
                work = t.tmp("starship")
                cfg = work / "starship.toml"
                cfg.write_bytes(data)
                repo = work / "repo"
                repo.mkdir()
                subprocess.run(["git", "init", "-q", str(repo)], capture_output=True)
                env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "STARSHIP_CONFIG": str(cfg), "STARSHIP_LOG": "warn", "TERM": "xterm-256color"}
                r = run([sp, "print-config"], env=env, cwd=repo, timeout=30)
                t.check(r.exit == 0 and not re.search(r"Unknown config key|unknown|WARN|ERROR", r.err, re.I), "starship print-config reports no unknown key or warning", reqs=["TH-051", "TH-120"], result=r)
                r = run([sp, "explain"], env=env, cwd=repo, timeout=30)
                t.check(r.exit == 0 and not re.search(r"WARN|ERROR", r.err), "starship explain runs without a warning", reqs=["TH-051", "TH-120"], result=r)


@journey("J-TH-10", "offline", ["TH-060", "TH-061", "TH-062", "TH-063", "TH-064"])
def j10(t: T) -> None:
    c = th(t)
    gold = c.tw("fixtures/results/refresh-theme-succeeded.json")
    for scope in ("tmux", "all"):
        with t.case(f"scope {scope} twice"):
            h = ThemeHome(t)
            h.apply_input({"theme": "gruvbox", "mode": "dark", "signals": {"italic": True}})
            r1, d1, rid = h.refresh_json("--scope", scope)
            t.check(r1.exit == 0 and d1 and d1["outcome"] == "succeeded", "the first refresh succeeds", reqs="TH-060", result=r1)
            compare_result(t, d1, "refresh-theme-succeeded", h, rid, restart=None, reqs=["TH-060", "TH-064"])
            t.check("theme_deferred" not in warnings_of(d1), "no theme_deferred where the theme part was rendered", reqs="TH-062")
            m = load_manifest(h) or {}
            paths = {f["path"] for f in m.get("files", [])}
            for rel in c.interfaces["generation"]["themePart"]["files"]:
                t.check(rel in paths and (h.generation_dir() / rel).is_file(), f"{rel} is written and listed in manifest.json", reqs="TH-060")
            t.check(all(f["owner"] == "aibox" and f["mode"] == "0644" and f.get("sourceSha256") and f.get("outputSha256") for f in m.get("files", [])), "every manifest entry has owner, mode and both hashes", reqs="TH-060")
            before = h.current_id()
            snapshot = {p: (h.generation_dir() / p).read_bytes() for p in c.interfaces["generation"]["themePart"]["files"]}
            r2, d2, _ = h.refresh_json("--scope", scope)
            t.eq((d2 or {}).get("outcome"), "no_change", "the second refresh is no_change", reqs="TH-064", result=r2)
            t.eq(((d2 or {}).get("data") or {}).get("changedFiles"), [], "changedFiles is empty", reqs="TH-064")
            t.eq(h.current_id(), before, "the generation is the same", reqs="TH-061")
    with t.case("two machines"):
        # READINGS TH-R23: the intent digest, hence the generation ID, covers the project (its name and the pane paths of the plans, TW-012),
        # so "equal inputs" are two machines with fresh state and the same project path.
        ids = []
        project = None
        for _ in range(2):
            h = ThemeHome(t)
            if project is not None:
                h.project = project
            project = h.project
            h.apply_input({"theme": "nord", "mode": "dark", "signals": {"italic": True}})
            h.refresh_json("--scope", "tmux")
            ids.append((h.current_id(), {p: sha256_bytes(b) for p, b in h.theme_files().items()}))
        t.eq(ids[0], ids[1], "equal inputs give equal generation IDs and bytes", reqs="TH-061")
    with t.case("only the terminal marker, and the Feature not selected"):
        h = ThemeHome(t, theme_marker="absent")
        h.apply_input({"theme": "nord"})
        r, doc, _ = h.refresh_json("--scope", "all")
        t.check(r.exit == 0 and not h.theme_files(), "without the theme marker no theme file is written and the refresh does not fail", reqs=["TH-060", "TH-062"], result=r)
        t.check("theme_deferred" in warnings_of(doc), "scope all carries theme_deferred", reqs="TH-062")
        h = ThemeHome(t)
        h.definition(theme_def(None, features={"ghcr.io/projectious-work/aibox-features/workspace/runtime:1": {}, "ghcr.io/projectious-work/aibox-features/workspace/terminal:1": {}}))
        r, doc, _ = h.refresh_json("--scope", "all")
        t.check(r.exit == 0 and not h.theme_files() and "theme_deferred" in warnings_of(doc), "the Feature not selected: no theme part and theme_deferred on all", reqs=["TH-002", "TH-062"], result=r)
    with t.case("a change of theme"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord", "mode": "dark"})
        h.refresh_json("--scope", "tmux")
        a = h.current_id()
        h.apply_input({"theme": "dracula", "mode": "dark"})
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.check(h.current_id() != a and (doc or {}).get("outcome") == "succeeded", "a new generation is selected", reqs="TH-064", result=r)
        ch = ((doc or {}).get("data") or {}).get("changedFiles") or []
        t.check(any(x.endswith("tmux/palette.conf") for x in ch) and any(x.endswith("theme/selection.json") for x in ch), "changedFiles lists the replaced theme files", reqs="TH-064", actual=ch)
    with t.case("failure between staging and selection"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord", "mode": "dark"})
        h.refresh_json("--scope", "tmux")
        a = h.current_id()
        h.apply_input({"theme": "dracula", "mode": "dark"})
        h.seam_env.update(seams.env(kill_after="staged"))
        r, doc, _ = h.refresh_json("--scope", "tmux")
        h.seam_env = {k: v for k, v in h.seam_env.items() if not k.endswith("KILL_AFTER")}
        t.eq(h.current_id(), a, "the previous generation stays selected", reqs=["TH-060"], result=r)
        for gdir in [p for p in h.generated.iterdir() if p.is_dir() and not p.is_symlink() and re.fullmatch(r"[0-9a-f]{12}", p.name)]:
            if gdir.name == a:
                continue
            m = json.loads((gdir / "manifest.json").read_text()) if (gdir / "manifest.json").exists() else None
            t.check(m is None or all((gdir / f["path"]).is_file() for f in m["files"]), f"the staged generation {gdir.name} (if kept) has no missing part", reqs="TH-069", actual=sorted(os.listdir(gdir))[:5])
    with t.case("the include line of palette.conf"):
        inc = c.tw("fixtures/render/palette-include.json")
        h = ThemeHome(t)
        h.apply_input({"theme": "nord"})
        h.refresh_json("--scope", "tmux")
        conf = (h.generation_dir() / "tmux" / "tmux.conf").read_text().splitlines()
        i = [k for k, ln in enumerate(conf) if ln.strip() == inc["line"]]
        p = [k for k, ln in enumerate(conf) if "run-shell" in ln and "/tmux/plugins/" in ln]
        t.check(len(i) == 1 and p and i[0] < p[0], "the include line stands once, before the first plugin run-shell", reqs="TH-063", actual=(i, p[:1]))
    with t.case("scope theme"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord"})
        r = h.run([h.exe("aibox"), "refresh", "--scope", "theme", "--project", str(h.project), "--format", "json"])
        t.eq(r.exit, 2, "--scope theme is a usage error with exit 2", reqs="TH-062", result=r)
        for p in ("--scope", "--mode"):
            pass
        r = h.run([h.exe("aibox"), "refresh", "--mode", "dark", "--project", str(h.project), "--format", "json"])
        t.eq(r.exit, 2, "the invocation value mode is refused", reqs="TH-062", result=r)


@journey("J-TH-15", "offline", ["TH-023", "TH-061", "TH-062", "TH-068"])
def j15(t: T) -> None:
    c = th(t)
    for scope in ("tmux", "all"):
        with t.case(f"parity scope {scope}"):
            outs = []
            for via in ("cli", "mcp"):
                h = ThemeHome(t)
                h.apply_input({"theme": "solarized", "mode": "auto", "signals": {"colorfgbg": "0;15", "italic": True}})
                if via == "cli":
                    r, doc, rid = h.refresh_json("--scope", scope, extra_env={"COLORFGBG": "15;0", "NO_COLOR": "1", "TERM": "dumb"})
                else:
                    h.extra_env.update({"COLORFGBG": "7;0", "TERM": "vt100", "NO_COLOR": "x"})
                    cl = mcp_client(h)
                    try:
                        rid = h.rid("m")
                        reply = cl.call("refresh_workspace", {"requestId": rid, "projectRoot": str(h.project), "scope": scope, "expectedInputDigest": input_digest(h) or "sha256:" + "0" * 64})
                        doc = mcp.structured(reply)
                        shown = str(reply)[:400]
                    finally:
                        cl.close()
                if via == "mcp" and not doc:
                    t.check(False, "mcp: refresh_workspace answers a structured result", reqs="TH-068", actual=shown)
                t.eq(c.tw_validate("local-operation-result", doc or {}), [], f"{via}: the result validates against local-operation-result.schema.json of terminal-workspace", reqs="TH-068")
                outs.append((h, doc, rid))
            (h1, d1, r1), (h2, d2, r2) = outs
            if d1 and d2:
                n1, n2 = norm(d1, h1, r1), norm(d2, h2, r2)
                for n in (n1, n2):
                    n.pop("requestId", None); n.get("actors", {}).pop("initiator", None); n.pop("evidence", None)
                    # changedFiles is sorted by the real generation ID; the placeholder <GEN> can reorder it, so the comparison is of the sets
                    if isinstance((n.get("data") or {}).get("changedFiles"), list):
                        n["data"]["changedFiles"] = sorted(n["data"]["changedFiles"])
                t.eq(n1, n2, "the results are equal in every member except actors.initiator and requestId", reqs=["TH-068", "TH-061"])
            f = [{p: sha256_bytes(b) for p, b in hh.theme_files().items()} for hh in (h1, h2)]
            t.check(bool(f[0]) and f[0] == f[1], "the theme parts of both runs are byte-equal", reqs=["TH-023", "TH-061"])
            s = json.loads((h1.generation_dir() / "theme" / "selection.json").read_text())
            t.eq((s["effectiveMode"], s["modeSource"]), ("light", "terminal_signal"), "the mode follows the recorded signal, not the process environment", reqs="TH-023")
    with t.case("scope theme through both"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord"})
        r = h.run([h.exe("aibox"), "refresh", "--scope", "theme", "--project", str(h.project), "--format", "json"])
        t.eq(r.exit, 2, "the CLI answers usage_error with exit 2", reqs="TH-062", result=r)
        cl = mcp_client(h)
        try:
            reply = cl.call("refresh_workspace", {"requestId": h.rid("m"), "projectRoot": str(h.project), "scope": "theme"})
        finally:
            cl.close()
        t.eq((reply.get("error") or {}).get("code"), -32602, "MCP answers -32602", reqs="TH-062", actual=str(reply)[:200])
