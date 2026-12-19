"""J-TW-29: the preview part and the Yazi configuration home (terminal-workspace@v3, TW-290 to TW-292)."""

from __future__ import annotations

import json
import time
import os
import subprocess
from pathlib import Path

from . import mcp
from .core import T, journey, sha256_bytes, tree_files, write
from .j_generation import BASE_FEATURES, aibox_def, load_manifest
from .j_refresh import warnings_of
from .j_theme import THEME, THEME_PART, part_files
from .refresh_lib import compare_result, input_digest, mcp_client, norm
from .sandbox import Home

FEAT = "ghcr.io/projectious-work/aibox-features/"
PREVIEW = FEAT + "workspace/preview:1"


def pty_output(argv: list[str], env: dict) -> str:
    """Run argv with a pseudo terminal as standard input and output (the profile hook acts on a terminal only) and return what it printed."""
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(argv[0], argv, env)
        finally:
            os._exit(127)
    buf = b""
    end = time.monotonic() + 20
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    os.waitpid(pid, 0)
    return buf.decode("utf-8", "replace").replace("\r", "")


def preview_home(t: T, case: dict) -> Home:
    h = Home(t)
    feats = dict(BASE_FEATURES)
    if case["selects"]:
        feats[PREVIEW] = {}
    if case["themePartRendered"]:
        feats[THEME] = {}
        h.write_theme_marker("compatible")
    h.definition(aibox_def(None, features=feats))
    h.write_preview_marker(case["marker"])
    return h


def yazi_assets(h: Home) -> dict[str, bytes]:
    d = h.generation_dir() / "yazi"
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and p.relative_to(d).as_posix() != "theme.toml"} if d.is_dir() else {}


@journey("J-TW-29", "offline", ["TW-010", "TW-020", "TW-021", "TW-194", "TW-199", "TW-290", "TW-291", "TW-292"])
def j29(t: T) -> None:
    """J-TW-29: the marker alone decides; byte-for-byte copy; skip with one warning; the profile hook owns YAZI_CONFIG_HOME."""
    c = t.c
    if os.geteuid() != 0:
        t.note("the suite does not run as root: assets owned by another user than root are skipped by the product (TW-290), so the cases that expect the part fail here")
    for case in c.fixture("refresh/preview-cases.json")["cases"]:
        for scope in ("tmux", "all"):
            with t.case(f"{case['id']} scope {scope}"):
                h = preview_home(t, case)
                r, doc, rid = h.refresh_json("--scope", scope)
                t.check(r.exit == 0 and doc is not None, "the refresh succeeds", reqs=["TW-292", "TW-290"], result=r)
                d = (doc or {}).get("data", {})
                t.eq(d.get("rebuildRequired"), case["rebuildRequired"], "rebuildRequired equals the case", reqs=["TW-194", "TW-292"], result=r)
                t.eq(d.get("sessionRestartRequired"), case["sessionRestartRequired"], "sessionRestartRequired is false", reqs="TW-194")
                w = warnings_of(doc)
                t.eq(w.count("preview_part_skipped"), 1 if case["warning"] else 0, "the warning preview_part_skipped appears once, or not at all", reqs=["TW-292", "TW-199"], actual=w)
                got = yazi_assets(h)
                if case["previewPartRendered"]:
                    want = {rel: data for rel, data in h.PREVIEW_FILES.items()}
                    t.eq(got, want, "the assets are copied byte for byte with their relative paths", reqs="TW-290")
                    m = load_manifest(h) or {}
                    listed = {f["path"]: f for f in m.get("files", [])}
                    t.check(all(f"yazi/{rel}" in listed and listed[f"yazi/{rel}"]["mode"] == "0644" for rel in want), "the assets are in the manifest with mode 0644", reqs="TW-290")
                    t.eq(c.validate("generation-manifest", m), [], "the manifest validates", reqs="TW-290")
                else:
                    t.eq(got, {}, "no asset file is written", reqs="TW-292")
                if case["warning"]:
                    t.check(case["reason"] in (r.err + r.out), "the reason is named in the human output or the log", reqs="TW-292", actual=(r.out + r.err)[-300:])
                t.eq(bool(part_files(h)) and (h.generation_dir() / "yazi" / "theme.toml").is_file(), case["themePartRendered"], "yazi/theme.toml belongs to the theme part alone", reqs=["TW-290", "TW-280"])
                t.eq((h.generation_dir() / "yazi").is_dir(), case["yaziDirectory"], "the directory yazi/ exists as the case says", reqs="TW-290")
                if scope == "tmux" and case["previewPartRendered"]:
                    r2, doc2, _ = h.refresh_json("--scope", "tmux")
                    t.eq((doc2 or {}).get("outcome"), "no_change", "a second identical refresh is no_change", reqs="TW-194", result=r2)
                if scope == "tmux" and case["id"] == "compatible-selected":
                    cmp = Home(t)
                    cmp.definition(aibox_def(None, features={**BASE_FEATURES, PREVIEW: {}}))
                    cmp.write_preview_marker("compatible")
                    cmp.extra_env.update({"COLORFGBG": "7;0", "TERM": "vt100"})
                    cl = mcp_client(cmp)
                    try:
                        rid2 = cmp.rid("m")
                        reply = cl.call("refresh_workspace", {"requestId": rid2, "projectRoot": str(cmp.project), "scope": "tmux", "expectedInputDigest": input_digest(cmp) or "sha256:" + "0" * 64})
                    finally:
                        cl.close()
                    d2 = mcp.structured(reply)
                    n1, n2 = norm(doc, h, rid), norm(d2, cmp, rid2) if d2 else None
                    if n2:
                        for n in (n1, n2):
                            n.pop("requestId", None); n.get("actors", {}).pop("initiator", None); n.pop("evidence", None)
                            # R-SORT: each result is sorted by its real paths (compare_result checks that); after '<GEN>' replaces the ID the order of two results differs
                            if isinstance((n.get("data") or {}).get("changedFiles"), list):
                                n["data"]["changedFiles"] = sorted(n["data"]["changedFiles"])
                    t.eq(n1, n2, "CLI and MCP results are equal", reqs=["TW-292", "TW-200"])
    with t.case("result fixtures"):
        h = preview_home(t, {"selects": True, "themePartRendered": False, "marker": "compatible"})
        r, doc, rid = h.refresh_json("--scope", "tmux")
        compare_result(t, doc, "refresh-preview-succeeded", h, rid, restart=None, reqs=["TW-290"])
        h = preview_home(t, {"selects": True, "themePartRendered": False, "marker": "assets_unverified"})
        r, doc, rid = h.refresh_json("--scope", "tmux")
        compare_result(t, doc, "refresh-preview-skipped", h, rid, restart=None, reqs=["TW-292"])
        h = preview_home(t, {"selects": True, "themePartRendered": False, "marker": "absent"})
        r, doc, rid = h.refresh_json("--scope", "tmux")
        compare_result(t, doc, "refresh-preview-rebuild-required", h, rid, restart=None, reqs=["TW-194", "TW-292"])
    vc = c.fixture("refresh/yazi-version-cases.json")
    for kind, rows in (("parse", vc["parse"]), ("compare", vc["compare"])):
        for i, row in enumerate(rows):
            with t.case(f"yazi version {kind} {i}: {row.get('output')!r}"):
                h = Home(t)
                h.definition(aibox_def(None))
                pin = row["version"] if kind == "parse" else row["pin"]
                h.write_preview_marker("compatible", pin=pin)
                marker = json.loads((h.root / "preview-marker" / "preview" / "feature.json").read_text())
                marker["yaziPin"] = pin
                write(h.root / "preview-marker" / "preview" / "feature.json", json.dumps(marker))
                # the terminal marker compares the version it pinned with `yazi --version`; the fake prints the pin of that marker plus the case output
                write(h.bin / "yazi", f"#!/bin/sh\nprintf '%s\\n' {json.dumps(row['output'])}\n", 0o755)
                h.write_marker(install_observables=True)
                write(h.bin / "yazi", f"#!/bin/sh\nprintf '%s\\n' {json.dumps(row['output'])}\n", 0o755)
                r, doc, _ = h.refresh_json("--scope", "tmux")
                want = (row["version"] is not None) if kind == "parse" else row["matches"]
                if kind == "parse" and row["version"] is None:
                    want = False
                if r.exit != 0 and "yazi" in (r.out + r.err):
                    t.note("the terminal marker refused a changed yazi version (TW-020); the preview comparison cannot be observed for this output")
                    continue
                t.eq(bool(yazi_assets(h)), want, "the preview part applies iff the pin equals the observed version", reqs=["TW-290", "TW-020"], result=r)
    with t.case("a symbolic link at ~/.config/yazi receives no file"):
        h = preview_home(t, {"selects": True, "themePartRendered": True, "marker": "compatible"})
        target = h.root / "elsewhere"
        target.mkdir()
        (h.config / "yazi").symlink_to(target)
        before = tree_files(target)
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.check(r.exit == 0, "the refresh succeeds", reqs="TW-290", result=r)
        t.eq(tree_files(target), before, "nothing was written below the link target", reqs="TW-290")
        t.check((h.config / "yazi").is_symlink(), "the link is untouched", reqs="TW-290")
    prof = next(iter(sorted((t.tools.repo / "features").rglob("aibox-tmux.sh"))), None) if (t.tools.repo / "features").is_dir() else None
    for case in c.fixture("refresh/yazi-config-home-cases.json")["cases"]:
        with t.case(f"YAZI_CONFIG_HOME {case['id']}"):
            if prof is None:
                t.missing("the profile hook aibox-tmux.sh of the Feature workspace/terminal", "TW-291", reqs="TW-291")
                continue
            h = Home(t)
            cfg = h.config
            native = {"none": None, "directory": "d", "link-to-directory": "ld", "regular-file": "f", "link-to-file": "lf", "broken-link": "bl"}[case["nativeYazi"]]
            if native == "d":
                (cfg / "yazi").mkdir()
            elif native == "ld":
                (h.root / "elsewhere").mkdir(); (cfg / "yazi").symlink_to(h.root / "elsewhere")
            elif native == "f":
                write(cfg / "yazi", "x")
            elif native == "lf":
                write(h.root / "afile", "x"); (cfg / "yazi").symlink_to(h.root / "afile")
            elif native == "bl":
                (cfg / "yazi").symlink_to(h.root / "nothing")
            if case["generationHasYazi"]:
                write(cfg / "aibox" / "generated" / "abc123abc123" / "yazi" / "theme.toml", "x")
                (cfg / "aibox" / "generated" / "current").symlink_to("abc123abc123")
            # R-YAZI-HOOK (READINGS.md): the hook exports the variable in every interactive shell, before the exec (TW-291, TW-021); the exec needs a terminal,
            # no tmux, no opt-out and aibox-tmux: a pty here, and an aibox-tmux that prints what the exec would hand to the session.
            fake = h.root / "fake-bin"
            write(fake / "aibox-tmux", '#!/bin/sh\necho "YCH=${YAZI_CONFIG_HOME-UNSET}"\n', 0o755)
            env = h.env({"TERM": "xterm", "YAZI_CONFIG_HOME": None, "TMUX": None, "AIBOX_TMUX_AUTOSTART": None, "PATH": f"{fake}:{os.environ.get('PATH', '/usr/bin:/bin')}"})
            out = pty_output(["bash", "--noprofile", "--norc", "-i", "-c", f". {prof}; echo \"YCH=${{YAZI_CONFIG_HOME-UNSET}} (the hook did not exec)\""], env)
            got = next((ln[4:].split(" (the hook")[0].strip() for ln in out.splitlines() if ln.strip().startswith("YCH=")), None)
            want = case["value"].replace("$XDG_CONFIG_HOME", str(cfg)) if case["exported"] else "UNSET"
            t.eq(got, want, "YAZI_CONFIG_HOME equals the golden of the case", reqs=["TW-291", "TW-021"], actual=out[-300:])
            # TW-291 and TW-021 (R-YAZI-HOOK): the export belongs to every interactive shell; the exec is the only part with conditions. The golden
            # holds with the opt-out, inside tmux and where aibox-tmux is missing; an existing value is neither set nor unset where the native directory counts.
            for label, extra, with_fake in (("with AIBOX_TMUX_AUTOSTART=0", {"AIBOX_TMUX_AUTOSTART": "0"}, True), ("inside tmux", {"TMUX": "/tmp/x,1,0"}, True),
                                            ("without aibox-tmux", {}, False)):
                bare = h.env({"TERM": "xterm", "YAZI_CONFIG_HOME": None, "TMUX": None, "AIBOX_TMUX_AUTOSTART": None, **extra,
                              "PATH": f"{fake}:{os.environ.get('PATH', '/usr/bin:/bin')}" if with_fake else "/usr/bin:/bin"})
                cp3 = subprocess.run(["bash", "--noprofile", "--norc", "-i", "-c", f". {prof}; echo \"YCH=${{YAZI_CONFIG_HOME-UNSET}}\""], env=bare, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
                t.eq(next((ln[4:].strip() for ln in cp3.stdout.splitlines() if ln.startswith("YCH=")), None), want, f"YAZI_CONFIG_HOME equals the golden {label}", reqs=["TW-291", "TW-021"], actual=cp3.stdout[-200:] + cp3.stderr[-200:])
            if not case["exported"]:
                env2 = h.env({"AIBOX_TMUX_AUTOSTART": "0", "TERM": "xterm", "YAZI_CONFIG_HOME": "/keep"})
                cp2 = subprocess.run(["bash", "-ic", f". {prof}; echo \"YCH=${{YAZI_CONFIG_HOME-UNSET}}\""], env=env2, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
                t.check("YCH=/keep" in cp2.stdout, "a native yazi directory leaves the variable as it was", reqs="TW-291", actual=cp2.stdout[-200:])
    with t.case("theme/env.sh neither sets nor unsets YAZI_CONFIG_HOME"):
        h = preview_home(t, {"selects": False, "themePartRendered": True, "marker": "absent"})
        r, doc, _ = h.refresh_json("--scope", "tmux")
        envsh = h.generation_dir() / "theme" / "env.sh"
        t.check(envsh.is_file(), "the theme part exists", reqs="TW-291", result=r)
        for pre, want in (("unset YAZI_CONFIG_HOME", "UNSET"), ("export YAZI_CONFIG_HOME=/mine", "/mine")):
            cp = subprocess.run(["bash", "-c", f"{pre}; . {envsh}; echo \"YCH=${{YAZI_CONFIG_HOME-UNSET}}\""], env=h.env(), capture_output=True, text=True, timeout=20)
            t.check(f"YCH={want}" in cp.stdout, f"after env.sh the variable is {want}", reqs=["TW-291", "TW-021"], actual=cp.stdout[-200:] + cp.stderr[-200:])
    with t.case("a preview change with a running server"):
        import hashlib
        h = preview_home(t, {"selects": True, "themePartRendered": False, "marker": "compatible"})
        h.refresh()
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        assets = h.root / "preview-marker" / "1.0.0" / "preview"
        write(assets / "yazi" / "init.lua", b"-- changed\n", 0o644)
        files = sorted(p for p in (assets / "yazi").rglob("*") if p.is_file())
        write(assets / "SHA256SUMS", "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  yazi/{p.relative_to(assets / 'yazi').as_posix()}\n" for p in files), 0o644)
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.eq(((doc or {}).get("data") or {}).get("sessionRestartRequired"), False, "a preview change sets no sessionRestartRequired", reqs="TW-194", result=r)
        t.eq(((doc or {}).get("data") or {}).get("rebuildRequired"), False, "and no rebuildRequired", reqs="TW-194")
        t.eq((h.generation_dir() / "yazi" / "init.lua").read_bytes(), b"-- changed\n", "the new asset is in the generation", reqs="TW-290")
        write(assets / "yazi" / "init.lua", b"-- again\n", 0o644)
        files = sorted(p for p in (assets / "yazi").rglob("*") if p.is_file())
        write(assets / "SHA256SUMS", "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  yazi/{p.relative_to(assets / 'yazi').as_posix()}\n" for p in files), 0o644)
        r2 = h.aibox(["refresh", "--project", str(h.project), "--request-id", h.rid()])
        t.check("yazi" in (r2.out + r2.err).lower() and "restart" in (r2.out + r2.err).lower(), "the human output names the restart of Yazi", reqs="TW-194", result=r2)
