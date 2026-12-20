"""J-PV-09 (Yazi assets, plugins, harness), J-PV-10 (preview controls and helpers), J-PV-11 (Vim configuration)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import tomllib
from pathlib import Path

from .lib import FEATURE_SRC, Box, MissingInput, T, exe_of, journey, pv, run, tree_files, write

def find_assets(t: T) -> Path:
    """READINGS PV-R11: the spec fixes the installed paths, not the layout of the Feature source; the asset root is the directory
    below features/src/workspace/preview that holds yazi/yazi.toml (the package root `share/`, or the source directory itself)."""
    base = t.tools.repo / FEATURE_SRC
    if not base.is_dir():
        raise MissingInput(FEATURE_SRC, "the Feature source of workspace/preview")
    hits = sorted(base.glob("**/yazi/yazi.toml"))
    if not hits:
        raise MissingInput(f"{FEATURE_SRC}/**/yazi/yazi.toml", "the Yazi assets of the Feature")
    return hits[0].parent.parent


def lua_literal(v) -> str:
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "{" + ",".join(lua_literal(x) for x in v) + "}"
    return "{" + ",".join(f"[{json.dumps(k)}]={lua_literal(x)}" for k, x in v.items()) + "}"


@journey("J-PV-09", "offline", ["PV-032", "PV-061", "PV-070", "PV-071", "PV-072", "PV-073", "PV-074", "PV-079", "PV-231"])
def j09(t: T) -> None:
    c = pv(t)
    I = c.interfaces
    root = find_assets(t)
    y = root / "yazi"
    with t.case("asset tree against yaziRules"):
        files = [p for p in sorted(y.rglob("*")) if p.is_file() or p.is_symlink()]
        t.check(0 < len(files) <= 64, "at most 64 files", reqs="PV-073", actual=len(files))
        sums = {}
        # PV-R20: the asset SHA256SUMS is made by the installer (it is not part of the Feature source), so it is read from the installed result
        from . import install as imod
        installed = imod.probe(t)
        asset_root = installed["rootPath"] / "usr/local/share/aibox/1.0.0/preview"
        sp = asset_root / "SHA256SUMS"
        for ip in sorted((asset_root / "yazi").rglob("*")) if (asset_root / "yazi").is_dir() else []:
            if ip.is_file():
                t.eq(stat.S_IMODE(ip.lstat().st_mode), 0o644, f"installed yazi/{ip.relative_to(asset_root / 'yazi').as_posix()} has mode 0644", reqs="PV-073")
        if t.check(sp.is_file(), "SHA256SUMS sits next to the installed yazi/", reqs="PV-073"):
            for ln in sp.read_text().splitlines():
                if ln.strip():
                    h, n = ln.split(None, 1)
                    sums[n.strip().lstrip("*")] = h
        imod.cleanup(installed)
        for p in files:
            rel = "yazi/" + p.relative_to(y).as_posix()
            st = p.lstat()
            t.check(stat.S_ISREG(st.st_mode) and not p.is_symlink(), f"{rel} is a regular file, not a link", reqs="PV-073")
            t.check(not (st.st_mode & 0o111), f"{rel} is not executable", reqs="PV-073")
            t.check(st.st_size <= 1048576, f"{rel} is at most 1048576 bytes", reqs="PV-073")
            t.check(p.name != "theme.toml" or p.parent != y, "no asset is named yazi/theme.toml", reqs=["PV-073", "PV-074"])
            try:
                p.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                t.check(False, f"{rel} is UTF-8", reqs="PV-073")
            t.eq(sums.get(rel), hashlib.sha256(p.read_bytes()).hexdigest(), f"{rel} is in SHA256SUMS with its digest", reqs="PV-073")
        t.eq(sorted({str(p.relative_to(y).parts[1]) for p in files if p.relative_to(y).parts[0] == "plugins"}), sorted(f"{n}.yazi" for n in I["yazi"]["plugins"]),
             "plugin directories are exactly the plugins of yazi.plugins, named <name>.yazi", reqs=["PV-072", "PV-073"])
        for n in I["yazi"]["removedPlugins"]:
            t.check(not (y / "plugins" / n).exists(), f"{n} (a removed plugin) does not exist", reqs="PV-072")
        t.check((y / "init.lua").is_file(), "init.lua exists", reqs="PV-072")
    with t.case("yazi.toml"):
        toml = tomllib.loads((y / "yazi.toml").read_text())
        s = I["yazi"]["settings"]
        for sec in ("mgr", "preview", "opener"):
            t.eq(toml.get(sec), s[sec], f"[{sec}] equals yazi.settings.{sec}", reqs="PV-070")
        t.eq((toml.get("open") or {}).get("rules"), s["open"]["rules"], "open rules equal yazi.settings", reqs="PV-070")
        t.check("manager" not in toml, "no section named manager (ignored by Yazi 25)", reqs="PV-070")
        plug = toml.get("plugin") or {}
        t.eq(plug.get("prepend_fetchers"), I["yazi"]["fetchers"], "the fetchers equal yazi.fetchers", reqs="PV-070")
        t.eq(plug.get("prepend_previewers"), c.fixture("yazi/previewers.golden.json"), "the previewer rows equal previewers.golden.json (one case-insensitive row per extension)", reqs=["PV-070", "PV-032"])
    with t.case("keymap.toml"):
        km = tomllib.loads((y / "keymap.toml").read_text())
        gold = c.fixture("yazi/keymap.golden.json")
        t.eq(len(gold), 25, "(fixture) 25 bindings", reqs="PV-071")
        t.eq((km.get("mgr") or {}).get("prepend_keymap"), gold, "prepend_keymap equals keymap.golden.json (25 bindings with descriptions)", reqs="PV-071")
        t.eq([k for k in km if k != "mgr"] + [k for k in km.get("mgr", {}) if k != "prepend_keymap"], [], "no other binding table", reqs="PV-071")
        for b in (km.get("mgr") or {}).get("prepend_keymap", []):
            if re.search(r"\bgit\b", json.dumps(b["run"]).replace("git-status", "")):
                t.check(False, f"the key {b['on']} runs a program of the repository through git directly (PV-231: only aibox-preview git-status)", reqs=["PV-071", "PV-231"])
    with t.case("static reads of the plugins and installer"):
        for p in sorted((y / "plugins").rglob("*.lua")) + [y / "init.lua"]:
            src = p.read_text()
            t.check(not re.search(r"os\.execute|io\.popen|sh\s+-c|sh -lc|bash\s+-c", src), f"{p.relative_to(y)} builds no shell command", reqs=["PV-050", "PV-032"])
            t.check(not re.search(r'arg\(\s*"(add|commit|checkout|reset|stash|pull|push|fetch|gc|config|clean|rm|mv|merge|rebase|apply|update-index|restore|switch|tag|branch)"', src),
                    f"{p.relative_to(y)} starts git with no subcommand that writes", reqs="PV-079")
        for plug in ("git", "status-git", "dir-preview"):
            psrc = (y / "plugins" / f"{plug}.yazi" / "main.lua").read_text()
            t.check("git-status" in psrc and not re.search(r'Command\(\s*"git"', psrc), f"{plug} reads git only through aibox-preview git-status (PV-231)", reqs=["PV-079", "PV-231"])
        inst = root.parent / "install.sh"
        srcs = [p for p in sorted((t.tools.repo / FEATURE_SRC).rglob("*")) if p.is_file() and p.suffix in (".sh", "") and "yazi" not in p.parts]
        for p in srcs:
            try:
                txt = p.read_text()
            except UnicodeDecodeError:
                continue
            if p.name == "install.sh":
                t.check(not re.search(r"(~|\$HOME|/home/|/root)[^\n]*(>|tee|cp |install |mkdir)|(>|tee|cp |install |mkdir)[^\n]*(~/|\$HOME|/home/|/root/)", txt), "install.sh writes nothing below a home directory", reqs=["PV-073", "PV-074"])
                t.check("/etc/profile.d" not in "\n".join(ln for ln in txt.splitlines() if not ln.lstrip().startswith("#")), "install.sh writes no /etc/profile.d file", reqs="PV-003")
    with t.case("aibox-preview check and yazi"):
        for with_yazi in (False, True):
            box = Box(t, label="yz", fakes=["yazi"] if with_yazi else [], seccomp="ok")
            if with_yazi:
                box.set("yazi", stdout="Yazi 25.5.31 (Homebrew 2025-05-31)\n")
            r = box.preview(["check", "--format", "json"])
            ids = [f["id"] for f in (json.loads(r.out) if r.out.strip() else {}).get("findings", [])]
            t.eq("yazi_absent" in ids, not with_yazi, "check reports yazi_absent only where Yazi is missing", reqs="PV-074", result=r)
    plugin_harness(t, c, I, y)
    real_yazi(t, c, I, y)


def plugin_harness(t: T, c, I, y: Path) -> None:
    lua = t.tools.lua or shutil.which("lua5.4")
    if not lua:
        t.missing("lua5.4", "the plugin harness needs lua5.4 (not in localhost/aibox-docs-build:go1.27.0; run the suite in the private image localhost/aibox-docs-build:v113t, README)", ["PV-072", "PV-061"])
        return
    hdir = c.path("fixtures/yazi/harness")
    cases = c.fixture("yazi/harness/cases.json")["cases"]
    extra = [{"id": "p07-toggle-wrap", "plugin": "preview-options", "entry": "entry", "skip": 0, "job": {"args": ["toggle-wrap"]}, "helper": {"exit": 0}, "env": {"XDG_CACHE_HOME": "/cachehome"}, "expectFlagFile": "line-wrap"}]
    work = t.tmp("lua")
    for case in cases + extra:
        with t.case(case["id"]):
            if "env" not in case:
                case = {**case, "env": {"XDG_CACHE_HOME": "/cachehome"}}
            f = work / (case["id"] + ".lua")
            f.write_text("return {[%s]=%s}\n" % (json.dumps(case["id"]), lua_literal(case)))
            r = run([lua, str(hdir / "run.lua"), str(y), case["plugin"], str(f), case["id"]], env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work)}, cwd=work, timeout=30)
            if not t.check(r.exit == 0, "the plugin runs against the stub using only the API names that it defines", reqs="PV-072", result=r):
                continue
            calls = [ln.replace("\t", " ") for ln in r.out.splitlines()]
            if "expectCalls" in case:
                t.eq(calls, case["expectCalls"], "the recorded calls equal the case", reqs=["PV-072", "PV-061"], result=r)
                if case["helper"].get("exit") != 0 or case["helper"].get("crash") or case["helper"].get("timeout") or "not json" in case["helper"].get("stdout", ""):
                    t.check("ui.Text preview failed" in calls and not any("error" in x.lower() for x in calls), "a failing helper shows the one-line card `preview failed` and never an error", reqs="PV-061", actual=calls)
                t.check(calls and calls[0].startswith("spawn aibox-preview render "), "the helper is spawned with an argument vector (a name with spaces and `;` stays one argument)", reqs=["PV-050", "PV-032"], actual=calls[:1])
            if "expectFlagFile" in case:
                t.check(any(case["expectFlagFile"] in x for x in calls) and any("aibox-yazi-preview-options" in x for x in calls), "the toggle works on the flag file of yazi.optionFlags", reqs="PV-075", actual=calls)
                t.check(not any(x.startswith("spawn sh") or x.startswith("spawn bash") for x in calls), "and starts no shell", reqs="PV-050", actual=calls)


def tmux_screen(sock: str, secs: float = 0.0) -> str:
    import time
    time.sleep(secs)
    return subprocess.run(["tmux", "-L", sock, "capture-pane", "-p"], capture_output=True, text=True).stdout


def real_yazi(t: T, c, I, y: Path) -> None:
    """The stub of the harness is a model of the Yazi API (premise U3); here the plugin and the configuration of the Feature run in the REAL
    Yazi of the pin, inside a tmux pane of the gate image (READINGS PV-R23). The image installs the archive only after its SHA-256 equals the
    digest that the producer lists (tools/docs-build/Containerfile); a Yazi of another version fails this case."""
    import time
    pin = json.loads((t.tools.repo / FEATURE_SRC / "pins.json").read_text()).get("yaziPin") if (t.tools.repo / FEATURE_SRC / "pins.json").exists() else None
    pin = pin or I["yazi"].get("pin") or "26.9.1"
    with t.case("plugin and configuration in the real Yazi of the pin"):
        yz, tm = shutil.which("yazi"), shutil.which("tmux")
        if not t.check(bool(yz and tm), "yazi and tmux are in the gate image", reqs="PV-072", actual=[yz, tm]):
            return
        ver = run([yz, "--version"], env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(t.tmp("yzv"))}, cwd=t.tmp("yzc"), timeout=30)
        t.check(f"Version: {pin} " in ver.out, "yazi --version prints the pinned version", reqs="PV-070", actual=ver.out.splitlines()[:2])
        work = t.tmp("realyazi")
        cfg, state, proj, bind = work / "cfg", work / "state", work / "proj", work / "bin"
        for d in (state, proj, bind):
            d.mkdir(parents=True)
        shutil.copytree(y, cfg)
        (proj / "a.md").write_text("# Hello preview\n\nbody text here\n")
        (proj / "b.json").write_text('{"alpha": 1, "beta": [1, 2]}\n')
        (proj / "c.txt").write_text("plain\n")
        pv_bin = Path(exe_of(t, "aibox_preview"))
        shutil.copy2(pv_bin, bind / "aibox-preview")
        sock = f"pvy{os.getpid()}"
        env = {"PATH": f"{bind}:/usr/local/bin:/usr/bin:/bin", "HOME": str(work), "YAZI_CONFIG_HOME": str(cfg), "XDG_STATE_HOME": str(state),
               "XDG_CACHE_HOME": str(work / "cache"), "TERM": "xterm-256color", "LANG": "C.UTF-8"}

        def session(cmdline: str, keys: list[str]) -> list[str]:
            subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)
            envs = " ".join(f"{k}={json.dumps(v)}" for k, v in env.items())
            subprocess.run(["tmux", "-L", sock, "-f", "/dev/null", "new-session", "-d", "-x", "140", "-y", "40", f"cd {proj} && env {envs} {cmdline}"], check=True, capture_output=True)
            screens = []
            try:
                time.sleep(2.5)
                screens.append(tmux_screen(sock))
                for k in keys:
                    subprocess.run(["tmux", "-L", sock, "send-keys", k], capture_output=True)
                    screens.append(tmux_screen(sock, 1.5))
            finally:
                subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)
            return screens

        screens = session(yz, ["j", "j"])
        a, b, c3 = screens[0], screens[1], screens[2]
        t.check("Hello preview" in a and "preview failed" not in a, "the plugin shows the Markdown preview in the preview pane (first entry)", reqs=["PV-032", "PV-072"], actual=a[-600:])
        t.check("alpha" in b and "preview failed" not in b, "and the JSON preview of the next entry", reqs=["PV-032", "PV-072"], actual=b[-600:])
        log = (state / "yazi/yazi.log")
        logtxt = log.read_text(errors="replace") if log.exists() else ""
        bad = [ln for ln in logtxt.splitlines() if "ERROR" in ln and ("lua" in ln.lower() or "aibox" in ln.lower() or "plugin" in ln.lower())]
        t.check(not bad and "attempt to" not in logtxt, "Yazi logs no plugin or Lua error for the Feature's configuration and plugins", reqs="PV-072", actual=bad[:3])
        # the helper failing (exit 1): the one-line card, never an error pane
        (bind / "aibox-preview").write_text("#!/bin/sh\nexit 1\n")
        (bind / "aibox-preview").chmod(0o755)
        screens = session(yz, [])
        t.check("preview failed" in screens[0] and "attempt to" not in screens[0] and "Error" not in screens[0], "a failing helper shows the card `preview failed` and no error (real Yazi)", reqs="PV-061", actual=screens[0][-400:])


# ------------------------------------------------------------------------------------------------------ J-PV-10

def size_bytes(s: str) -> float:
    m = re.fullmatch(r"([0-9.]+)([KMG]?)", s)
    return float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2)] if m else -1


@journey("J-PV-10", "offline", ["PV-041", "PV-071", "PV-072", "PV-075", "PV-076", "PV-077", "PV-078"])
def j10(t: T) -> None:
    c = pv(t)
    I = c.interfaces
    root = find_assets(t)
    km = tomllib.loads((root / "yazi" / "keymap.toml").read_text())["mgr"]["prepend_keymap"]
    t.eq(km, c.fixture("yazi/keymap.golden.json"), "keymap.toml equals the 25 bindings of keymap.golden.json", reqs="PV-071")
    by = {tuple(b["on"]): b for b in km}
    def run_of(*on):
        return json.dumps((by.get(tuple(on)) or {}).get("run", ""))
    with t.case("keys"):
        t.check("seek 5" in run_of("J") and "seek -5" in run_of("K"), "J and K seek the preview by 5 lines", reqs="PV-075", actual=(run_of("J"), run_of("K")))
        t.check(("j",) not in by and ("k",) not in by, "j and k keep moving the selection (no binding overrides them)", reqs="PV-075")
        for k in (("g", "s"), ("g", "c")):
            t.check("aibox-preview git-status" in run_of(*k) and " git " not in run_of(*k).replace("git-status", ""), f"g {k[1]} runs aibox-preview git-status, not git (PV-231)", reqs=["PV-071", "PV-078", "PV-231"], actual=run_of(*k))
        t.check("toggle-numbers" in run_of("w", "n") and "toggle-wrap" in run_of("w", "l"), "w n and w l toggle the flags of yazi.optionFlags", reqs="PV-075", actual=(run_of("w", "n"), run_of("w", "l")))
        t.check("vim -R" in run_of("w", "v"), "w v opens the file with vim -R", reqs="PV-076", actual=run_of("w", "v"))
        t.check("--mode text" in run_of("w", "h") and "less -R -S" in run_of("w", "h"), "w h pages the text rendering with less -R -S", reqs=["PV-076", "PV-041"], actual=run_of("w", "h"))
        t.check("aibox-preview tree" in run_of("w", "s") or "aibox-size-tree" in run_of("w", "s"), "w s runs the tree helper", reqs="PV-077", actual=run_of("w", "s"))
        t.check("aibox-preview view" in run_of("p") or "view" in run_of("p"), "p runs aibox-preview view", reqs="PV-078", actual=run_of("p"))
        for k in ("p", "d", "f", "n", "c"):
            t.check("aibox-copy" in run_of("c", k), f"c {k} copies through aibox-copy", reqs="PV-078", actual=run_of("c", k))
        t.check(any(b["on"][0] == "z" for b in km), "the z keys toggle the panes", reqs="PV-078")
        for k in (("<Enter>",), ("e",), ("O",)):
            t.check(k in by, f"{k[0]} is bound", reqs="PV-076")
        t.check("open-in-editor" in run_of("e"), "e opens the popup editor", reqs="PV-076", actual=run_of("e"))
    # edit
    for name in ("a b", "a;b", "$(touch pwned)", "-dash"):
        for in_tmux in (True, False):
            with t.case(f"edit {name!r} tmux={in_tmux}"):
                box = Box(t, label="edit", fakes=["tmux", "vim"], seccomp=None)
                p = box.file(name, "x")
                env = {"TMUX": "/tmp/tmux-0/default,1,0" if in_tmux else None, "EDITOR": "vim -u NONE"}
                r = box.preview(["edit", str(p)], extra=env, timeout=30)
                real = os.path.realpath(p)
                if in_tmux:
                    recs = box.records("tmux")
                    t.eq([x["argv"] for x in recs], [["display-popup", "-E", "-w", "100%", "-h", "100%", "-d", os.path.dirname(real), "vim", "-u", "NONE", real]],
                         "tmux display-popup with the editor and the file as separate arguments", reqs="PV-076", result=r)
                else:
                    recs = box.records("vim")
                    t.eq([x["argv"] for x in recs], [["-u", "NONE", real]], "the editor is executed directly with the file", reqs="PV-076", result=r)
                t.check(not (box.ws / "pwned").exists() and not Path("pwned").exists(), "no command substitution ever runs", reqs="PV-076")
    with t.case("edit default editor"):
        box = Box(t, label="edit2", fakes=["vim"], seccomp=None)
        p = box.file("f.txt", "x")
        r = box.preview(["edit", str(p)], extra={"EDITOR": None, "TMUX": None})
        t.eq([x["argv"] for x in box.records("vim")], [[os.path.realpath(p)]], "EDITOR unset: vim", reqs="PV-076", result=r)
        r = box.run("aibox_preview", [str(p)], argv0="open-in-editor", extra={"EDITOR": None, "TMUX": None})
        t.eq(len(box.records("vim")), 2, "open-in-editor is the alias of aibox-preview edit", reqs="PV-076", result=r)
    # tree
    with t.case("tree"):
        box = Box(t, label="tree", seccomp=None)
        w = box.ws / "t"
        (w / "sub").mkdir(parents=True)
        (w / "Zed").mkdir()
        write(w / "sub" / "big.bin", b"x" * (1 << 20))
        write(w / "alpha.txt", "a")
        os.symlink(w / "sub", w / "link-to-sub")
        (w / "locked").mkdir()
        write(w / "locked" / "f", "x")
        os.chmod(w / "locked", 0)
        r = box.preview(["tree", str(w)], timeout=60)
        lines = r.out.splitlines()
        t.check(r.exit == 0 and lines and lines[0].split() == "TREE MODE LINKS OWNER GROUP MODIFIED SIZE".split(), "the header is `TREE  MODE  LINKS  OWNER  GROUP  MODIFIED  SIZE`", reqs="PV-077", result=r)
        body = "\n".join(lines)
        t.check("├──" in body and "└──" in body, "branch glyphs are drawn", reqs="PV-077")
        names = [re.sub(r"^[│ ]*[├└]── ", "", ln.split("  ")[0]).strip().rstrip("/") for ln in lines[1:]]     # PV-R17: a trailing / on a directory name is not specified
        t.check("link-to-sub" in names and not any(n == "big.bin" for n in names[names.index("link-to-sub") + 1: names.index("link-to-sub") + 2]) if "link-to-sub" in names else False, "a symbolic link is shown and not followed", reqs="PV-077", actual=names)
        first_dirs = [n for n in names if n in ("locked", "sub", "Zed")]
        t.check("alpha.txt" in names and names.index("alpha.txt") > max([names.index(n) for n in first_dirs if n in names] or [-1]), "directories come first", reqs="PV-077", actual=names)
        sizes = {}
        for ln in lines[1:]:
            m = re.search(r"(\S+)$", ln)
            nm = re.sub(r"^[│ ]*[├└]── ", "", ln.split("  ")[0]).strip().rstrip("/")
            if m:
                sizes[nm] = size_bytes(m.group(1))
        t.check(sizes.get("sub", 0) >= 900 * 1024, "a directory row shows the total including its children", reqs="PV-077", actual=sizes)
        os.chmod(w / "locked", 0o755)
    with t.case("tree: as a non-root user (owner and group columns, an unreadable directory)"):
        if os.geteuid() != 0:
            t.note("tree as a non-root user: the harness itself is not root, so the owner and group of other users cannot be built; the host journey covers it")
        else:
            import pwd, grp
            base = Path(tempfile.mkdtemp(prefix="pv13-tree-", dir=str(t.tools.work)))
            os.chmod(base, 0o755)
            w = base / "t"
            (w / "mine").mkdir(parents=True)
            (w / "locked").mkdir()
            write(w / "mine" / "f.txt", "x")
            write(w / "root-owned.txt", "y")
            write(w / "locked" / "hidden", "z")
            os.chown(w / "mine", 65534, 65534)
            os.chown(w / "mine" / "f.txt", 65534, 65534)
            os.chmod(w / "locked", 0)
            for d in (w, w / "mine"):
                os.chmod(d, 0o755)
            try:
                env = {"PATH": "/usr/bin:/bin", "HOME": str(base), "LANG": "C.UTF-8"}
                try:
                    r = subprocess.run([t.tools.aibox_preview, "tree", str(w)], user=65534, group=65534, extra_groups=[], env=env, capture_output=True, timeout=60, text=True)
                except OSError as e:      # the executable cannot be started by the unprivileged user: a failed check, not a harness error
                    t.check(False, "aibox-preview tree starts as an unprivileged user", reqs="PV-077", actual=str(e))
                    r = subprocess.CompletedProcess([], 126, "", str(e))
                rows = {}
                for ln in r.stdout.splitlines()[1:]:
                    m = re.match(r"^(?:[│ ]*[├└]── )?(\S+)\s+(.*)$", ln)
                    if m:
                        rows[m.group(1).rstrip("/")] = [m.group(1)] + m.group(2).split()      # name, mode, links, owner, group, date, time, size
                t.check(r.stdout.splitlines()[:1] and r.stdout.splitlines()[0].split() == "TREE MODE LINKS OWNER GROUP MODIFIED SIZE".split(), "the header as a non-root user", reqs="PV-077", actual=r.stdout[:200])
                nobody = pwd.getpwuid(65534).pw_name
                ngroup = grp.getgrgid(65534).gr_name
                for nm, want_u in (("mine", {nobody, "65534"}), ("f.txt", {nobody, "65534"}), ("root-owned.txt", {"root", "0"})):
                    cols = rows.get(nm, [])
                    t.check(len(cols) >= 7 and cols[3] in want_u, f"the OWNER column of {nm} names its owner", reqs="PV-077", actual=cols)
                    t.check(len(cols) >= 7 and cols[4] in ({ngroup, "65534"} if nm != "root-owned.txt" else {"root", "0"}), f"the GROUP column of {nm} names its group", reqs="PV-077", actual=cols)
                t.check("hidden" not in r.stdout, "the unreadable directory's children are not listed", reqs="PV-077")
                t.check(any(ln.startswith("aibox-preview: ") and "locked" in ln for ln in r.stderr.splitlines()), "an unreadable entry prints `aibox-preview: PATH: ERROR` on standard error", reqs="PV-077", actual=r.stderr[:300])
            finally:
                os.chmod(w / "locked", 0o755)
                shutil.rmtree(base, ignore_errors=True)
    with t.case("tree: unreadable entry and the row limit"):
        box = Box(t, label="tree2", seccomp=None)
        w = box.ws / "many"
        w.mkdir()
        for i in range(20050):
            (w / f"f{i:05d}").write_bytes(b"")
        r = box.preview(["tree", str(w)], timeout=120)
        lines = r.out.splitlines()
        t.check(lines[-1:] == ["... truncated"], "after 20000 rows the last line is `... truncated`", reqs="PV-077", actual=lines[-2:])
        t.check(len(lines) <= 20000 + 3, "at most 20000 rows", reqs="PV-077", actual=len(lines))
        missing = box.preview(["tree", str(box.ws / "nope")], timeout=20)
        t.check("aibox-preview:" in missing.err and "ERROR" in missing.err, "an unreadable path prints `aibox-preview: PATH: ERROR` on standard error", reqs="PV-077", result=missing)


# ------------------------------------------------------------------------------------------------------ J-PV-11

def find_vim_file(t: T) -> Path:
    hits = sorted((t.tools.repo / FEATURE_SRC).glob("**/vim/aibox.vim"))
    if not hits:
        raise MissingInput(f"{FEATURE_SRC}/**/vim/aibox.vim", "the Vim defaults of the Feature")
    return hits[0]


def vim_run(t: T, vim: str, vimrc: Path, script: str, home: Path, extra_env: dict | None = None, path: str | None = None) -> tuple[list[str], str]:
    sc = home / "q.vim"
    out = home / "q.out"
    sc.write_text(f"let out = []\n{script}\ncall writefile(out, {json.dumps(str(out))})\nqa!\n")
    env = {"PATH": path or "/usr/bin:/bin", "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "TERM": "xterm-256color", "LANG": "C.UTF-8", **(extra_env or {})}
    r = run([vim, "-es", "-N", "-u", str(vimrc), "-S", str(sc)], env=env, cwd=home, timeout=40)
    return (out.read_text().splitlines() if out.exists() else []), r.err


@journey("J-PV-11", "offline", ["PV-090", "PV-091", "PV-095", "PV-097", "PV-098"])
def j11(t: T) -> None:
    c = pv(t)
    I = c.interfaces
    V = I["vim"]
    vim = t.tools.vim or shutil.which("vim")
    if not vim:
        t.missing("vim", "the Vim journey needs vim (not in localhost/aibox-docs-build:go1.27.0; run the suite in localhost/aibox-docs-build:v113t, README)", ["PV-091", "PV-095", "PV-097"])
        return
    avim = find_vim_file(t)
    txt = avim.read_text()
    with t.case("static content"):
        t.check(not re.search(r"^\s*colorscheme\b", txt, re.M), "no colorscheme line", reqs=["PV-091", "PV-097"])
        t.check("/root" not in txt, "no path under /root", reqs="PV-091")
        t.check(len([ln for ln in txt.splitlines() if re.match(r"\s*set\s+background\b|\s*let\s+&background\b", ln)]) <= 1, "no background line other than that of PV-097", reqs="PV-091")
    home = t.tmp("vim")
    block = f"{V['managedBlock']['begin']}\nsource {avim}\n{V['managedBlock']['end']}\n"
    rc = home / "vimrc"
    rc.write_text(block + "if filereadable(expand('~/.vimrc')) | source ~/.vimrc | endif\n")
    sets = V["settings"]
    lines = []
    opt = lambda n: n[2:] if n == "nocompatible" else n      # `nocompatible` is the setting; the option is `compatible`
    for name, _ in sets:
        lines.append(f"try | call add(out, {json.dumps(name)} . '=' . string(&{opt(name)})) | catch | call add(out, {json.dumps(name)} . '=ERR') | endtry")
    lines += ["call add(out, 'mapleader=' . string(get(g:, 'mapleader', '')))", "call add(out, 'netrw_liststyle=' . get(g:, 'netrw_liststyle', 'x'))", "call add(out, 'netrw_banner=' . get(g:, 'netrw_banner', 'x'))", "call add(out, 'netrw_winsize=' . get(g:, 'netrw_winsize', 'x'))",
              "call add(out, 'colors_name=' . exists('g:colors_name'))", "call add(out, 'background=' . &background)"]
    got, err = vim_run(t, vim, rc, "\n".join(lines), home)
    kv = dict(x.split("=", 1) for x in got if "=" in x)
    with t.case("options"):
        for name, val in sets:
            exp = (str(int(val) ^ (1 if name == "nocompatible" else 0)) if isinstance(val, bool) else str(val))
            have = kv.get(name, "MISSING").strip("'")
            if name in ("undodir",):
                t.check(have == exp or have.endswith("/.vim/undo"), f"{name}", reqs="PV-091", actual=have)
            else:
                t.eq(have, exp, f"option {name} is effective", reqs="PV-091", actual=have)
        t.eq(kv.get("mapleader", "").strip("'"), V["mapleader"], "mapleader is a space", reqs="PV-091")
        t.eq((kv.get("netrw_liststyle"), kv.get("netrw_banner"), kv.get("netrw_winsize")), ("3", "0", "25"), "the netrw variables", reqs="PV-091")
        t.eq(kv.get("colors_name"), "0", "colors_name is unset (no colour scheme)", reqs=["PV-097", "PV-091"])
    with t.case("autocommands and mappings"):
        script = "\n".join(["enew | set filetype=yaml", "call add(out, 'yaml=' . &tabstop . ',' . &shiftwidth)", "enew | set filetype=json", "call add(out, 'json=' . &tabstop . ',' . &shiftwidth)",
                            "enew | set filetype=markdown", "call add(out, 'md=' . &wrap . ',' . &linebreak)",
                            "for m in ['n','x']\n call add(out, 'y_' . m . '=' . (maparg('y', m) =~ 'AiboxCopyRegister' ? 1 : 0))\nendfor",
                            "call add(out, 'yy=' . (maparg('yy', 'n') =~ 'AiboxCopyRegister' ? 1 : 0))", "call add(out, 'Y=' . (maparg('Y', 'n') =~ 'AiboxCopyRegister' ? 1 : 0))",
                            "call add(out, 'ly=' . (maparg('<leader>y', 'x') =~ 'AiboxCopyRegister' ? 1 : 0))", "call add(out, 'lY=' . (maparg('<leader>Y', 'n') =~ 'AiboxCopyRegister' ? 1 : 0))",
                            "call add(out, 'home=' . (maparg('<Home>', 'i') != '' ? 1 : 0))", "call add(out, 'altleft_n=' . (maparg('<A-Left>', 'n') != '' ? 1 : 0))",
                            "call add(out, 'altleft_i=' . (maparg('<A-Left>', 'i') != '' ? 1 : 0))", "call add(out, 'mb_i=' . (maparg(\"\\<M-b>\", 'i') != '' ? 1 : 0))",
                            "call add(out, 'mf_n=' . (maparg(\"\\<M-f>\", 'n') != '' ? 1 : 0))", "call add(out, 'mB=' . (maparg(\"\\<M-B>\", 'n') != '' ? 1 : 0))",
                            "call add(out, 'grepprg=' . &grepprg)"])
        got2, err2 = vim_run(t, vim, rc, script, home)
        kv2 = dict(x.split("=", 1) for x in got2 if "=" in x)
        t.eq((kv2.get("yaml"), kv2.get("json")), ("2,2", "2,2"), "FileType yaml and json: tabstop=2 shiftwidth=2", reqs="PV-091", actual=got2)
        t.eq(kv2.get("md"), "0,0", "FileType markdown: nowrap nolinebreak", reqs="PV-091")
        for k in ("y_x", "ly", "lY", "home", "altleft_n", "altleft_i", "mb_i", "mf_n", "mB", "Y"):
            t.eq(kv2.get(k), "1", f"the mapping {k} exists", reqs="PV-091", actual=got2)
        t.check("rg --vimgrep --smart-case" in kv2.get("grepprg", "") or not shutil.which("rg"), "grepprg uses rg where rg is executable", reqs="PV-091", actual=kv2.get("grepprg"))
    with t.case("user ~/.vimrc wins"):
        h2 = t.tmp("vim2")
        (h2 / ".vimrc").write_text("set tabstop=8\nset background=light\n")
        got3, _ = vim_run(t, vim, rc, "call add(out, 'tabstop=' . &tabstop)\ncall add(out, 'background=' . &background)", h2)
        t.eq(got3, ["tabstop=8", "background=light"], "the user's ~/.vimrc wins over the defaults (tabstop and background)", reqs=["PV-091", "PV-097"])
    cases = c.fixture("vim/background-cases.json")["cases"]
    gold = c.fixture("vim/background-cases.golden.json")
    for case in cases + [{"id": "absent-file", "selectionJson": None}]:
        with t.case("background " + case["id"]):
            h = t.tmp("vimbg")
            sel = h / ".config" / "aibox" / "generated" / "current" / "theme" / "selection.json"
            if case["selectionJson"] is not None:
                write(sel, case["selectionJson"])
            got4, _ = vim_run(t, vim, rc, "call add(out, 'background=' . &background)\ncall add(out, 'cn=' . exists('g:colors_name'))", h)
            want = gold.get(case["id"], "dark")
            t.eq(got4, [f"background={want}", "cn=0"], "&background equals the golden and no colour scheme is applied", reqs="PV-097", actual=got4)
    # yank through aibox-copy
    for rc_code, warns in ((3, True), (4, False), (0, False)):
        with t.case(f"yank with aibox-copy exit {rc_code}"):
            box = Box(t, label="yank", fakes=["aibox-copy"], seccomp=None)
            box.set("aibox-copy", rc=rc_code)
            h = box.home
            script = ("enew\ncall setline(1, 'hello yank')\nredir => g:msgs\nsilent! execute \"normal yy\"\nredir END\ncall add(out, 'reg=' . substitute(getreg('\"'), \"\\n\", '|', 'g'))\n"
                      "call add(out, 'msgs=' . len(filter(split(g:msgs, \"\\n\"), 'v:val != \"\"')))\ncall add(out, 'warn=' . g:msgs)")
            got5, err5 = vim_run(t, vim, rc, script, h, path=str(box.fake) + ":/usr/bin:/bin")
            kv5 = dict(x.split("=", 1) for x in got5 if "=" in x)
            t.eq(kv5.get("reg"), "hello yank|", "the yank stays in the register", reqs="PV-095", actual=got5)
            called = box.records("aibox-copy")
            t.check(len(called) == 1 and "hello yank" in called[0].get("stdinText", ""), "aibox-copy received the register text on standard input", reqs="PV-095", actual=called[:1])
            nmsgs = int(kv5.get("msgs", "0") or 0)
            if warns:
                t.check(nmsgs == 1, "exit 3 shows exactly one warning line", reqs="PV-095", actual=got5)
            else:
                t.eq(nmsgs, 0, f"exit {rc_code} shows no warning", reqs="PV-095", actual=got5)
    managed_block_part(t, V)


def managed_block_part(t: T, V: dict) -> None:
    """PV-090: the managed block of /etc/vim/vimrc.local is added if absent, replaced in place if present, and nothing else is touched."""
    from . import install as imod
    block = f"{V['managedBlock']['begin']}\nsource /usr/local/share/aibox/1.0.0/preview/vim/aibox.vim\n{V['managedBlock']['end']}\n"
    old = f"{V['managedBlock']['begin']}\nsource /old/path/aibox.vim\n{V['managedBlock']['end']}\n"
    cases = [("absent file", None, block),
             ("empty file", "", block),
             ("file with its last line unterminated", "set ruler", "set ruler\n" + block),
             ("file with lines of its own", "\" site\nset nocompatible\n", "\" site\nset nocompatible\n" + block),
             ("old block in the middle", "\" a\n" + old + "\" z\nset ruler\n", "\" a\n" + block + "\" z\nset ruler\n"),
             ("old block at the end", "set x\n" + old, "set x\n" + block),
             ("block already current", "set x\n" + block + "set y\n", "set x\n" + block + "set y\n")]
    for label, before, want in cases:
        with t.case("managed block: " + label):
            r = imod.probe(t, vimrc=before)
            try:
                t.eq(r["status"], 0, "the installer succeeds", reqs="PV-090", actual=r["output"][-200:])
                f = r["rootPath"] / "etc/vim/vimrc.local"
                got = f.read_text() if f.exists() else None
                t.eq(got, want, "vimrc.local holds the block once and everything else byte for byte", reqs="PV-090", actual=got)
                if got is not None:
                    t.eq(got.count(V["managedBlock"]["begin"]), 1, "exactly one begin line", reqs="PV-090")
                    t.eq(stat.S_IMODE(f.stat().st_mode) & 0o022, 0, "the file is not writable by group or others", reqs="PV-090")
            finally:
                imod.cleanup(r)
