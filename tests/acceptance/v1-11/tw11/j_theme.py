"""J-TW-27 (the theme part of the generation, version 2) and J-TW-28 (palette load order, reload and reset, offline-tmux)."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import evaluator, mcp
from .core import T, canon, journey, sha256_bytes, write
from .j_generation import BASE_FEATURES, FEAT, aibox_def, load_manifest
from .j_refresh import warnings_of
from .j_tmux import kill_server, need_tmux, remove_stubs, sock, stub_plugins, tm
from .refresh_lib import compare_result, flat_calls, input_digest, mcp_client, norm, standard_home
from .sandbox import Home

THEME = FEAT + "workspace/theme:1"
THEME_PART = ["tmux/palette.conf", "tmux/powerkit-theme.sh", "theme/selection.json", "theme/starship.toml", "theme/env.sh", "theme/chooser.tmux",
              "yazi/theme.toml", "theme/lnav/configs/aibox/theme.json"]
TERMINAL = FEAT + "workspace/terminal:1"


def theme_home(t: T, *, marker: str = "compatible", selects: bool = True, reference: str | None = None, workspace: dict | None = None, tmux: str = "fake", project=None) -> Home:
    h = Home(t, tmux=tmux)
    if project is not None:
        h.project = project  # the generation ID covers the project (TW-012, READINGS TW-R-SAMEPATH): equal inputs need the same project path
    feats = dict(BASE_FEATURES)
    if selects:
        feats[reference or THEME] = {}
    h.definition(aibox_def(workspace, features=feats))
    h.write_theme_marker(marker)
    return h


def part_files(h: Home) -> list[str]:
    g = h.generation_dir()
    return [p for p in THEME_PART if (g / p).is_file()]


def run_refresh(t: T, h: Home, scope: str, label: str):
    r, doc, rid = h.refresh_json("--scope", scope)
    t.check(r.exit == 0 and doc is not None and doc.get("outcome") in ("succeeded", "no_change"), f"{label}: the refresh succeeds and does not fail", reqs=["TW-281", "TW-194"], result=r)
    return r, doc, rid


@journey("J-TW-27", "offline", ["TW-008", "TW-010", "TW-012", "TW-072", "TW-074", "TW-194", "TW-199", "TW-280", "TW-281", "TW-282", "TW-283"])
def j27(t: T) -> None:
    """J-TW-27: when the theme part applies, rebuildRequired, theme_deferred, the manifest, the keymap row and the recorded signals."""
    c = t.c
    cases = c.fixture("refresh/theme-cases.json")["cases"]
    for case in cases:
        for scope in ("tmux", "all"):
            with t.case(f"{case['id']} scope {scope}"):
                h = theme_home(t, marker=case["marker"], selects=case["selects"])
                r, doc, rid = run_refresh(t, h, scope, "refresh")
                d = (doc or {}).get("data", {})
                files = part_files(h)
                t.eq(sorted(files), sorted(THEME_PART) if case["themePartRendered"] else [], "the generation holds the theme part exactly where it applies", reqs=["TW-280", "TW-281"])
                t.eq(d.get("rebuildRequired"), case["rebuildRequired"], "rebuildRequired equals the case", reqs=["TW-194", "TW-281"], result=r)
                t.eq(d.get("sessionRestartRequired"), False, "sessionRestartRequired is false", reqs="TW-194")
                w = warnings_of(doc)
                t.eq("theme_deferred" in w, scope == "all" and case["themeDeferredOnAll"], "theme_deferred only on scope all and only where the part was not rendered", reqs="TW-199", actual=w)
                m = load_manifest(h)
                if m:
                    t.eq(c.validate("generation-manifest", m), [], "manifest.json validates", reqs="TW-010")
                    listed = {f["path"]: f for f in m["files"]}
                    for p in files:
                        t.check(p in listed and listed[p]["owner"] == "aibox" and listed[p]["mode"] == "0644", f"{p} is in the manifest (owner aibox, 0644)", reqs=["TW-280", "TW-010"], actual=listed.get(p))
                    t.check(not any(p in listed for p in THEME_PART if p not in files), "the manifest lists no theme file that is not written", reqs=["TW-012"])
                if case["themePartRendered"] and scope == "tmux":
                    r2, doc2, _ = run_refresh(t, h, "tmux", "second refresh")
                    t.eq((doc2 or {}).get("outcome"), "no_change", "a second identical refresh is no_change", reqs=["TW-193", "TW-012"], result=r2)
    # the result goldens of the theme part
    with t.case("result fixtures"):
        h = theme_home(t)
        r, doc, rid = h.refresh_json("--scope", "tmux")
        compare_result(t, doc, "refresh-theme-succeeded", h, rid, restart=None, reqs=["TW-190", "TW-194", "TW-280"])
        r, doc, rid = h.refresh_json("--scope", "tmux")
        compare_result(t, doc, "refresh-theme-no-change", h, rid, restart=None, reqs=["TW-193"])
        h = theme_home(t, marker="absent")
        r, doc, rid = h.refresh_json("--scope", "tmux")
        compare_result(t, doc, "refresh-theme-rebuild-required", h, rid, restart=None, reqs=["TW-194", "TW-281"])
        h = theme_home(t, selects=False, marker="compatible")
        r, doc, rid = h.refresh_json("--scope", "all")
        compare_result(t, doc, "refresh-all-theme-deferred", h, rid, restart=None, reqs=["TW-199"])
    # the matching rule of TW-281
    for row in c.fixture("refresh/theme-feature-match.json")["rows"]:
        with t.case(f"feature key {row['reference']}"):
            h = Home(t)
            h.definition(aibox_def(None, features={**BASE_FEATURES, row["reference"]: {}}))
            h.write_theme_marker("compatible")
            r, doc, _ = run_refresh(t, h, "tmux", "refresh")
            rendered = bool(row["selects"] and row["compatibleWithMajor1"])
            t.eq(bool(part_files(h)), rendered, "the theme part is rendered iff the key selects the Feature and the tag is compatible", reqs="TW-281")
            t.eq(((doc or {}).get("data") or {}).get("rebuildRequired"), bool(row["selects"] and not row["compatibleWithMajor1"]), "rebuildRequired iff selected and incompatible", reqs=["TW-281", "TW-194"])
    with t.case("aibox --version"):
        h = Home(t)
        r = h.run([h.exe("aibox"), "--version"])
        t.check("1.1.0" in r.out, "aibox --version names featureVersion 1.1.0", reqs="TW-008", result=r)
    # the recorded terminal signals
    sig = {"recorded": ({"COLORFGBG": "0;15", "TERM": "xterm-256color"}, c.fixture("signals/recorded.json")),
           "rxvt-default": ({"COLORFGBG": "15;default;0", "TERM": "xterm-256color"}, c.fixture("signals/rxvt-default.json")),
           "no-color-empty": ({"COLORFGBG": "0;15", "NO_COLOR": "", "TERM": "xterm-256color"}, c.fixture("signals/no-color-empty.json")),
           "no-color-set": ({"NO_COLOR": "1", "TERM": "xterm-256color"}, {"colorfgbg": None, "noColor": True, "italic": True}),
           "absent-defaults": ({"TERM": None}, c.fixture("signals/absent-defaults.json")),
           "no-italics": ({"TERM": "vt100"}, {"colorfgbg": None, "noColor": False, "italic": False}),
           "injection": ({"COLORFGBG": "0;15\";rm -rf /;#", "TERM": "xterm-256color"}, {"colorfgbg": None, "noColor": False, "italic": True})}
    for name, (env, want) in sig.items():
        with t.case(f"signals {name}"):
            h = theme_home(t)
            r = h.run([h.exe("aibox-tmux"), "session"], extra_env={"COLORFGBG": None, "NO_COLOR": None, **env}, timeout=30)
            p = h.state / "aibox" / "terminal-signals.json"
            t.check(p.is_file(), "aibox-tmux session records terminal-signals.json", reqs="TW-283", result=r)
            doc = json.loads(p.read_text())
            t.eq(c.validate("terminal-signals", doc), [], "the file validates against terminal-signals.schema.json", reqs="TW-283")
            t.eq(doc, want, "the recorded signals equal the fixture", reqs="TW-283")
            t.eq(oct(p.stat().st_mode & 0o777), "0o600", "mode 0600", reqs="TW-283")
            t.check(not [x for x in p.parent.iterdir() if x.name.startswith("terminal-signals") and x.name != "terminal-signals.json"], "no temporary file is left (written by rename)", reqs="TW-283")
    for name, doc in (("invalid extra member", c.fixture("signals/invalid/extra-member.json")), ("invalid colorfgbg", c.fixture("signals/invalid/colorfgbg-injection.json"))):
        with t.case(f"signals file {name}"):
            t.check(bool(c.validate("terminal-signals", doc)), "the schema rejects the fixture", reqs="TW-283")
            h = theme_home(t, workspace={"theme": "solarized", "mode": "auto"})
            write(h.state / "aibox" / "terminal-signals.json", json.dumps(doc), 0o600)
            r, rdoc, _ = h.refresh_json("--scope", "tmux")
            t.check(r.exit == 0, "a refresh with an invalid signals file succeeds with the defaults (null, false, null)", reqs="TW-283", result=r)
            s = json.loads((h.generation_dir() / "theme" / "selection.json").read_text())
            t.eq(s["signals"], {"colorfgbg": None, "noColor": False, "italic": None}, "the recorded signals of selection.json are the defaults", reqs="TW-283")
    with t.case("CLI and MCP agree although their environments differ"):
        out = []
        same_project = None
        for via in ("cli", "mcp"):
            h = theme_home(t, workspace={"theme": "solarized", "mode": "auto"}, project=same_project)
            same_project = h.project
            h.write_theme_marker("compatible")
            write(h.state / "aibox" / "terminal-signals.json", json.dumps({"colorfgbg": "0;15", "noColor": False, "italic": True}), 0o600)
            if via == "cli":
                r, doc, rid = h.refresh_json("--scope", "tmux", extra_env={"COLORFGBG": "15;0", "NO_COLOR": "1", "TERM": "dumb"})
            else:
                h.extra_env.update({"COLORFGBG": "7;0", "TERM": "vt100", "NO_COLOR": ""})
                cl = mcp_client(h)
                try:
                    rid = h.rid("m")
                    reply = cl.call("refresh_workspace", {"requestId": rid, "projectRoot": str(h.project), "scope": "tmux", "expectedInputDigest": input_digest(h) or "sha256:" + "0" * 64})
                    doc = mcp.structured(reply)
                finally:
                    cl.close()
            out.append((h, doc, rid))
        (h1, d1, r1), (h2, d2, r2) = out
        t.check(d1 is not None and d2 is not None, "both results exist", reqs="TW-283")
        if d1 and d2:
            n1, n2 = norm(d1, h1, r1), norm(d2, h2, r2)
            for n in (n1, n2):
                n.pop("requestId", None)
                n.get("actors", {}).pop("initiator", None)
                n.pop("evidence", None)
                if isinstance((n.get("data") or {}).get("changedFiles"), list):
                    n["data"]["changedFiles"] = sorted(n["data"]["changedFiles"])  # R-SORT: the placeholder changes the order of two results
            t.eq(n1, n2, "the results are equal except actors.initiator and requestId", reqs=["TW-283", "TW-200"])
        f1 = {p: sha256_bytes((h1.generation_dir() / p).read_bytes()) for p in THEME_PART if (h1.generation_dir() / p).is_file()}
        f2 = {p: sha256_bytes((h2.generation_dir() / p).read_bytes()) for p in THEME_PART if (h2.generation_dir() / p).is_file()}
        t.check(bool(f1) and f1 == f2, "the theme part is byte-equal (equal generation ids)", reqs=["TW-283", "TW-012"], actual=(sorted(f1), sorted(f2)))
        t.eq(h1.current_id(), h2.current_id(), "the generation IDs are equal", reqs="TW-012")
    # the chooser row and its collisions
    row = c.fixture("keymap/theme.json")[0]
    for case in c.fixture("keymap/theme-collisions.json")["cases"]:
        with t.case(f"chooser key {case['id']}"):
            ws = {"tmux": {"theme_switch": case["themeSwitch"], "layout_switch": {"enabled": case["layoutSwitchEnabled"], "prefix-key": case["layoutSwitchPrefixKey"]}}}
            h = theme_home(t, workspace=ws)
            r, doc, _ = h.refresh_json("--scope", "tmux")
            if case["result"] == "invalid_input":
                t.check(r.exit == 2 and ((doc or {}).get("error") or {}).get("code") == "invalid_input", "refused with invalid_input", reqs="TW-282", result=r)
                msg = json.dumps((doc or {}).get("error") or {})
                key = case["collidesWith"]
                t.check(any(x in msg for x in (key, key.split("(")[-1].rstrip(")"), key.split()[-1])), "the message names the colliding binding", reqs="TW-282", actual=msg[:300])
                t.check(h.current_id() is None, "no generation is written", reqs="TW-282")
                continue
            t.check(r.exit == 0, "the refresh succeeds", reqs="TW-282", result=r)
            km = json.loads((h.generation_dir() / "tmux" / "keymap.json").read_text())
            rows = [b for b in km if b.get("source") == "theme"]
            if case["result"] == "bound":
                want = {**row, "key": case["themeSwitch"]["prefix-key"]}
                t.eq(rows, [want], "keymap.json holds the theme row of the fixture", reqs=["TW-282", "TW-074"])
                t.eq(c.validate("keymap", km), [], "keymap.json validates (source theme)", reqs="TW-282")
                r2 = h.run([h.exe("aibox-tmux"), "keys"])
                t.check("Choose theme" in r2.out, "aibox-tmux keys lists the row", reqs=["TW-072"], result=r2)
            else:
                t.eq(rows, [], "no theme chooser is bound", reqs="TW-074")
    with t.case("without the theme part no chooser is bound and keys says what it needs"):
        h = theme_home(t, selects=False)
        h.refresh()
        km = json.loads((h.generation_dir() / "tmux" / "keymap.json").read_text())
        t.eq([b for b in km if b.get("source") == "theme"], [], "no theme row", reqs="TW-074")
        r = h.run([h.exe("aibox-tmux"), "keys"])
        t.check("workspace/theme" in r.out, "the human output says the chooser needs the Feature workspace/theme", reqs=["TW-074", "TW-072"], result=r)
    with t.case("with the theme part keys does not say it is missing"):
        h = theme_home(t)
        h.refresh()
        r = h.run([h.exe("aibox-tmux"), "keys"])
        t.check("needs the Feature" not in r.out and "Choose theme" in r.out, "the sentence is printed only where the part does not apply", reqs=["TW-072", "TW-074"], result=r)
    with t.case("scope theme"):
        h = theme_home(t)
        fx = c.fixture("refresh/theme-scope-usage-error.json")
        r = h.run([h.exe("aibox"), *fx["cli"]["argv"], "--project", str(h.project), "--format", "json"])
        t.eq(r.exit, fx["cli"]["exitCode"], "the CLI exits 2 (usage_error)", reqs="TW-199", result=r)
        t.check(not r.out.strip().startswith("{") or '"operation"' not in r.out, "no operation result is written", reqs="TW-199", actual=r.out[:200])
        cl = mcp_client(h)
        try:
            reply = cl.call("refresh_workspace", {"requestId": h.rid("m"), "projectRoot": str(h.project), **fx["mcp"]["arguments"]})
        finally:
            cl.close()
        t.eq((reply.get("error") or {}).get("code"), fx["mcp"]["jsonRpcCode"], "MCP answers -32602", reqs="TW-199", actual=str(reply)[:200])


def reset_commands(calls: list[str]) -> list[str]:
    start = next((i for i, c in enumerate(calls) if c.startswith("unbind-key")), None)
    end = next((i for i, c in enumerate(calls) if c.startswith("source-file") and c.endswith("/tmux.conf") and "aibox-validate" not in c), None)
    if start is None or end is None or end < start:
        return []
    return [re.sub(r"source-file \S*/tmux\.conf", "source-file <candidate>/tmux.conf", c) for c in calls[start:end + 1]]


@journey("J-TW-28", "offline-tmux", ["TW-018", "TW-075", "TW-201", "TW-280"])
def j28(t: T) -> None:
    """J-TW-28: the include line before the plugins, palette.conf in a real tmux 3.5a, reload and reset of the palette."""
    tmx = need_tmux(t)
    c = t.c
    inc = c.fixture("render/palette-include.json")
    with t.case("include line order"):
        h = theme_home(t, tmux="real")
        h.refresh()
        conf = (h.generation_dir() / "tmux" / "tmux.conf").read_text().splitlines()
        idx = [i for i, ln in enumerate(conf) if ln.strip() == inc["line"]]
        plug = [i for i, ln in enumerate(conf) if "run-shell" in ln and "/tmux/plugins/" in ln]
        t.eq(len(idx), 1, "tmux.conf holds the include line once", reqs="TW-018", actual=idx)
        t.check(bool(idx) and bool(plug) and idx[0] < plug[0], "the include line stands before the first plugin run-shell", reqs="TW-018", actual=(idx, plug[:2]))
        h2 = theme_home(t, selects=False, tmux="real")
        h2.refresh()
        t.check("palette.conf" not in (h2.generation_dir() / "tmux" / "tmux.conf").read_text(), "a generation without palette.conf has no include line", reqs="TW-018")
        t.check(not (h2.generation_dir() / "tmux" / "palette.conf").exists(), "and no palette.conf", reqs=["TW-018", "TW-280"])
    with t.case("palette loads in a fresh server"):
        h = theme_home(t, tmux="real", workspace={"theme": "gruvbox", "mode": "dark"})
        h.write_signals(None, False, True)
        h.refresh()
        gen = h.generation_dir()
        stub_plugins(t, h)
        try:
            s = sock(h)
            r = subprocess.run([tmx, "-S", s, "-f", "/dev/null", "new-session", "-d", "-s", "p", "-x", "100", "-y", "30", "sleep 600"], env=h.env(), capture_output=True, text=True, timeout=20)
            t.eq(r.returncode, 0, "a private server starts", reqs="TW-280", actual=r.stderr[:200])
            r = subprocess.run([tmx, "-S", s, "source-file", str(gen / "tmux" / "tmux.conf")], env=h.env(), capture_output=True, text=True, timeout=30)
            t.check(r.returncode == 0 and not (r.stdout + r.stderr).strip(), "source-file of tmux.conf reports no error", reqs=["TW-018", "TW-280"], actual=(r.stdout + r.stderr)[:300])
            pal = (gen / "tmux" / "palette.conf").read_text()
            for m in re.finditer(r'^set -g (\S+) "(.*)"$', pal, re.M):
                got = tm(h, "show-options", "-gv", m.group(1)).strip()
                t.eq(got, m.group(2), f"option {m.group(1)} has the value of palette.conf", reqs=["TW-018", "TW-280"])
            t.eq(tm(h, "show-options", "-gv", "@powerkit_custom_theme_path").strip(), str(gen / "tmux" / "powerkit-theme.sh"), "#{d:current_file} is expanded by source-file -F (premise U3)", reqs=["TW-018"])
            env = tm(h, "show-environment", "-g", "AIBOX_THEME_ID").strip()
            t.eq(env, "AIBOX_THEME_ID=gruvbox-dark", "AIBOX_THEME_ID is set in the global environment", reqs="TW-280")
            keys = tm(h, "list-keys", "-T", "prefix")
            t.check(re.search(r"\sT\s+run-shell -b \"aibox-theme menu --client", keys) is not None, "the chooser key is bound with --client", reqs=["TW-075", "TW-282"], actual=keys[-300:])
            if not t.tools.__dict__.get("powerkit"):
                t.note("premise U5 (PowerKit reads the custom theme at its first start) is not verified here: the pinned PowerKit is not part of the gate image; the host journey J-TH-31 verifies it")
        finally:
            kill_server(h)
            remove_stubs()
    with t.case("reload commands of the golden (fake tmux with a server)"):
        golden = {x["id"]: x for x in c.fixture("render/reload-theme-cases.json")}["with-palette-to-without"]
        h = theme_home(t, selects=True)
        h.refresh()
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project))
        prev_options = set(evaluator.evaluate((h.generation_dir() / "tmux" / "tmux.conf").read_text()).options)
        h.definition(aibox_def(None))
        n0 = len(h.calls("tmux"))
        r, doc, _ = h.refresh_json("--scope", "tmux")
        t.check(r.exit == 0, "refresh to a generation without the theme part succeeds", reqs="TW-201", result=r)
        calls = [x for x in flat_calls(h, n0) if "aibox-validate" not in x]
        got = reset_commands(calls)
        # R-RESET-OPTIONS (READINGS.md): TW-201 resets every option name that the previous tmux.conf sets; the golden's previousOptions omit
        # a few that the generation sets (@aibox_status_hide_right_below is in option-cases.json `defaults`). The golden commands must
        # appear unchanged and in order; every further command must be `set-option -gu <name>` of an option the previous conf sets.
        want = golden["expectedCommands"]
        it = iter(got)
        in_order = all(any(g == w for g in it) for w in want)
        extra = [g for g in got if g not in want]
        bad = [g for g in extra if not (g.startswith("set-option -gu ") and g.split()[-1] in prev_options and g.split()[-1] not in golden["previousOptions"])]
        t.check(in_order and not bad, "the reset and load commands equal reload-theme-cases.json", reqs=["TW-201"], expected=want, actual={"commands": got, "unexpected": bad})
    with t.case("reset of the palette in a real server"):
        h = theme_home(t, tmux="real", workspace={"theme": "gruvbox", "mode": "dark"})
        h.write_signals(None, False, True)
        h.refresh()
        stub_plugins(t, h)
        s = sock(h)
        try:
            subprocess.run([tmx, "-S", s, "-f", str(h.generation_dir() / "tmux" / "tmux.conf"), "new-session", "-d", "-s", "p", "-x", "100", "-y", "30", "sleep 600"], env=h.env(), capture_output=True, timeout=20)
            subprocess.run([tmx, "-S", s, "set-option", "-g", "@user_option", "mine"], env=h.env(), capture_output=True)
            t.eq(tm(h, "show-options", "-gv", "@powerkit_theme").strip(), "custom", "the palette is loaded")
            pid = tm(h, "list-panes", "-a", "-F", "#{pane_pid}").split()
            h.definition(aibox_def(None))
            r, doc, _ = h.refresh_json("--scope", "tmux")
            t.check(r.exit == 0, "refresh without the theme part succeeds", reqs="TW-201", result=r)
            opts = ["@powerkit_custom_theme_path", "@powerkit_theme", "menu-border-style", "menu-selected-style", "menu-style", "message-command-style", "message-style",
                    "mode-style", "pane-active-border-style", "pane-border-style", "popup-border-style", "popup-style", "status-style", "window-active-style", "window-style"]
            h2 = theme_home(t, tmux="real", selects=False)
            h2.refresh()
            stub_plugins(t, h2)
            s2 = str(h2.root / "fresh.sock")
            subprocess.run([tmx, "-S", s2, "-f", str(h2.generation_dir() / "tmux" / "tmux.conf"), "new-session", "-d", "-s", "f", "sleep 60"], env=h2.env(), capture_output=True, timeout=20)
            for o in opts:
                live = tm(h, "show-options", "-g", o).strip()
                fresh = subprocess.run([tmx, "-S", s2, "show-options", "-g", o], env=h2.env(), capture_output=True, text=True).stdout.strip()
                t.eq(live, fresh, f"{o}: the live server equals a server started from the generation without the palette", reqs=["TW-201", "TW-280"])
            t.check("AIBOX_THEME_ID" not in tm(h, "show-environment", "-g").replace("-AIBOX_THEME_ID", ""), "AIBOX_THEME_ID is no longer set", reqs="TW-201")
            t.check(re.search(r"\sT\s+run-shell -b \"aibox-theme", tm(h, "list-keys", "-T", "prefix")) is None, "the chooser key is gone", reqs="TW-201")
            t.eq(tm(h, "show-options", "-gv", "@user_option").strip(), "mine", "an option of the user is untouched", reqs="TW-201")
            t.eq(tm(h, "list-panes", "-a", "-F", "#{pane_pid}").split(), pid, "no pane was restarted", reqs="TW-201")
            subprocess.run([tmx, "-S", s2, "kill-server"], env=h2.env(), capture_output=True)
        finally:
            kill_server(h)
            remove_stubs()
    with t.case("log popup uses lnav -I of the theme part"):
        outs = {}
        for sel in (True, False):
            h = theme_home(t, selects=sel)
            h.refresh()
            write(h.bin / "lnav", "#!/bin/sh\nprintf 'LNAV %s\\n' \"$*\" >> \"$LNAV_LOG\"\nexit 0\n", 0o755)
            logf = h.root / "lnav.log"
            write(h.state / "aibox" / "logs" / "session.log", "2026-01-01T00:00:00Z info x\n")
            r = h.run([h.exe("aibox-tmux"), "logs"], extra_env={"LNAV_LOG": str(logf), "TERM": "xterm"}, timeout=20)
            outs[sel] = (logf.read_text() if logf.exists() else "", r)
        t.check(f"-I {Path('.')}" != "" and "-I" in outs[True][0] and "/theme/lnav" in outs[True][0], "with the theme part lnav starts with -I <generated/current>/theme/lnav", reqs="TW-075", result=outs[True][1], actual=outs[True][0][:200])
        t.check("-I" not in outs[False][0], "without the theme part lnav starts without -I", reqs="TW-075", actual=outs[False][0][:200])
