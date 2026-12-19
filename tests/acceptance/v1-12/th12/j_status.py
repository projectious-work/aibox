"""J-TH-09 (chooser and choice file), J-TH-11 (liveness and rebuild report) and J-TH-12 (overrides survive)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from tw11 import fakes
from tw11.core import T, canon, sha256_bytes, sha256_file, tree_files, write
from tw11.j_generation import BASE_FEATURES

from .lib import BIN_DIR, FEAT, THEME, ThemeHome, journey, th, theme_def

FAKE_AIBOX = fakes.SHEBANG + r'''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(here, "aibox-calls.jsonl"), "a").write(json.dumps({"argv": sys.argv[1:]}) + "\n")
sys.exit(0)
'''
DOCUMENTED = {"theme": "projectious", "mode": "dark", "variant": "deep", "prompt": "powerline-pastel"}


def status(h: ThemeHome, *args: str):
    return h.theme_cli(["status", *args])


def surfaces_of(doc: dict) -> dict:
    return {k: v["state"] for k, v in doc["surfaces"].items()}


def fake_bin(h: ThemeHome) -> Path:
    d = h.root / "fakebin"
    d.mkdir(exist_ok=True)
    fakes.install(d / "aibox", FAKE_AIBOX)
    fakes.install(d / "tmux", fakes.FAKE_TMUX)
    return d


def parse_menu(text: str) -> list[tuple[str, str, str]]:
    """(label, key, command) of the items of a display-menu command; a separator is the item ("", "", "") (a lone empty label)."""
    import shlex
    tokens = shlex.split(text.replace("\\\n", " "))
    if not tokens or tokens[0] != "display-menu":
        return []
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in ("-T", "-x", "-y", "-c", "-t", "-b", "-H", "-s", "-S") else 1
    items: list[tuple[str, str, str]] = []
    while i < len(tokens):
        if tokens[i] == "":  # a separator is the empty label alone
            items.append(("", "", ""))
            i += 1
        else:
            items.append((tokens[i], tokens[i + 1] if i + 1 < len(tokens) else "", tokens[i + 2] if i + 2 < len(tokens) else ""))
            i += 3
    return items


@journey("J-TH-09", "offline", ["TH-025", "TH-085", "TH-090", "TH-091"])
def j09(t: T) -> None:
    c = th(t)
    gold = c.fixture("chooser/cases.json")
    h = ThemeHome(t)
    h.write_marker(config_path=str(h.project / ".devcontainer" / "devcontainer.json"))
    cfg = str(h.project / ".devcontainer" / "devcontainer.json")
    with t.case("menus"):
        for case in sorted(p for p in (c.spec / "fixtures" / "render").iterdir() if p.is_dir()):
            inp = json.loads((case / "input.json").read_text())
            h.apply_input(inp)
            r, doc, _ = h.refresh_json("--scope", "tmux")
            got = h.generation_dir() / "theme" / "chooser.tmux"
            want = (case / "files" / "theme" / "chooser.tmux").read_text()
            with t.case(case.name):
                t.check(got.is_file() and got.read_text() == want, "chooser.tmux equals the golden", reqs="TH-090", result=r)
                items = parse_menu(want)
                themes = [(lb, k, cmd) for lb, k, cmd in items if "choose --theme" in cmd]
                t.check(all(k not in ("q", "R") for _l, k, _c in themes), "the reserved keys q and R are never given to a theme", reqs="TH-090")
                t.check(len({k for _l, k, _c in items if k}) == len([k for _l, k, _c in items if k]), "the shortcut keys are unique", reqs="TH-090")
                ts = (inp.get("themeSwitch") or {})
                if ts.get("enabled") is False:
                    t.check(not re.search(r"display-menu", got.read_text()), "disabled: the file holds only a comment, no menu", reqs="TH-090")
                else:
                    expect_toggle = ts.get("include-mode-toggle", True)
                    t.eq(any("--toggle-mode" in cmd for _l, _k, cmd in items), expect_toggle, "the toggle item exists iff include-mode-toggle", reqs="TH-090")
                    t.check(any(k == "q" for _l, k, _c in items) and any(k == "R" for _l, k, _c in items), "Cancel (q) and the restart item (R) exist", reqs="TH-090")
                    if expect_toggle:
                        t.check(any(k == "l" and "--toggle-mode" in cmd for _l, k, cmd in items) or len(themes) > 20, "the toggle takes l", reqs="TH-090")
                    t.check(all("run-shell -b" in cmd for _l, _k, cmd in items if "aibox-theme" in cmd), "every action runs under run-shell -b", reqs=["TH-090", "TH-091"])
    for i, row in enumerate(gold["apply"]):
        with t.case(f"apply {i}: {row['action']} {row.get('target')}"):
            h = ThemeHome(t)
            h.write_marker(config_path=cfg)
            cur = row["current"]
            inp = {"theme": cur["family"], "mode": cur["mode"], "signals": {"italic": True}} if cur else {"theme": "gruvbox", "mode": "dark"}
            if cur and cur["variant"]:
                inp["variant"] = cur["variant"]
            h.apply_input(inp)
            h.refresh_json("--scope", "tmux")
            fb = fake_bin(h)
            h.theme_bin = fb
            args = {"theme": ["choose", "--theme", row.get("target", "")], "toggle": ["choose", "--toggle-mode"]}[row["action"]]
            r = h.theme_cli(args)
            if "error" in row:
                t.eq(r.exit, 1, "the action exits 1", reqs="TH-091", result=r)
                t.check(not h.choice_path.exists(), "no choice file is written", reqs="TH-091")
                continue
            t.eq(r.exit, 0, "the action exits 0", reqs="TH-091", result=r)
            ch = json.loads(h.choice_path.read_text())
            t.eq(ch, {"schemaVersion": "aibox.theme-choice/v1", **row["expected"]}, "the choice file equals the golden", reqs=["TH-091", "TH-085"])
            t.eq(c.validate("theme-choice", ch), [], "the choice file validates", reqs="TH-085")
            t.eq(oct(stat.S_IMODE(h.choice_path.stat().st_mode)), "0o600", "mode 0600", reqs="TH-085")
            t.eq(oct(stat.S_IMODE(h.choice_path.parent.stat().st_mode)), "0o700", "directory 0700", reqs="TH-085")
            t.eq([x.name for x in h.choice_path.parent.iterdir() if x.name.startswith("theme-choice") and x.name != "theme-choice.json"], [], "no temporary file is left (rename)", reqs="TH-085")
            calls = [json.loads(x)["argv"] for x in (fb / "aibox-calls.jsonl").read_text().splitlines()] if (fb / "aibox-calls.jsonl").exists() else []
            # SPEC DEFECT TH-D1 (READINGS.md): J-TH-09 says `--config-path`; TH-091 and interfaces.json say `--config`. The requirement wins.
            t.eq(calls, [["refresh", "--scope", "tmux", "--config", cfg]], "aibox is run exactly once as `refresh --scope tmux --config <configPath>`", reqs="TH-091")
            tcalls = [x["argv"] for x in fakes.calls(fb, "tmux")]
            t.check(any("display-message" in a for a in tcalls), "the outcome is reported with display-message", reqs="TH-091", actual=tcalls[:3])
            t.check(not any("send-keys" in a for a in tcalls), "no send-keys", reqs="TH-073")
    with t.case("--clear"):
        h = ThemeHome(t)
        h.write_marker(config_path=cfg)
        h.apply_input({"theme": "gruvbox"})
        h.write_choice("dracula", "dark", None)
        fb = fake_bin(h)
        h.theme_bin = fb
        r = h.theme_cli(["choose", "--clear"])
        t.check(r.exit == 0 and not h.choice_path.exists(), "--clear removes the choice file", reqs=["TH-085", "TH-091"], result=r)
        calls = [json.loads(x)["argv"] for x in (fb / "aibox-calls.jsonl").read_text().splitlines()] if (fb / "aibox-calls.jsonl").exists() else []
        t.eq(len(calls), 1, "and refreshes once", reqs="TH-091", actual=calls)
        r = h.theme_cli(["choose", "--theme", "synthwave84"])
        t.check(r.exit != 0 and not h.choice_path.exists(), "a family id is not a variant id: refused, no file", reqs=["TH-091", "TH-093"], result=r)
        r = h.theme_cli(["choose"])
        t.eq(r.exit, 2, "no action is a usage error (exit 2)", reqs="TH-091", result=r)
    with t.case("a corrupt choice file"):
        h = ThemeHome(t)
        h.apply_input({"theme": "gruvbox", "mode": "dark"})
        write(h.choice_path, "{not json", 0o600)
        before = sha256_file(h.choice_path)
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.check(r.exit == 0, "refresh ignores the invalid choice file and succeeds", reqs="TH-025", result=r)
        s = json.loads((h.generation_dir() / "theme" / "selection.json").read_text())
        t.eq((s["id"], s["from"]), ("gruvbox-dark", "settings"), "the settings decide", reqs="TH-025")
        t.eq(sha256_file(h.choice_path), before, "the file is left in place", reqs=["TH-025", "TH-085"])
        # SPEC DEFECT TH-D2 (READINGS.md): theme-status.schema.json is closed and has no member for the ignored choice file that TH-025 and
        # interfaces.json errors.choice_invalid say status reports; the text format is where the suite reads it.
        r = status(h, "--format", "text")
        t.check("choice_invalid" in r.out + r.err or "choice" in (r.out + r.err).lower() and "invalid" in (r.out + r.err).lower(), "aibox-theme status reports the invalid choice file", reqs="TH-025", result=r)
        r = status(h, "--format", "json")
        try:
            t.eq(c.validate("theme-status", r.json()), [], "the JSON status still validates against the closed schema", reqs="TH-071")
        except ValueError:
            t.check(False, "status --format json prints JSON", reqs="TH-071", result=r)
        t.eq(sha256_file(h.choice_path), before, "status leaves the file in place", reqs="TH-071")


@journey("J-TH-11", "offline", ["TH-065", "TH-066", "TH-070", "TH-071", "TH-104"])
def j11(t: T) -> None:
    c = th(t)
    cases = c.fixture("liveness/cases.json")
    for case in cases:
        st = case["state"]
        with t.case(case["name"]):
            h = ThemeHome(t, theme_marker=st["markerState"])
            feats = dict(BASE_FEATURES) | ({THEME: {}} if st["featureSelected"] else {})
            h.write_signals(None, False, True)
            h.definition(theme_def(DOCUMENTED, features=feats))
            native = {"starship": ("starship.toml", "file"), "yazi": ("yazi", "directory")}
            for n in st["nativeOverrides"]:
                p, kind = native[n]
                (h.config / p).mkdir(parents=True) if kind == "directory" else write(h.config / p, "# mine\n")
            if st["tmuxServer"]:
                h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
                h.listen_server_socket()
            r, doc, _ = h.refresh_json("--scope", "tmux")
            t.check(r.exit == 0 and doc is not None, "the refresh does not fail", reqs="TH-065", result=r)
            d = (doc or {}).get("data", {})
            e = case["expected"]
            t.eq((d.get("rebuildRequired"), d.get("sessionRestartRequired")), (e["rebuildRequired"], e["sessionRestartRequired"]), "rebuildRequired and sessionRestartRequired equal the case", reqs=["TH-065", "TH-066"], result=r)
            t.eq(bool(h.theme_files()), e["renders"], "the theme part is written iff the case renders", reqs=["TH-065", "TH-070"])
            if not e["statusAvailable"] and e["surfaces"] is None:  # no aibox-theme exists: the flag of the refresh is the whole report (TH-070)
                continue
            before = tree_files(h.root / "home")
            ncalls = len(h.calls())
            naibox = len(h.calls("aibox"))  # the wrapper of the bin directory of aibox-theme records every start of aibox
            r2 = status(h, "--format", "json")
            t.check(r2.exit == 0, "aibox-theme status exits 0", reqs="TH-071", result=r2)
            try:
                doc2 = r2.json()
            except ValueError:
                t.check(False, "status prints JSON", reqs="TH-071", result=r2)
                continue
            t.eq(c.validate("theme-status", doc2), [], "status validates against theme-status.schema.json", reqs="TH-071")
            t.eq(surfaces_of(doc2), {k: v["state"] for k, v in e["surfaces"].items()}, "the surfaces equal the case", reqs=["TH-070", "TH-071"])
            t.eq((doc2["rebuildRequired"], doc2["sessionRestartRequired"]), (e["rebuildRequired"], False), "status carries the same flags", reqs=["TH-066", "TH-070"])
            t.eq(tree_files(h.root / "home"), before, "status changes no file", reqs="TH-071")
            writes = [x for x in h.calls("tmux")[ncalls:] if x["argv"] and x["argv"][0] not in ("list-panes", "list-windows", "show-options", "display-message", "has-session", "-V", "list-clients", "show-environment")]
            t.eq(writes, [], "status issues no tmux command that changes state", reqs="TH-071")
            t.check(not h.calls("aibox")[naibox:], "status starts no aibox", reqs="TH-071")
            if case["name"] == "theme-edit-live":
                want = c.fixture("status/live.json")
                got = dict(doc2)
                for k in ("generation",):
                    got[k] = want[k] if re.fullmatch(r"[0-9a-f]{12}", str(got.get(k))) else got.get(k)
                t.eq(got, want, "status equals fixtures/status/live.json (the generation id aside)", reqs="TH-071")
                t.eq(doc2["generation"], h.current_id(), "generation names the current generation", reqs="TH-071")
                sel = json.loads((h.generation_dir() / "theme" / "selection.json").read_text())
                t.eq(doc2["selection"], sel, "selection is the selection.json of the current generation (status resolves nothing)", reqs="TH-071")
            if case["name"] == "feature-selected-marker-incompatible":
                want = c.fixture("status/marker-incompatible.json")
                t.eq({k: doc2[k] for k in ("surfaces", "generation", "selection", "rebuildRequired")} | {"installed": doc2["installed"]},
                     {k: want[k] for k in ("surfaces", "generation", "rebuildRequired", "installed")} | {"selection": want.get("selection")}, "status equals fixtures/status/marker-incompatible.json (the version aside)", reqs=["TH-070", "TH-104"])
            if case["name"] == "feature-deselected-still-installed":
                want = c.fixture("status/deselected.json")
                t.eq({k: doc2.get(k) for k in ("surfaces", "generation", "selection", "rebuildRequired", "installed")},
                     {k: want.get(k) for k in ("surfaces", "generation", "selection", "rebuildRequired", "installed")}, "status equals fixtures/status/deselected.json", reqs="TH-070")
    with t.case("native starship (fixtures/status/native-starship.json)"):
        h = ThemeHome(t)
        h.write_signals(None, False, True)
        h.definition(theme_def({"theme": "gruvbox"}))
        write(h.config / "starship.toml", "# mine\n")
        h.refresh_json("--scope", "tmux")
        want = c.fixture("status/native-starship.json")
        if want["surfaces"]["tmux"]["state"] == "live":
            h.listen_server_socket()
        r = status(h, "--format", "json")
        got = r.json()
        got["generation"] = want["generation"] if got.get("generation") else None
        t.eq(got, want, "status equals the fixture", reqs=["TH-070", "TH-071"], result=r)
    with t.case("a stale tmux socket is no server"):
        h = ThemeHome(t)
        h.write_signals(None, False, True)
        h.definition(theme_def({"theme": "gruvbox"}))
        h.refresh_json("--scope", "tmux")
        sock = h.stale_server_socket()
        before = tree_files(h.root / "home")
        r = status(h, "--format", "json")
        try:
            t.eq(r.json()["surfaces"]["tmux"]["state"], "next_session", "a socket file without a listener reads as no server", reqs=["TH-070", "TH-071"], result=r)
        except (ValueError, KeyError):
            t.check(False, "status prints JSON for a stale socket", reqs="TH-071", result=r)
        t.eq(tree_files(h.root / "home"), before, "status leaves the stale socket in place and changes no file", reqs="TH-071")
        t.check(sock.exists(), "the stale socket file still exists", reqs="TH-071")
        h.listen_server_socket()
        r = status(h, "--format", "json")
        try:
            t.eq(r.json()["surfaces"]["tmux"]["state"], "live", "a socket with a listener reads as a running server", reqs=["TH-070", "TH-071"], result=r)
        except (ValueError, KeyError):
            t.check(False, "status prints JSON for a live socket", reqs="TH-071", result=r)
    with t.case("version"):
        h = ThemeHome(t)
        r = h.theme_cli(["--version"])
        t.check("1.0.0" in r.out, "aibox-theme --version prints the feature version 1.0.0", reqs="TH-104", result=r)
        mk = json.loads((h.marker_root / "theme" / "feature.json").read_text())
        t.eq(mk["featureVersion"], "1.0.0", "the marker holds the feature version", reqs="TH-104")


def make_native(root: Path, rel: str, kind: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if kind == "file":
        p.write_text("# mine\n")
    elif kind == "directory":
        p.mkdir()
        (p / "init.lua").write_text("-- mine\n")
    elif kind == "symlink-file":
        tgt = root.parent / "real-file"
        tgt.write_text("# real\n")
        p.symlink_to(tgt)
    elif kind == "symlink-directory":
        tgt = root.parent / "real-dir"
        tgt.mkdir(exist_ok=True)
        (tgt / "init.lua").write_text("-- real\n")
        p.symlink_to(tgt)
    elif kind == "symlink-broken":
        p.symlink_to(root.parent / "nowhere")
    else:
        raise ValueError(kind)


def native_hashes(h: ThemeHome, rels: list[str]) -> dict:
    out = {}
    for rel in rels:
        p = h.config / rel
        if p.is_symlink():
            out[rel] = ("l", os.readlink(p), sha256_file(p) if p.is_file() else None)
        elif p.is_dir():
            out[rel] = ("d", {k: v for k, v in tree_files(p).items()})
        elif p.is_file():
            out[rel] = ("f", sha256_file(p))
    return out


@journey("J-TH-12", "offline", ["TH-025", "TH-054", "TH-061", "TH-080", "TH-081", "TH-083", "TH-085"])
def j12(t: T) -> None:
    c = th(t)
    cases = c.fixture("overrides/cases.json")
    themes = [("nord", "dark"), ("dracula", "dark"), ("solarized", "light"), ("gruvbox", "dark"), ("nord", "dark")]
    plain_bytes: dict[str, bytes] | None = None
    for case in cases:
        with t.case(case["name"]):
            h = ThemeHome(t)
            h.write_marker(config_path=str(h.project / ".devcontainer" / "devcontainer.json"))
            for rel, kind in case["existing"].items():
                make_native(h.config, rel, kind)
            rels = list(case["existing"])
            before = native_hashes(h, rels)
            for i, (fam, mode) in enumerate(themes):
                h.apply_input({"theme": fam, "mode": mode, "signals": {"italic": True}})
                r, doc, _ = h.refresh_json("--scope", "tmux")
                t.check(r.exit == 0, f"refresh {i + 1} succeeds", reqs="TH-080", result=r)
            h.write_choice("tokyo-night", "dark", "storm")
            fake = h.root / "fakebin"
            hashes_choice = sha256_file(h.choice_path)
            h.apply_input({"theme": "nord", "mode": "dark", "signals": {"italic": True}})
            r, doc, _ = h.refresh_json("--scope", "tmux")
            t.eq(native_hashes(h, rels), before, "every native file, link target and link text is equal after five refreshes", reqs=["TH-081", "TH-080"])
            t.eq(sha256_file(h.choice_path), hashes_choice, "the choice file is unchanged by refreshes", reqs=["TH-081", "TH-085"])
            rs = status(h, "--format", "json")
            try:
                st = rs.json()
            except ValueError:
                t.check(False, "status prints JSON", reqs="TH-080", result=rs)
                continue
            t.eq(c.validate("theme-status", st), [], "status validates", reqs="TH-071")
            for k, want in case["expected"].items():
                got = {m: st["surfaces"][k].get(m) for m in ("source", "rule", "path", "symlink")}
                t.eq(got, {m: want[m] for m in ("source", "rule", "path", "symlink")}, f"surface {k}: source, rule, path and symlink equal the case", reqs=["TH-080", "TH-071"])
                if want.get("reason"):
                    t.check(want["reason"] in json.dumps(st["surfaces"][k]), f"surface {k}: the reason {want['reason']} is reported", reqs="TH-080", actual=st["surfaces"][k])
            # the generation bytes are equal with and without the native files
            files = h.theme_files()
            files.pop("theme/selection.json", None)
            h2 = ThemeHome(t)
            h2.apply_input({"theme": "nord", "mode": "dark", "signals": {"italic": True}})
            h2.write_choice("tokyo-night", "dark", "storm")  # the same choice file as h: only the native files differ between the two homes
            h2.refresh_json("--scope", "tmux")
            files2 = h2.theme_files()
            files2.pop("theme/selection.json", None)
            sel1 = json.loads((h.generation_dir() / "theme" / "selection.json").read_text()); sel2 = json.loads((h2.generation_dir() / "theme" / "selection.json").read_text())
            sel1.pop("from", None); sel2.pop("from", None)
            t.check(files == files2, "the generation bytes do not depend on the native files (the choice file aside)", reqs="TH-061", actual=sorted(k for k in set(files) | set(files2) if files.get(k) != files2.get(k)))
            # env.sh agrees with the status for Starship (the -f test)
            envsh = h.generation_dir() / "theme" / "env.sh"
            out = subprocess_env(h, envsh)
            native_star = case["expected"]["starship"]["source"] == "native"
            t.eq("STARSHIP_CONFIG=UNSET" in out, native_star, "env.sh leaves STARSHIP_CONFIG unset iff the native starship.toml counts (the -f test)", reqs=["TH-054", "TH-080"], actual=out[:200])
            # show prints the generated bytes
            r = h.theme_cli(["show", "starship"])
            t.check(r.exit == 0 and r.stdout == (h.generation_dir() / "theme" / "starship.toml").read_bytes(), "show starship prints the generated bytes", reqs="TH-083", result=r)
            t.eq(native_hashes(h, rels), before, "status and show change no native file", reqs="TH-081")
    with t.case("show without a generation"):
        h = ThemeHome(t)
        r = h.theme_cli(["show", "starship"])
        t.eq(r.exit, 1, "show fails with exit 1 where there is no generation", reqs="TH-083", result=r)
        t.check(bool((r.err + r.out).strip()), "and a message", reqs="TH-083")
    with t.case("rc files win"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord", "mode": "dark"})
        h.refresh_json("--scope", "tmux")
        envsh = h.generation_dir() / "theme" / "env.sh"
        import subprocess
        e = {"PATH": "/usr/bin:/bin", "HOME": str(h.home), "STARSHIP_CONFIG": "/mine/starship.toml", "EZA_COLORS": "mine"}
        cp = subprocess.run(["bash", "--norc", "--noprofile", "-c", f". {envsh}; echo \"S=$STARSHIP_CONFIG E=$EZA_COLORS\""], env=e, capture_output=True, text=True)
        t.check("E=mine" in cp.stdout, "EZA_COLORS set by the rc files is not overwritten", reqs="TH-081", actual=cp.stdout)
    with t.case("choose does not touch native files"):
        h = ThemeHome(t)
        h.write_marker(config_path=str(h.project / ".devcontainer" / "devcontainer.json"))
        h.apply_input({"theme": "gruvbox"})
        make_native(h.config, "starship.toml", "file")
        make_native(h.config, "tmux/user.conf", "file")
        before = native_hashes(h, ["starship.toml", "tmux/user.conf"])
        fb = fake_bin(h)
        h.theme_bin = fb
        r = h.theme_cli(["choose", "--theme", "dracula"])
        t.eq(r.exit, 0, "choose succeeds", reqs="TH-085", result=r)
        t.eq(native_hashes(h, ["starship.toml", "tmux/user.conf"]), before, "native files are equal after choose", reqs="TH-081")
        t.eq(sorted(str(p.relative_to(h.root)) for p in h.root.rglob("*") if p.is_file() and "fakebin" not in str(p) and h.state.as_posix() in str(p) and p.name == "theme-choice.json"), [str(h.choice_path.relative_to(h.root))], "choose wrote only the choice file below the state directory", reqs="TH-105")


def subprocess_env(h: ThemeHome, envsh: Path) -> str:
    import subprocess
    e = {"PATH": "/usr/bin:/bin", "HOME": str(h.home), "XDG_CONFIG_HOME": str(h.config), "LANG": "C"}
    cp = subprocess.run(["bash", "--norc", "--noprofile", "-c", f". {envsh}; echo \"STARSHIP_CONFIG=${{STARSHIP_CONFIG-UNSET}}\""], env=e, capture_output=True, text=True)
    return cp.stdout
