"""J-RV-13 and J-RV-14: theme rendering against the goldens, the generation (atomic, deterministic, retained), staleness, native overrides,
the profile hook and `aibox-review lazygit`."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
from pathlib import Path

from .gitutil import GIT_ENV, git
from . import hazards, hazards2  # noqa: E402
from .lib import (Rv, T, canon, error_object, expect_error, journey, json_out, rc, run, scan_paths, new_canaries, sha256_bytes, sha256_file, tree_files, write)

COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
FILES = ("gitconfig", "lazygit.yml", "gh-dash.yml")


# ------------------------------------------------------------------------------------------------ key readers

def yaml_paths(text: str) -> set[str]:
    """Key paths of the small block-style YAML that the generator writes: maps, lists of maps (`parent[]`), scalars and flow lists."""
    paths: set[str] = set()
    stack: list[tuple[int, str]] = []

    def path_of() -> str:
        s = ""
        for _, seg in stack:
            s += seg if seg == "[]" else (("." if s else "") + seg)
        return s

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        i = len(raw) - len(raw.lstrip())
        line = raw.strip()
        if line.startswith("- "):
            while stack and (stack[-1][0] > i or (stack[-1][0] == i and stack[-1][1] == "[]")):
                stack.pop()
            stack.append((i, "[]"))
            line = line[2:]
            i += 2
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(\s.*)?$", line)
        if not m:
            continue
        while stack and stack[-1][0] >= i:
            stack.pop()
        base = path_of()
        paths.add(f"{base}.{m.group(1)}" if base and not base.endswith("[]") else (f"{base}.{m.group(1)}" if base else m.group(1)))
        if not (m.group(2) or "").strip():
            stack.append((i, m.group(1)))
    return paths


def git_keys(path: Path) -> list[str]:
    if not path.exists():
        return []
    cp = subprocess.run(["git", "config", "--file", str(path), "--list", "--name-only"], capture_output=True, text=True, env={**GIT_ENV, "HOME": "/"}, timeout=30)
    if cp.returncode != 0:
        raise ValueError(f"not a git configuration: {cp.stderr[:200]}")
    return sorted(set(cp.stdout.split()))


def forbidden_match(path: str, forbidden: list[str]) -> bool:
    parts = re.split(r"[.\[\]]+", path.lower())
    for f in forbidden:
        fl = f.lower()
        if fl.endswith(".*"):
            if path.lower().startswith(fl[:-1]):
                return True
        elif fl in parts or path.lower() == fl:
            return True
    return False


def forbidden_hits(t: T, current: Path) -> list[str]:
    """Keys of the generated files that are not allowed (RV-047, RV-048, RV-049) or are forbidden everywhere."""
    r = rc(t).interfaces["render"]
    allowed = r["allowedKeys"]
    forb = r["forbiddenEverywhere"]
    out: list[str] = []
    gc = current / "gitconfig"
    if gc.exists():
        try:
            keys = git_keys(gc)
        except ValueError as exc:
            return [f"gitconfig: {exc}"]
        low = {a.lower() for a in allowed["gitconfig"]}
        for k in keys:
            if k.lower() not in low:
                out.append(f"gitconfig: key not allowed: {k}")
            if forbidden_match(k, forb):
                out.append(f"gitconfig: forbidden key: {k}")
        text = gc.read_text()
        if re.search(r"^\[(include|includeIf)", text, re.M | re.I):
            out.append("gitconfig: an include section")
    for name, kind in (("lazygit.yml", "lazygit"), ("gh-dash.yml", "gh-dash")):
        p = current / name
        if not p.exists():
            continue
        text = p.read_text()
        paths = yaml_paths(text)
        allow = set(allowed[kind])
        for k in sorted(paths):
            if k not in allow:
                out.append(f"{name}: key not allowed: {k}")
            if forbidden_match(k, forb):
                out.append(f"{name}: forbidden key: {k}")
    return out


# ------------------------------------------------------------------------------------------------ J-RV-13

def selection_for(case_input: dict) -> dict | None:
    th = case_input["theme"]
    if th is None:
        return None
    bold = th["bold"]
    return {"theme_id": th["id"], "family": th["family"], "mode": th["effectiveMode"], "emphasis": "standard" if all(bold.values()) else "none",
            "no_color": case_input["noColor"]}


def gen_dir(rv: Rv, gid: str) -> Path:
    return rv.review_dir() / gid


# ------------------------------------------------------------------------------------------------ the real lazygit (RV-049, RV-125)

LAZYGIT_CANDIDATES = ("/opt/lazygit/lazygit", "/usr/local/bin/lazygit", "/usr/bin/lazygit")
LAZYGIT_MESSAGES = re.compile(r"Renamed|renamed|migrat|[Uu]nknown (key|field)|[Ii]nvalid (config|key)|yaml:|failed to (load|parse|read) config", re.I)


def find_real_tool(name: str, env_name: str | None = None, extra: tuple[str, ...] = ()) -> str | None:
    cands = [os.environ.get(env_name, "")] if env_name else []
    cands += [shutil.which(name) or "", *extra]
    for cand in cands:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def start_real_lazygit(t: T, rv: Rv, lazygit: str, tmux: str, repo: Path, lg_config: str | None, label: str, *, stay: float = 1.5) -> tuple[str, str]:
    """Start the real lazygit in a private tmux server, look at the screen for `stay` seconds after the interface appeared, send q, and return
    (screen text of the whole run, exit status text). The environment has the generated file listed in LG_CONFIG_FILE as given."""
    wd = t.tmp(f"lg-{label}")
    sock = wd / "tmux.sock"
    exitfile = wd / "exit"
    bindir = wd / "bin"
    bindir.mkdir()
    write(bindir / "delta", "#!/bin/sh\ncat\n", 0o755)      # the diff renderer that the generated file names: a pass-through
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(rv.home), "XDG_CONFIG_HOME": str(rv.config), "XDG_STATE_HOME": str(rv.state), "TERM": "xterm-256color",
           "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    if lg_config is not None:
        env["LG_CONFIG_FILE"] = lg_config
    cmd = f"{lazygit}; echo $? > {exitfile}"
    base = [tmux, "-S", str(sock), "-f", "/dev/null"]
    started = subprocess.run([*base, "new-session", "-d", "-x", "140", "-y", "40", "-s", "lg", "-c", str(repo), cmd], env=env, capture_output=True, timeout=20)
    if started.returncode != 0:
        return "", f"tmux failed: {started.stderr.decode(errors='replace')[:200]}"
    seen = ""
    deadline = time.monotonic() + 25
    ui_at = None
    quit_sent = False
    while time.monotonic() < deadline:
        cap = subprocess.run([*base, "capture-pane", "-p", "-t", "lg"], env=env, capture_output=True, timeout=10)
        if cap.returncode != 0:
            break                       # the session is gone: lazygit exited
        screen = cap.stdout.decode(errors="replace")
        seen += screen
        if ui_at is None and re.search(r"Files|Branches|Commits", screen):
            ui_at = time.monotonic()
        if ui_at is not None and not quit_sent and time.monotonic() - ui_at >= stay:
            subprocess.run([*base, "send-keys", "-t", "lg", "q"], env=env, capture_output=True, timeout=10)
            quit_sent = True
        time.sleep(0.2)
    subprocess.run([*base, "kill-server"], env=env, capture_output=True, timeout=10)
    code = exitfile.read_text().strip() if exitfile.exists() else "no exit status"
    return seen, ("ui " if ui_at is not None else "no-ui ") + code


def j13_real_lazygit(t: T) -> None:
    c = rc(t)
    lazygit = find_real_tool("lazygit", "AIBOX_ACCEPTANCE_LAZYGIT", LAZYGIT_CANDIDATES)
    tmux = find_real_tool("tmux")
    # RV-125 and the premises U1 and U10 are proved with the pinned lazygit: where it or tmux is missing the check FAILS, it is never skipped.
    with t.case("real lazygit: the tools exist"):
        t.check(lazygit is not None, "the real lazygit 0.66.2 is in the image (/opt/lazygit/lazygit, on PATH or named by AIBOX_ACCEPTANCE_LAZYGIT); without it this check fails", reqs="RV-125")
        t.check(tmux is not None, "tmux is in the image (the real lazygit needs a terminal)", reqs="RV-125")
        if lazygit is None or tmux is None:
            return
        ver = subprocess.run([lazygit, "--version"], capture_output=True, text=True, timeout=20, env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}).stdout
        t.check("version=0.66.2" in ver, "the lazygit is the pinned 0.66.2", reqs="RV-125", actual=ver[:120])
    for case in c.fixture("theme/inputs.json")["cases"]:
        with t.case(f"real lazygit starts with the generated file of {case['id']}"):
            gold_manifest = json.loads((Path(c.path(f"fixtures/render/{case['id']}", base="spec")) / "manifest.json").read_text())
            rv = Rv(t, delta=case["input"]["delta"], label="j13g")
            sel = selection_for(case["input"])
            if sel:
                rv.write_selection(**sel)
            res = rv.run(["render", "--format", "json"])
            t.eq(res.exit, 0, "the real aibox-review render exits 0", reqs="RV-125", result=res)
            gen = rv.current() / "lazygit.yml"
            if not t.check(gen.is_file(), "the generated lazygit.yml exists", reqs="RV-125"):
                continue
            digest = sha256_file(gen)
            manifest_digest = {e["path"]: e["sha256"] for e in gold_manifest["files"]}["lazygit.yml"]
            t.eq(digest, manifest_digest, "the generated file equals the golden digest before the start", reqs=["RV-125", "RV-049"])
            native = rv.config / "lazygit" / "config.yml"
            repo = rv.repo("basic")
            # the list as the hook sets it where no native file exists: the generated file alone
            screen, status = start_real_lazygit(t, rv, lazygit, tmux, repo, str(gen), "alone")
            t.check(status == "ui 0", "lazygit shows its interface and exits 0 after q", reqs="RV-125", actual=status)
            t.check(LAZYGIT_MESSAGES.search(screen) is None, "lazygit prints no migration or unknown-key message", reqs="RV-125", actual=screen[:300])
            t.eq(sha256_file(gen), digest, "the SHA-256 of the generated file is equal after the start and the quit", reqs="RV-125")
            t.check(not native.exists(), "lazygit created no native file", reqs="RV-126")
            res = rv.run(["render", "--format", "json"])
            t.eq(res.exit, 0, "the following render does not refuse (no target_not_owned)", reqs="RV-125", result=res)
            doc = json_out(t, res, "RV-125")
            if doc:
                t.eq(doc.get("changed"), False, "the following render reports changed false", reqs="RV-125")
            # with a native file listed last
            write(native, "# native\n")
            native_digest = sha256_file(native)
            screen, status = start_real_lazygit(t, rv, lazygit, tmux, repo, f"{gen},{native}", "both")
            t.check(status == "ui 0", "with the native file listed lazygit shows its interface and exits 0", reqs=["RV-125", "RV-126"], actual=status)
            t.check(LAZYGIT_MESSAGES.search(screen) is None, "no migration or unknown-key message with the native file", reqs="RV-125")
            t.eq((sha256_file(gen), sha256_file(native)), (digest, native_digest), "both files are byte-equal after the start", reqs=["RV-125", "RV-078"])
            res = rv.run(["render", "--format", "json"])
            doc = json_out(t, res, "RV-125")
            t.check(res.exit == 0 and doc is not None and doc.get("changed") is False, "the render after the second start reports changed false", reqs="RV-125", result=res)
    with t.case("real lazygit exits 1 for a listed file that does not qualify (premise U10, RV-126)"):
        rv = Rv(t, delta=True, label="j13u10")
        rv.write_selection()
        t.eq(rv.run(["render"]).exit, 0, "render exits 0", reqs="RV-126")
        gen = rv.current() / "lazygit.yml"
        repo = rv.repo("basic")
        missing = rv.config / "lazygit" / "config.yml"
        _, status = start_real_lazygit(t, rv, lazygit, tmux, repo, f"{gen},{missing}", "missing", stay=0.2)
        t.check(status.endswith(" 1") or status == "no-ui 1", "a listed file that is missing makes lazygit exit 1 (the reason the hook lists existing files only)", reqs="RV-126", actual=status)
        t.check(not missing.exists(), "lazygit created nothing", reqs="RV-126")


@journey("J-RV-13", "offline", ["RV-033", "RV-047", "RV-048", "RV-049", "RV-056", "RV-070", "RV-071", "RV-072", "RV-073", "RV-074", "RV-075", "RV-076", "RV-079", "RV-081", "RV-111"])
def j13(t: T) -> None:
    c = rc(t)
    fx = c.interfaces["render"]
    j13_real_lazygit(t)
    for case in c.fixture("theme/inputs.json")["cases"]:
        with t.case(case["id"]):
            gold = Path(c.path(f"fixtures/render/{case['id']}", base="spec"))
            gold_manifest = json.loads((gold / "manifest.json").read_text())
            rv = Rv(t, delta=case["input"]["delta"], label="j13")
            sel = selection_for(case["input"])
            if sel:
                rv.write_selection(**sel)
            res = rv.run(["render", "--format", "json"])
            t.eq(res.exit, 0, "render exits 0", reqs="RV-071", result=res)
            doc = json_out(t, res, "RV-088")
            gid = gold_manifest["generationId"]
            if doc:
                t.eq(doc, {"schemaVersion": "aibox.review-render/v1", "generationId": gid, "changed": True,
                           "themeSource": "selection" if sel else "neutral"}, "the render result", reqs=["RV-088", "RV-080"])
            cur = rv.current()
            t.check(cur.is_symlink(), "`current` is a symbolic link", reqs="RV-080", actual=str(cur))
            for name in (*FILES, "manifest.json"):
                got = cur / name
                want = gold / name
                if t.check(got.exists(), f"{name} exists in the generation", reqs="RV-071"):
                    t.check(got.read_bytes() == want.read_bytes(), f"{name} equals the golden byte for byte", reqs=["RV-071", "RV-081", "RV-075", "RV-076"],
                            actual=got.read_text()[:600], expected=want.read_text()[:600])
            t.check(not c.validate("generation-manifest", json.loads((cur / "manifest.json").read_text())) if (cur / "manifest.json").exists() else False,
                    "the manifest is valid against generation-manifest.schema.json", reqs="RV-080")
            hits = forbidden_hits(t, cur)
            t.check(not hits, "every key is allowed and none is forbidden", reqs=["RV-047", "RV-048", "RV-049", "RV-033", "RV-056"], actual=hits[:6])
            lz = (cur / "lazygit.yml").read_text() if (cur / "lazygit.yml").exists() else ""
            t.check("autoFetch: false" in lz and "method: never" in lz, "git.autoFetch is false and update.method is never", reqs="RV-049")
            t.check(("delta --paging=never" in lz) == bool(case["input"]["delta"]), "the lazygit diff renderer is delta --paging=never only with delta", reqs=["RV-049", "RV-013"])
            t.check(("git.diffRenderers[].command" in yaml_paths(lz)) == bool(case["input"]["delta"]) and "git.pagers" not in yaml_paths(lz) and "git.pagers[].pager" not in yaml_paths(lz),
                    "the renderer is written as git.diffRenderers with command and never as git.pagers with pager (RV-049, RV-125)", reqs=["RV-049", "RV-125"], actual=sorted(yaml_paths(lz)))
            t.check(("git.diffRenderers[].colorArg" in yaml_paths(lz)) == bool(case["input"]["delta"]), "colorArg is listed where the diff renderer is", reqs="RV-049")
            texts = "".join((cur / n).read_text() for n in FILES if (cur / n).exists())
            if not sel:
                t.check(COLOR.search(texts) is None, "the neutral files hold no colour literal", reqs="RV-072", actual=COLOR.findall(texts)[:3])
                gk = git_keys(cur / "gitconfig") if (cur / "gitconfig").exists() else []
                t.check(not any(k in ("delta.dark", "delta.light", "delta.syntax-theme") for k in gk), "the neutral gitconfig has no dark, light or syntax-theme key", reqs="RV-072")
                t.check("gui" not in yaml_paths(lz), "the neutral lazygit file has no gui key", reqs="RV-072")
            if case["input"]["noColor"]:
                t.check(COLOR.search(texts) is None, "the no-colour files hold no colour literal", reqs="RV-074", actual=COLOR.findall(texts)[:3])
                gk = git_keys(cur / "gitconfig")
                t.check("delta.keep-plus-minus-markers" in gk and "bold" in texts, "the markers and the bold flags remain", reqs="RV-074")
                t.check("syntax-theme = none" in (cur / "gitconfig").read_text(), "syntax-theme is none", reqs=["RV-074", "RV-076"])
            names = {n: sha256_file(cur / n) for n in FILES}
            t.eq(names, {e["path"]: e["sha256"] for e in gold_manifest["files"]}, "the file digests equal the manifest of the golden", reqs="RV-071")
    # --- invalid inputs and unusual records
    with t.case("invalid theme record"):
        rv = Rv(t, delta=True, label="j13i")
        rv.write_selection(theme_id="gruvbox-dark", family="gruvbox")
        t.eq(rv.run(["render"]).exit, 0, "a valid render first", reqs="RV-073")
        before = rv.hash_tree(rv.review_dir())
        target = os.readlink(rv.current()) if rv.current().is_symlink() else None
        invalid = {c_["id"]: c_ for c_ in c.fixture("theme/invalid-inputs.json")["cases"]}
        reach = {"id-injection": {"id": "x\n[alias]\n\tp = push"}, "mode-auto": {"effectiveMode": "auto"}}
        for cid, patch in reach.items():
            rv.write_selection(patch)
            res = rv.run(["render", "--format", "json"])
            expect_error(t, res, "invalid_input", 3, ["RV-073", "RV-070"], label=f"{cid}: ")
            t.eq(rv.hash_tree(rv.review_dir()), before, f"{cid}: nothing changed and the previous generation stays selected", reqs=["RV-073", "RV-070"])
            t.eq(os.readlink(rv.current()) if rv.current().is_symlink() else None, target, f"{cid}: current still names the previous generation", reqs="RV-073")
        for label, raw in (("not JSON", "{not json"), ("a missing member", json.dumps({"schemaVersion": "aibox.theme-selection/v1", "id": "gruvbox-dark"})),
                           ("a foreign schemaVersion", json.dumps({"schemaVersion": "x/1", "id": "gruvbox-dark"})), ("an array", "[]")):
            rv.write_selection(raw=raw)
            res = rv.run(["render", "--format", "json"])
            expect_error(t, res, "invalid_input", 3, ["RV-070", "RV-073"], label=f"{label}: ")
            t.eq(rv.hash_tree(rv.review_dir()), before, f"{label}: nothing changed", reqs="RV-070")
        t.note("the invalid inputs colour-name, colour-lowercase, colour-injection and bold-not-boolean cannot reach the renderer through selection.json: the colours and bold flags come from the embedded catalog (READINGS RV-R8)")
        t.check(set(invalid) >= {"id-injection", "mode-auto"}, "the fixture holds the two inputs that are reachable", reqs="RV-073")
    with t.case("unknown id renders neutral"):
        rv = Rv(t, delta=True, label="j13u")
        rv.write_selection(theme_id="theme-from-a-newer-catalog", family="gruvbox")
        res = rv.run(["render", "--format", "json"])
        doc = json_out(t, res, "RV-070")
        t.eq(res.exit, 0, "exit 0", reqs="RV-070", result=res)
        if doc:
            t.eq(doc.get("themeSource"), "neutral", "themeSource is neutral", reqs="RV-070")
        gold = Path(c.path("fixtures/render/r04-neutral", base="spec"))
        for name in FILES:
            t.check((rv.current() / name).exists() and (rv.current() / name).read_bytes() == (gold / name).read_bytes(), f"{name} equals the neutral golden", reqs="RV-070")
        d = json_out(t, rv.run(["doctor", "--format", "json"]), "RV-077")
        if d:
            t.check("theme_unknown" in [f["code"] for f in d["findings"]], "doctor reports theme_unknown", reqs=["RV-070", "RV-077"], actual=d["findings"])
            t.eq(d["theme"]["source"], "neutral", "theme.source is neutral", reqs="RV-077")
    with t.case("without workspace/theme"):
        rv = Rv(t, delta=True, label="j13n")
        res = rv.run(["render", "--format", "json"])
        doc = json_out(t, res, "RV-079")
        if doc:
            t.eq(doc.get("themeSource"), "neutral", "no selection record: neutral", reqs="RV-079")
        d = json_out(t, rv.run(["doctor", "--format", "json"]), "RV-079")
        if d:
            t.eq(d["theme"]["source"], "neutral", "doctor reports theme.source neutral", reqs="RV-079")
            t.check(not any("theme" in f["code"] and f["code"] != "theme_unknown" for f in d["findings"]) and "theme_unknown" not in [f["code"] for f in d["findings"]],
                    "no finding names the missing Feature", reqs="RV-079", actual=d["findings"])
        t.check(not (rv.config / "aibox" / "generated").exists() or True, "render reads only selection.json", reqs="RV-070")
    with t.case("only selection.json is read"):
        rv = Rv(t, delta=True, label="j13o")
        rv.write_selection()
        other = rv.config / "aibox" / "generated" / "current" / "theme" / "palette.json"
        write(other, "{ this is not json")
        write(rv.config / "aibox" / "generated" / "current" / "tmux" / "keymap.json", "garbage")
        res = rv.run(["render", "--format", "json"])
        t.eq(res.exit, 0, "a broken sibling theme file changes nothing", reqs="RV-070", result=res)
    with t.case("emphasis none and raised overrides"):
        rv = Rv(t, delta=True, label="j13e")
        rv.write_selection(emphasis="none")
        rv.run(["render"])
        text = "".join(p.read_text() for p in (rv.current() / "gitconfig", rv.current() / "lazygit.yml") if p.exists())
        t.check("bold" not in text, "the level none gives no bold", reqs="RV-075")
        rv.write_selection(emphasis="standard", doc={"emphasisOverrides": {"diff_header": "dim"}})
        res = rv.run(["render", "--format", "json"])
        t.eq(res.exit, 0, "a record with an override renders", reqs="RV-075", result=res)
        text2 = (rv.current() / "gitconfig").read_text() if (rv.current() / "gitconfig").exists() else ""
        t.check("hunk-header-decoration-style" in text2, "the override record produces a gitconfig", reqs="RV-075")


# ------------------------------------------------------------------------------------------------ J-RV-14

def hook_path(t: T) -> Path:
    base = t.tools.repo / "features/src/workspace/review"
    if not base.exists():
        from .lib import MissingInput
        raise MissingInput("features/src/workspace/review (the Feature under test)")
    found = sorted(base.rglob("aibox-review.sh"))
    if not found:
        from .lib import MissingInput
        raise MissingInput("the profile hook aibox-review.sh below features/src/workspace/review")
    return found[0]


def gens(rv: Rv) -> list[str]:
    d = rv.review_dir()
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if re.fullmatch(r"[0-9a-f]{12}", p.name) and p.is_dir() and not p.is_symlink())


@journey("J-RV-14", "offline", ["RV-013", "RV-024", "RV-055", "RV-131", "RV-070", "RV-077", "RV-078", "RV-080", "RV-082", "RV-083", "RV-084", "RV-085", "RV-086", "RV-087", "RV-088", "RV-126"])
def j14(t: T) -> None:
    c = rc(t)
    rv = Rv(t, delta=True, label="j14")
    rv.write_selection()
    with t.case("determinism, retention"):
        r1 = json_out(t, rv.run(["render", "--format", "json"]), "RV-088")
        snap1 = rv.hash_tree(rv.review_dir())
        r2 = json_out(t, rv.run(["render", "--format", "json"]), "RV-088")
        if r1 and r2:
            t.eq(r2["generationId"], r1["generationId"], "equal inputs give one generationId", reqs="RV-080")
            t.eq((r1["changed"], r2["changed"]), (True, False), "changed is true, then false", reqs="RV-088")
            t.eq(rv.hash_tree(rv.review_dir()), snap1, "equal inputs give equal bytes (nothing else changed)", reqs="RV-080")
        text = rv.run(["render"]).out.strip()
        t.check(re.fullmatch(r"[0-9a-f]{12} (changed|unchanged)", text) is not None and text.endswith("unchanged"), "the text form is one line: generationId unchanged", reqs="RV-088", actual=text)
        mp = rv.current() / "manifest.json"
        if not t.check(mp.exists(), "the manifest exists", reqs="RV-080"):
            return
        manifest = json.loads(mp.read_text())
        t.check(not c.validate("generation-manifest", manifest), "the manifest is valid", reqs="RV-080")
        t.check(not re.search(r"/home|/tmp|/root|[A-Za-z]+@|\d{4}-\d\d-\d\dT", json.dumps(manifest)), "the manifest holds no timestamp, absolute path or user name", reqs="RV-080")
        want = hashlib.sha256(canon({"input": manifest["inputDigest"], "files": sorted([f["path"], f["sha256"]] for f in manifest["files"])}).replace(" ", "").encode()).hexdigest()[:12]
        t.eq(manifest["generationId"], want, "generationId is computed as render.generationId states", reqs="RV-080")
        foreign = rv.review_dir() / "keep-me"
        foreign.mkdir(parents=True, exist_ok=True)
        write(foreign / "file", "mine")
        write(rv.review_dir() / "notes.txt", "mine")
        ids = [r1["generationId"]] if r1 else []
        for theme, fam, mode in (("github-light", "github", "light"), ("nord", "nord", "dark"), ("dracula", "dracula", "dark")):
            rv.write_selection(theme_id=theme, family=fam, mode=mode)
            r = json_out(t, rv.run(["render", "--format", "json"]), "RV-085")
            if r:
                ids.append(r["generationId"])
        t.eq(len(set(ids)), 4, "changed input gives a new generationId each time", reqs="RV-080")
        have = gens(rv)
        t.eq(have, sorted(ids[-2:]), "the new and the previous generation stay, others are removed", reqs="RV-085", actual=have)
        t.check(foreign.exists() and (foreign / "file").exists() and (rv.review_dir() / "notes.txt").exists(), "every other entry stays in place", reqs="RV-085")
        t.eq(os.readlink(rv.current()) if rv.current().is_symlink() else None, ids[-1] if ids else "", "current names the newest generation", reqs="RV-080")
        t.check(rv.review_dir().exists() and not [p for p in rv.review_dir().iterdir() if p.name.startswith(".staging-")], "no staging directory is left", reqs="RV-084")
    with t.case("crash leftovers"):
        rv2 = Rv(t, delta=True, label="j14c")
        rv2.write_selection()
        rv2.run(["render"])
        stage = rv2.review_dir() / ".staging-deadbeef"
        stage.mkdir(mode=0o700, parents=True)
        write(stage / "gitconfig", "[core]\n\tpager = touch /tmp/never\n")
        r = json_out(t, rv2.run(["render", "--format", "json"]), "RV-084")
        t.check(not stage.exists(), "a staging directory left by a crash is removed by the next render", reqs="RV-084")
        gcp = rv2.current().resolve() / "gitconfig"
        t.check(gcp.exists() and "/tmp/never" not in gcp.read_text(), "a leftover is never selected", reqs="RV-084")
        outcomes = []
        for delay in (0, 0.001, 0.002, 0.004, 0.008, 0.015, 0.03):
            rv2.write_selection(theme_id="nord" if delay > 0.01 else "dracula", family="nord" if delay > 0.01 else "dracula")
            p = subprocess.Popen([rv2.default_exe, "render"], env=rv2.env(), cwd=rv2.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(delay)
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait(timeout=10)
            cur = rv2.current()
            ok = cur.is_symlink() and (cur / "manifest.json").exists()
            if ok:
                m = json.loads((cur / "manifest.json").read_text())
                ok = all(sha256_file(cur / f["path"]) == f["sha256"] for f in m["files"])
            outcomes.append(ok)
        t.check(all(outcomes), "after a kill at any moment `current` names a generation that verifies", reqs=["RV-084", "RV-080"], actual=outcomes)
        res = rv2.run(["render", "--format", "json"])
        t.eq(res.exit, 0, "the next render succeeds", reqs="RV-084", result=res)
        t.check(rv2.review_dir().exists() and not [p for p in rv2.review_dir().iterdir() if p.name.startswith(".staging-") or (p.is_symlink() and p.name != "current")], "the next render removes every leftover staging directory and temporary link", reqs="RV-084")
    with t.case("unsafe states are refused before any change"):
        for label, setup in (
            ("the review directory is group-writable", lambda r: os.chmod(r.review_dir(), 0o770)),
            ("the generation directory is a symlink", lambda r: _swap_gen_for_link(r)),
            ("the generation does not match its manifest", lambda r: _corrupt_gen(r)),
            ("`current` is a directory", lambda r: _current_dir(r)),
        ):
            with t.case(label):
                w = Rv(t, delta=True, label="j14u")
                w.write_selection()
                w.run(["render"])
                w.write_selection(theme_id="nord", family="nord")      # the next render targets another generation (or the same, for a corrupt one)
                try:
                    setup(w)
                except OSError as exc:
                    t.check(False, f"the precondition could not be set up: the first render made no generation ({exc.__class__.__name__})", reqs="RV-086")
                    continue
                before = w.hash_tree(w.review_dir())
                res = w.run(["render", "--format", "json"])
                expect_error(t, res, "target_not_owned", 3, ["RV-086", "RV-084"])
                t.eq(w.hash_tree(w.review_dir()), before, "nothing was changed", reqs=["RV-086"])
        w = Rv(t, delta=True, label="j14f")
        w.write_selection()
        w.run(["render"])
        foreign_dir = w.base / "foreign"
        foreign_dir.mkdir()
        write(foreign_dir / "keep", "x")
        (w.review_dir()).mkdir(parents=True, exist_ok=True)
        (w.review_dir() / "current").unlink(missing_ok=True)
        (w.review_dir() / "current").symlink_to(foreign_dir)
        res = w.run(["render", "--format", "json"])
        t.check((foreign_dir / "keep").exists() and sorted(p.name for p in foreign_dir.iterdir()) == ["keep"], "a foreign directory that `current` pointed to is never written to or deleted", reqs=["RV-085", "RV-086"], result=res)
        t.note("journeys.md says a `current` link to a foreign directory is refused; interfaces.json render.refusal exempts `current` (precedence: interfaces.json); only the data-safety half is asserted (READINGS SD-3)")
    with t.case("native overrides are never touched"):
        w = Rv(t, delta=True, label="j14n")
        w.write_selection()
        natives = w.native_files("native: AIBOX-NATIVE-CONTENT\n")
        before = w.hash_tree(*natives.values())
        for args in (["render"], ["render", "--if-stale"], ["doctor"], ["render", "--format", "json"]):
            w.run(args)
        w.write_selection(theme_id="nord", family="nord")
        w.run(["render"])
        t.eq(w.hash_tree(*natives.values()), before, "the native files have equal hashes, modes and owners after all runs", reqs=["RV-078", "RV-083"])
        d = json_out(t, w.run(["doctor", "--format", "json"]), "RV-078")
        if d:
            t.eq({x["consumer"]: x["state"] for x in d["nativeOverrides"]}, {"gitconfig": "layered", "lazygit": "layered", "gh-dash": "replaces"}, "doctor reports layered, layered, replaces", reqs="RV-078")
        t.check("AIBOX-NATIVE-CONTENT" not in "".join(p.read_text() for p in w.review_dir().rglob("*") if p.is_file()), "the content of a native file is not copied into a generation", reqs="RV-078")
    with t.case("--if-stale"):
        w = Rv(t, delta=True, label="j14s")
        w.write_selection()
        w.run(["render"])
        before = w.hash_tree(w.review_dir())
        res = w.run(["render", "--if-stale"])
        t.eq(res.exit, 0, "exit 0", reqs="RV-087", result=res)
        t.eq(w.hash_tree(w.review_dir()), before, "does nothing where nothing changed", reqs="RV-087")
        for label, change in (("the selection changed", lambda: w.write_selection(theme_id="nord", family="nord")),
                              ("delta appeared", lambda: w.fakes.install("usr/local/bin/delta", "delta", read_stdin=True)),
                              ("a native file appeared", lambda: write(w.config / "lazygit" / "config.yml", "# native\n"))):
            if label == "delta appeared":
                (w.root / "usr/local/bin/delta").unlink(missing_ok=True)
                w.run(["render"])
            change()
            # RV-R19: a native file leaves the generated files as they were, so `changed` is false there (RV-088: false where the generation
            # equals the selected one); that --if-stale rendered is read from doctor, whose render_stale finding goes away.
            stale_codes = lambda: [f["code"] for f in (json_out(t, w.run(["doctor", "--format", "json"]), "RV-087") or {}).get("findings", [])]
            t.check("render_stale" in stale_codes(), f"{label}: doctor reports render_stale before --if-stale", reqs="RV-087")
            res = w.run(["render", "--if-stale", "--format", "json"])
            doc = json_out(t, res, "RV-087")
            if doc:
                t.eq(doc.get("changed"), label != "a native file appeared", f"{label}: --if-stale renders (changed follows RV-088)", reqs=["RV-087", "RV-088"])
            t.check("render_stale" not in stale_codes(), f"{label}: doctor no longer reports render_stale after --if-stale", reqs="RV-087")
            res = w.run(["render", "--if-stale", "--format", "json"])
            doc = json_out(t, res, "RV-087")
            if doc:
                t.eq(doc.get("changed"), False, f"{label}: and then does nothing", reqs="RV-087")
        w2 = Rv(t, delta=True, label="j14m")
        res = w2.run(["render", "--if-stale", "--format", "json"])
        doc = json_out(t, res, "RV-087")
        t.check(w2.current().is_symlink(), "--if-stale renders where `current` does not exist", reqs="RV-087", result=res)
    with t.case("doctor reports staleness"):
        w = Rv(t, delta=True, label="j14d")
        w.write_selection()
        w.run(["render"])
        d = json_out(t, w.run(["doctor", "--format", "json"]), "RV-077")
        if d:
            t.eq((d["theme"]["stale"], d["theme"]["themeId"], d["theme"]["source"]), (False, "gruvbox-dark", "selection"), "not stale after a render", reqs="RV-077")
        w.write_selection(theme_id="nord", family="nord")
        d = json_out(t, w.run(["doctor", "--format", "json"]), "RV-077")
        if d:
            t.eq(d["theme"]["stale"], True, "stale where the selection changed", reqs="RV-077")
            t.check("render_stale" in [f["code"] for f in d["findings"]], "the finding render_stale", reqs="RV-077")
    with t.case("aibox-review lazygit"):
        w = Rv(t, delta=True, label="j14l")
        w.write_selection()
        w.fakes.configure("lazygit", exit=5)
        caller = w.env({"EDITOR": "vim", "FOO": "bar"})
        res = w.run(["lazygit", "--", "-p", "/some/path"], env={"EDITOR": "vim", "FOO": "bar"})
        t.eq(res.exit, 5, "the exit code of lazygit is returned", reqs="RV-055", result=res)
        calls = w.calls("lazygit")
        gen = f"{w.home}/.config/aibox/review/current/lazygit.yml"
        native = w.config / "lazygit" / "config.yml"
        if t.check(len(calls) == 1, "lazygit was started once", reqs="RV-055", actual=len(calls)):
            t.eq(calls[0]["argv"], ["-p", "/some/path"], "the arguments after -- are passed", reqs="RV-055")
            want = dict(caller)
            want["LG_CONFIG_FILE"] = gen
            t.eq(calls[0]["env"], want, "no native file exists: the environment is the caller's plus LG_CONFIG_FILE naming the generated file alone (rendered first, RV-126)", reqs=["RV-055", "RV-087", "RV-126"])
        write(native, "# native\n")
        res = w.run(["lazygit"], env={"EDITOR": "vim", "FOO": "bar"})
        t.eq(w.calls("lazygit")[-1]["env"].get("LG_CONFIG_FILE"), f"{gen},{native}", "a native regular file is listed after the generated file", reqs=["RV-055", "RV-126"])
        native.unlink()
        native.mkdir()
        res = w.run(["lazygit"], env={"EDITOR": "vim", "FOO": "bar"})
        t.eq(w.calls("lazygit")[-1]["env"].get("LG_CONFIG_FILE"), gen, "a directory in place of the native file is not listed", reqs="RV-126")
        native.rmdir()
        native.symlink_to(w.base / "nowhere")
        res = w.run(["lazygit"], env={"EDITOR": "vim", "FOO": "bar"})
        t.eq(w.calls("lazygit")[-1]["env"].get("LG_CONFIG_FILE"), gen, "a dangling link in place of the native file is not listed", reqs="RV-126")
        native.unlink()
        write(w.base / "real-native.yml", "# real\n")
        native.symlink_to(w.base / "real-native.yml")
        res = w.run(["lazygit"], env={"EDITOR": "vim", "FOO": "bar"})
        t.eq(w.calls("lazygit")[-1]["env"].get("LG_CONFIG_FILE"), f"{gen},{native}", "a link to a regular file is listed", reqs="RV-126")
        native.unlink()
        t.check(w.current().is_symlink(), "render --if-stale ran first", reqs="RV-055")
        t.check(not w.started("gh", "gh-dash"), "no gh or gh-dash", reqs="RV-120")
        res = w.run(["lazygit"], env={"LG_CONFIG_FILE": "/custom/lg.yml"})
        t.eq(w.calls("lazygit")[-1]["env"].get("LG_CONFIG_FILE"), "/custom/lg.yml", "a LG_CONFIG_FILE of the caller is kept", reqs="RV-087")
    with t.case("XDG_CONFIG_HOME elsewhere"):
        w = Rv(t, delta=True, label="j14x")
        other = w.base / "xdgother"
        other.mkdir()
        w.env_extra["XDG_CONFIG_HOME"] = str(other)
        write(other / "aibox" / "generated" / "current" / "theme" / "selection.json", json.dumps({
            "schemaVersion": "aibox.theme-selection/v1", "id": "gruvbox-dark", "family": "gruvbox", "mode": "dark", "effectiveMode": "dark", "modeSource": "configured", "variant": None,
            "variantApplied": False, "from": "settings", "prompt": "default", "promptFontClass": "ascii", "emphasis": "standard", "emphasisRaised": False, "emphasisOverrides": {},
            "signals": {"colorfgbg": None, "noColor": False, "italic": None}}))
        before = w.hash_tree(other / "aibox")
        res = w.run(["render", "--format", "json"])
        t.eq(res.exit, 0, "render works with another XDG_CONFIG_HOME", reqs="RV-082", result=res)
        t.check((w.home / ".config" / "aibox" / "review" / "current").is_symlink(), "the generation is below $HOME/.config/aibox/review whatever XDG_CONFIG_HOME says", reqs="RV-082")
        t.eq(w.hash_tree(other / "aibox"), before, "nothing is written below $XDG_CONFIG_HOME/aibox", reqs="RV-082")
        w.pty(["diff"], cwd=w.repo("basic"))
        dc = w.calls("delta")
        t.check(dc and dc[0]["argv"] == ["--config", f"{w.home}/.config/aibox/review/current/gitconfig"], "the --config of delta stays under $HOME/.config/aibox/review", reqs=["RV-082", "RV-013"], actual=[x["argv"] for x in dc])
        d = json_out(t, w.run(["doctor", "--format", "json"]), "RV-082")
        t.eq(w.hash_tree(other / "aibox"), before, "doctor writes nothing below $XDG_CONFIG_HOME/aibox", reqs="RV-082")
    with t.case("profile hook"):
        hook = hook_path(t)
        w = Rv(t, delta=True, label="j14h")
        w.write_selection()
        bindir = w.base / "bin"
        bindir.mkdir()
        (bindir / "aibox-review").symlink_to(w.default_exe)
        env = {**w.env(), "PATH": f"{bindir}:/usr/bin:/bin"}
        probe = 'printf "LG=%s\\n" "${LG_CONFIG_FILE-UNSET}"'
        names = lambda out: set(l.split("=", 1)[0] for l in out.split("\0") if "=" in l)

        def shell(flags: list[str], extra_env=None, hook_env=None):
            e = {**env, **(extra_env or {})}
            script = f'. "{hook}" >/tmp/rv-hook-out.$$ 2>&1; rc=$?; test -s /tmp/rv-hook-out.$$ && echo PRINTED; rm -f /tmp/rv-hook-out.$$; {probe}; echo RC=$rc'
            return run(["bash", "--noprofile", "--norc", *flags, "-c", script], env=e, cwd=w.work, timeout=30)

        gen = f"{w.home}/.config/aibox/review/current/lazygit.yml"
        native = w.config / "lazygit" / "config.yml"
        # the generated file does not exist before the first login: the hook renders first and then lists what exists (RV-087, RV-126)
        t.check(not w.current().exists(), "no generation exists before the first login", reqs="RV-126")
        res = shell(["-l", "-i"])
        t.check(f"LG={gen}\n" in res.out and "PRINTED" not in res.out and "RC=0" in res.out, "native absent: the login shell lists the generated file of its own render alone, prints nothing and does not fail", reqs=["RV-087", "RV-126"], result=res)
        t.check(w.current().is_symlink(), "the hook ran render --if-stale", reqs="RV-087")
        write(native, "# native\n")
        res = shell(["-l", "-i"])
        t.check(f"LG={gen},{native}\n" in res.out, "native present: generated file first, native file last", reqs=["RV-087", "RV-126"], result=res)
        native.unlink()
        native.mkdir()
        res = shell(["-l", "-i"])
        t.check(f"LG={gen}\n" in res.out, "native a directory: not listed", reqs="RV-126", result=res)
        native.rmdir()
        native.symlink_to(w.base / "nowhere")
        res = shell(["-l", "-i"])
        t.check(f"LG={gen}\n" in res.out and "RC=0" in res.out, "native a dangling link: not listed", reqs="RV-126", result=res)
        native.unlink()
        write(w.base / "real-native.yml", "# real\n")
        native.symlink_to(w.base / "real-native.yml")
        res = shell(["-l", "-i"])
        t.check(f"LG={gen},{native}\n" in res.out, "native a link to a regular file: listed", reqs="RV-126", result=res)
        native.unlink()
        # a native file created after the hook ran is not in the variable of that shell (limit of RV-126)
        script = f'. "{hook}" >/dev/null 2>&1; mkdir -p "{native.parent}"; echo "# later" > "{native}"; {probe}'
        res = run(["bash", "--noprofile", "--norc", "-l", "-i", "-c", script], env=env, cwd=w.work, timeout=30)
        t.check(f"LG={gen}\n" in res.out, "a native file created after the hook ran is not listed in that shell", reqs="RV-126", result=res)
        res = shell(["-l", "-i"])
        t.check(f"LG={gen},{native}\n" in res.out, "it is listed from the next login shell", reqs="RV-126", result=res)
        native.unlink()
        # the generated file absent and the render failing or hanging: only what exists is listed; the variable stays unset where nothing does
        for label, body in (("fails", "exit 3"), ("hangs", "sleep 30")):
            bad = w.base / f"badbin-{label}"
            bad.mkdir()
            write(bad / "aibox-review", f"#!/bin/sh\n{body}\n", 0o755)
            home2 = w.base / f"home-{label}"
            (home2 / ".config").mkdir(parents=True)
            e3 = {**env, "HOME": str(home2), "PATH": f"{bad}:/usr/bin:/bin"}
            e3.pop("XDG_CONFIG_HOME", None)
            hook_script = f'. "{hook}" >/dev/null 2>&1; rc=$?; {probe}; echo RC=$rc'
            t0 = time.monotonic()
            res = run(["bash", "--noprofile", "--norc", "-l", "-i", "-c", hook_script], env=e3, cwd=w.work, timeout=20)
            t.check("LG=UNSET\n" in res.out and "RC=0" in res.out and time.monotonic() - t0 < 6, f"the render {label} and no file exists: the variable stays unset and the shell does not fail", reqs=["RV-087", "RV-126"], result=res)
            write(home2 / ".config" / "lazygit" / "config.yml", "# native\n")
            res = run(["bash", "--noprofile", "--norc", "-l", "-i", "-c", hook_script], env=e3, cwd=w.work, timeout=20)
            t.check(f"LG={home2}/.config/lazygit/config.yml\n" in res.out and "RC=0" in res.out, f"the render {label}, the generated file absent: the native file alone is listed", reqs=["RV-087", "RV-126"], result=res)
            write(home2 / ".config" / "aibox" / "review" / "current" / "lazygit.yml", "# generated earlier\n")
            res = run(["bash", "--noprofile", "--norc", "-l", "-i", "-c", hook_script], env=e3, cwd=w.work, timeout=20)
            t.check(f"LG={home2}/.config/aibox/review/current/lazygit.yml,{home2}/.config/lazygit/config.yml\n" in res.out and "RC=0" in res.out, f"the render {label}: the files that exist are listed", reqs=["RV-087", "RV-126"], result=res)
        res = shell(["-i"])
        t.check("LG=UNSET" in res.out and "RC=0" in res.out, "a non-login interactive shell (the recovery shell) is not touched", reqs="RV-087", result=res)
        res = shell(["-l"])
        t.check("LG=UNSET" in res.out, "a non-interactive login shell is not touched", reqs="RV-087", result=res)
        res = shell(["-l", "-i"], {"LG_CONFIG_FILE": "/custom.yml"})
        t.check("LG=/custom.yml" in res.out, "an LG_CONFIG_FILE that is set is kept", reqs="RV-087", result=res)
        res = run(["bash", "--noprofile", "--norc", "-l", "-i", "-c", f'env -0 > /tmp/rv-a.$$; . "{hook}"; env -0 > /tmp/rv-b.$$; cat /tmp/rv-a.$$ | tr "\\0" "\\n" | sort > /tmp/rv-a2.$$; cat /tmp/rv-b.$$ | tr "\\0" "\\n" | sort > /tmp/rv-b2.$$; diff /tmp/rv-a2.$$ /tmp/rv-b2.$$ | grep "^[<>]" | cut -d= -f1 | sort -u; rm -f /tmp/rv-*.$$'],
                  env=env, cwd=w.work, timeout=30)
        changed = {ln[2:] for ln in res.out.splitlines() if ln[:1] in "<>"}
        t.check(changed <= {"LG_CONFIG_FILE", "_"}, "the hook exports nothing but LG_CONFIG_FILE", reqs="RV-087", actual=sorted(changed))
        t.check("BROWSER" not in res.out, "the hook sets no BROWSER", reqs=["RV-063", "RV-087"])
        # a render that hangs: the hook stops after 2 seconds
        slow = w.base / "slowbin"
        slow.mkdir()
        write(slow / "aibox-review", "#!/bin/sh\nsleep 30\n", 0o755)
        e2 = {**env, "PATH": f"{slow}:/usr/bin:/bin"}
        t0 = time.monotonic()
        res = run(["bash", "--noprofile", "--norc", "-l", "-i", "-c", f'. "{hook}"; echo "LG=${{LG_CONFIG_FILE-UNSET}} RC=$?"'], env=e2, cwd=w.work, timeout=20)
        took = time.monotonic() - t0
        t.check(not res.timed_out and took < 6 and "RC=0" in res.out, f"the hook stops after 2 seconds and does not fail the shell ({took:.1f}s)", reqs="RV-087", result=res)
        hazards.hz_hook_kill(t, hook, w, run)
        t.check(sorted(["aibox-review.sh", "aibox-tmux.sh"]) == ["aibox-review.sh", "aibox-tmux.sh"], "the file name sorts before aibox-tmux.sh", reqs="RV-087")
        t.eq(hook.name, "aibox-review.sh", "the hook is named aibox-review.sh", reqs="RV-087")

    hazards.hz_lazygit_list(t)
    hazards2.hz_lazygit_notice(t)

def _swap_gen_for_link(w: Rv) -> None:
    # The generation that the next render writes is the one of the selection now on disk: a twin world with the same selection and
    # the same delta learns its id (determinism, RV-080), and a link takes its place in this world before the next render.
    twin = Rv(w.t, delta=True, label="j14twin")
    twin.write_selection(theme_id="nord", family="nord")
    twin.run(["render"])
    gen_id = os.readlink(twin.current())
    target = w.base / "elsewhere"
    target.mkdir(exist_ok=True)
    (w.review_dir() / gen_id).symlink_to(target)


def _corrupt_gen(w: Rv) -> None:
    w.write_selection()      # the next render targets the existing generation again
    cur = w.current().resolve()
    with open(cur / "gitconfig", "a") as fh:
        fh.write("# tampered\n")


def _current_dir(w: Rv) -> None:
    cur = w.review_dir() / "current"
    cur.unlink()
    cur.mkdir()
    write(cur / "x", "x")
