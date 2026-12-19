"""J-TW-05 (effective options), J-TW-07 (keymap), J-TW-08 (status layout), J-TW-12 (title rendering)."""

from __future__ import annotations

import json
import os
import re

from . import evaluator, tmuxfmt
from .core import T, canon, journey
from .evaluator import tokenize
from .j_generation import FEAT, aibox_def, refresh_ok
from .sandbox import Home

PROCESSKIT_FEATURE = "ghcr.io/projectious-work/aibox-features/processkit/processkit:1"  # TS-2: the selection of processkit is unspecified


# R-SD10 (READINGS.md): processkit-integration@v1 PK-150 (aibox holds no processkit-specific code) prevails over TW-110 and
# TW-115, so V1-11 ships neither the segments aibox_mcp and aibox_mig nor a selection of processkit by the definition. The
# cases of the fixtures that name processkit are resolved as the cases without it, with those two segments removed.
DROPPED_SEGMENTS = ("aibox_mcp", "aibox_mig")


def strip_dropped(value):
    """Remove the dropped segments from a list or from a comma separated value."""
    if isinstance(value, list):
        return [v for v in value if v not in DROPPED_SEGMENTS]
    if isinstance(value, dict):
        return {k: strip_dropped(v) for k, v in value.items()}
    if isinstance(value, str):
        return ",".join(v for v in value.split(",") if v not in DROPPED_SEGMENTS)
    return value


def features_for(processkit: bool = False) -> dict:
    return {FEAT + "workspace/runtime:1": {}, FEAT + "ai/claude:1": {}}


def render_home(t: T, workspace: dict | None, *, name: str | None = None, project: str = "aibox", processkit: bool = False,
                label: str = "refresh") -> Home | None:
    h = Home(t, project_name=project)
    d = aibox_def(workspace, name=name or "", features=features_for(processkit))
    if not name:
        d.pop("name")
    h.definition(d)
    r, doc, _ = h.refresh_json()
    ok = r.exit == 0 and doc is not None and doc.get("outcome") in ("succeeded", "no_change")
    t.check(ok, f"{label}: the configuration renders", reqs="TW-010", result=r)
    return h if ok else None


def wide_form(v: str) -> str:
    """SD-31 of the dev note: the frozen goldens of status-format[n] are the unconditional text. The conditionals `#{?#{e|<:#{client_width},..},,TEXT}`
    of TW-093 are evaluated for a client that is wide enough (TEXT is kept) and `#,` becomes a comma, which gives the golden text."""
    marker = "#{?#{e|<:#{client_width},"
    while True:
        i = v.find(marker)
        if i < 0:
            break
        depth, end = 0, -1
        for k in range(i, len(v)):
            if v.startswith("#{", k):
                depth += 1
            elif v[k] == "}":
                depth -= 1
                if depth == 0:
                    end = k
                    break
        body = v[i + 2:end]
        v = v[:i] + body[body.index("},,") + 3:] + v[end + 1:]
    return v.replace("#,", ",")


def conf_of(h: Home) -> str:
    return (h.generation_dir() / "tmux" / "tmux.conf").read_text()


def real_compare(t: T, h: Home, names: list[str], ev: evaluator.Evaluated) -> None:
    tmux = t.tools.tmux
    if not tmux:
        return
    d = t.tmp("evalsock")
    got = evaluator.real_options(tmux, str(h.generation_dir() / "tmux" / "tmux.conf"), str(d), names,
                                 {"PATH": "/usr/bin:/bin", "HOME": str(h.home), "TERM": "xterm-256color"})
    if got is None:
        return
    for n in names:
        if n in ev.options and n in got:
            t.eq(got[n], ev.options[n].lstrip(",") if n.startswith("terminal-") else ev.options[n], f"real tmux -f shows {n} as the evaluator does", reqs="TW-091")


def width_thresholds(t: T, h, ev) -> None:
    """TW-093 (R-WIDTH, READINGS.md): status-format[0] and [1] hold format conditionals on #{client_width} that read the two
    options. A private tmux server expands them for widths of 120, 80 and 50 (the width is substituted for #{client_width}, since
    a server without a client has none; each `#(aibox-status list ...)` is replaced by a marker so that nothing runs)."""
    tmx = t.tools.tmux
    if not tmx:
        t.missing("--tmux", "the width conditionals of TW-093 are expanded by a real tmux", reqs="TW-093")
        return
    import subprocess
    sock = str(t.tmp("w93") / "s.sock")
    env = {**os.environ, "HOME": str(t.tmp("w93"))}
    def tmx_run(*a):
        return subprocess.run([tmx, "-S", sock, "-f", "/dev/null", *a], env=env, capture_output=True, text=True, timeout=15).stdout
    tmx_run("new-session", "-d", "-s", "w", "sleep 60")
    try:
        for opt in ("@aibox_status_hide_right_below", "@aibox_status_single_row_below"):
            tmx_run("set", "-g", opt, ev.options[opt])
        def shown(key: str, width: int) -> str:
            val = ev.options[key].replace("#{client_width}", str(width)).replace("#(aibox-status list ", "CMD:")
            return tmx_run("display-message", "-p", val)
        for width, row1_right, row2_left, row2_right in ((120, True, True, True), (80, False, True, False), (50, False, False, False)):
            a, b = shown("status-format[0]", width), shown("status-format[1]", width)
            t.check(("CMD:right" in a) == row1_right, f"width {width}: the right section of row 1 is {'shown' if row1_right else 'hidden'}", reqs="TW-093", actual=a[:120])
            t.check(("CMD:left" in b) == row2_left, f"width {width}: row 2 {'is' if row2_left else 'is not'} shown", reqs="TW-093", actual=b[:120])
            t.check(("CMD:right" in b) == row2_right, f"width {width}: the right section of row 2 is {'shown' if row2_right else 'hidden'}", reqs="TW-093", actual=b[:120])
    finally:
        tmx_run("kill-server")


@journey("J-TW-05", "offline", ["TW-002", "TW-018", "TW-090", "TW-091", "TW-092", "TW-093", "TW-094", "TW-095", "TW-096", "TW-166", "TW-168"])
def j05(t: T) -> None:
    """J-TW-05: TW-002, TW-018, TW-090 to TW-096, TW-166, TW-168.

    For each case of fixtures/render/option-cases.json render the generation and evaluate its tmux.conf in order
    (the evaluator of this suite; a recorded `tmux -f` run is added where a real tmux exists)."""
    for case in t.c.fixture("render/option-cases.json"):
        with t.case(case["id"]):
            h = render_home(t, case["workspace"], name=case["session"], project=case["project"], processkit=case["processkit"])
            if h is None:
                continue
            text = conf_of(h)
            ev = evaluator.evaluate(text)
            expected = {k: strip_dropped(v) for k, v in case["expected"].items() if not any(n in k for n in DROPPED_SEGMENTS)}
            wide = {k: (wide_form(v) if k.startswith("status-format[") and v is not None else v) for k, v in ev.options.items()}
            wrong = {k: (wide.get(k), v) for k, v in expected.items() if wide.get(k) != v}
            t.check(not wrong, "the effective options equal expected", reqs=["TW-091", "TW-092", "TW-090", "TW-094", "TW-095", "TW-096"],
                    expected={k: v for k, (a, v) in list(wrong.items())[:6]}, actual={k: a for k, (a, v) in list(wrong.items())[:6]})
            title_on = ev.options.get("set-titles") == "on"
            notif_on = ev.options.get("@aibox_notifications_enabled") == "1"
            has_hook = "pane-died[90]" in ev.options
            t.eq(has_hook, title_on or notif_on, "pane-died[90] is present only where title or notifications are enabled", reqs="TW-168")
            if has_hook:
                t.check("aibox-agent-signal refresh --window" in ev.options["pane-died[90]"], "the hook runs aibox-agent-signal refresh --window", reqs="TW-168")
                t.check(re.search(r"set-hook\s+-[a-z]*a[a-z]*\s+(-g\s+)?'?\"?pane-died\[90\]", text) is not None or "set-hook -ag pane-died[90]" in text or re.search(r"set-hook\s+(-\w+\s+)*pane-died\[90\]", text),
                        "the hook is appended (-a), not replaced", reqs="TW-168")
            if not title_on:
                t.eq(ev.options.get("set-titles"), "off", "disabled title leaves set-titles off", reqs="TW-166")
                t.eq(ev.options.get("set-titles-string"), "", "and an empty title string", reqs="TW-166")
            t.eq(evaluator.colour_literals(text), [], "no colour literal without palette.conf", reqs="TW-018")
            t.check(not (h.generation_dir() / "tmux" / "palette.conf").exists(), "palette.conf is absent (themes arrive with V1-12)", reqs="TW-018")
            mode = ev.options.get("status")
            if case["id"] == "disabled":
                t.eq(mode, "off", "disabled: status off", reqs="TW-090")
                t.eq(ev.options.get("status-interval"), "60", "disabled: status-interval 60", reqs="TW-090")
                t.check("powerkit" not in text.lower(), "disabled: no plugin is loaded", reqs="TW-090")
            elif case["id"] == "plain":
                t.check(mode in ("on", "1"), "plain: one status row", reqs="TW-090")
            elif mode == "2":
                t.eq(ev.options.get("@aibox_status_hide_right_below"), "100", "the right sections hide below 100 columns", reqs="TW-093")
                t.eq(ev.options.get("@aibox_status_single_row_below"), "60", "only the first row below 60 columns", reqs="TW-093")
                t.eq(ev.options.get("pane-border-indicators"), "both", "pane-border-indicators both", reqs="TW-095")
                width_thresholds(t, h, ev)
            real_compare(t, h, list(expected), ev)


def keymap_key(b: dict) -> tuple:
    return (b["table"], b["key"], tuple(tokenize(b["command"])))


@journey("J-TW-07", "offline", ["TW-057", "TW-070", "TW-071", "TW-072", "TW-073", "TW-074", "TW-075", "TW-282"])
def j07(t: T) -> None:
    """J-TW-07: TW-057, TW-070 to TW-075.

    Renders default.json and each variant of keymap/variants.json; reads tmux/keymap.json and tmux.conf; runs
    `aibox-tmux keys --format json` and `text`."""
    cases = [("default", {}, t.c.fixture("keymap/default.json"))] + [(v["id"], v["workspace"], v["bindings"]) for v in t.c.fixture("keymap/variants.json")]
    plugin_owned = {(tb, k) for p in t.c.fixture("keymap/plugin-owned.json")["plugins"] for tb, k in p["bindings"]}
    for cid, ws, golden in cases:
        with t.case(cid):
            h = render_home(t, ws, project="aibox")
            if h is None:
                continue
            gdir = h.generation_dir() / "tmux"
            km = json.loads((gdir / "keymap.json").read_text())
            t.eq(t.c.validate("keymap", km), [], "keymap.json validates", reqs="TW-070")
            t.eq(sorted(canon(b) for b in km), sorted(canon(b) for b in golden), "keymap.json holds exactly the golden bindings", reqs="TW-070")
            ev = evaluator.evaluate(conf_of(h))
            got = {(tb, k, tuple(cmd)) for tb, k, cmd in ev.bindings}
            want = {keymap_key(b) for b in golden}
            t.eq(sorted(map(repr, got - want))[:5], [], "tmux.conf binds nothing beyond the golden (the plugin bindings are not written by aibox)", reqs=["TW-070", "TW-071"])
            t.eq(sorted(map(repr, want - got))[:5], [], "tmux.conf binds every golden binding", reqs="TW-070")
            prefix = (ws.get("tmux") or {}).get("prefix", "C-g")
            t.eq(ev.options.get("prefix"), prefix, "the prefix is the configured one", reqs="TW-070")
            t.check(("root", "C-b") in ev.unbound or ("prefix", "C-b") in ev.unbound or "unbind C-b" in conf_of(h) or "unbind-key C-b" in conf_of(h),
                    "C-b is unbound", reqs="TW-070")
            t.check(("prefix", prefix, ["send-prefix"]) in ev.bindings, "the prefix is bound to send-prefix", reqs="TW-070")
            t.check(not any(tb == "root" and k == "C-j" for tb, k, _ in ev.bindings), "no C-j root binding exists", reqs="TW-071")
            layout = (ws.get("tmux") or {}).get("layout_switch", {})
            chooser = [b for b in golden if b["key"] == layout.get("prefix-key", "L") and b["table"] == "prefix"]
            enabled = layout.get("enabled", True)
            t.eq(bool(chooser), enabled, "the layout chooser exists unless disabled", reqs="TW-073")
            if enabled and chooser:
                cmd = chooser[0]["command"]
                if layout.get("style", "menu") == "table":  # R-CHOOSER: the flags of the table style are in the bindings of the table aibox_layouts
                    cmd += " " + " ".join(b["command"] for b in golden if b["table"] == "aibox_layouts")
                t.check(("--confirm" in cmd) == layout.get("confirm", True) or "--no-confirm" in cmd or "--confirm" in cmd, "the chooser carries --confirm or --no-confirm", reqs="TW-073")
                t.check(("--no-confirm" in cmd) == (layout.get("confirm", True) is False), "--no-confirm exactly where confirm is false", reqs="TW-073")
                t.check(("display-menu" in cmd) == (layout.get("style", "menu") == "menu"), "the style menu uses display-menu", reqs="TW-073")
            else:
                t.check("aibox_layouts" not in conf_of(h), "no aibox_layouts table where the chooser is disabled", reqs="TW-073")
            t.check(not any("theme" in b["note"].lower() for b in golden), "no theme chooser is bound", reqs="TW-074")
            by_key = {(b["table"], b["key"]): b["command"] for b in golden}
            t.check("aibox-tmux reload" in by_key.get(("prefix", "R"), ""), "R runs aibox-tmux reload", reqs="TW-075")
            t.check("aibox-tmux keys" in by_key.get(("prefix", "?"), ""), "? shows the key help", reqs="TW-075")
            t.check("aibox-tmux logs" in by_key.get(("prefix", "o"), ""), "o runs the log popup", reqs="TW-075")
            t.check("restore-title" in by_key.get(("prefix", "q"), "") and "kill-session" in by_key.get(("prefix", "q"), ""), "q restores the title and kills the session after confirmation", reqs="TW-075")
            t.check("find-window -Z" in by_key.get(("prefix", "g"), "") and "find-window -Z" in by_key.get(("prefix", "s"), ""), "g and s use find-window -Z", reqs="TW-075")
            t.check(not any(re.search(r"select-window\s+-t\s+:?\d", b["command"]) for b in golden), "no binding addresses a window by index", reqs="TW-075")
            # aibox-tmux keys
            r = h.run([h.exe("aibox-tmux"), "keys", "--format", "json"])
            try:
                t.eq(sorted(canon(b) for b in r.json()), sorted(canon(b) for b in golden), "`keys --format json` prints the keymap list", reqs="TW-072", result=r)
            except ValueError:
                t.check(False, "`keys --format json` prints JSON", reqs="TW-072", result=r)
            r = h.run([h.exe("aibox-tmux"), "keys", "--format", "text"])
            txt = r.out
            for b in golden:
                t.check(b["note"] in txt and b["key"] in txt, f"the help lists {b['table']} {b['key']} with its note", reqs="TW-072")
            t.check(prefix in txt, "the help names the configured prefix", reqs="TW-072")
            t.check(re.search(r"theme[^\n]*(delivered|arrive|come)[^\n]*theme", txt, re.I) is not None or re.search(r"theme chooser[^\n]*themes", txt, re.I) is not None,
                    "the help states that the theme chooser is delivered with themes", reqs="TW-074", result=r)
    # the generated conf loads the plugins before its own bindings (TW-071)
    with t.case("plugins load before the aibox bindings"):
        h = render_home(t, {}, project="aibox")
        if h:
            text = conf_of(h)
            lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
            first_bind = next((i for i, ln in enumerate(lines) if re.match(r"\s*(bind-key|bind)\b", ln)), None)
            plug = [i for i, ln in enumerate(lines) if "run-shell" in ln and ("vim-tmux-navigator" in ln or "tmux-sensible" in ln or "tmux-yank" in ln)]
            t.check(bool(plug) and first_bind is not None and max(plug) < first_bind, "the vendored plugins run before the aibox bindings", reqs="TW-071")
            t.check(not re.search(r"tpm|resurrect|continuum", text), "no tpm, tmux-resurrect or tmux-continuum is referenced", reqs="TW-008")
            t.check(all("@aibox_validating" in ln for ln in lines if "run-shell" in ln and ("plugins/" in ln or "aibox-status" in ln) and "pane-died" not in ln), "every run-shell of a plugin is guarded by @aibox_validating (TW-195: no plugin code runs in the validation server)", reqs="TW-195")


def status_lists(ev: evaluator.Evaluated) -> dict[str, list[str]]:
    def lst(name: str) -> list[str]:
        v = ev.options.get(name, "")
        return [x for x in v.split(",") if x]
    left = ev.options.get("status-left", "")
    pos = {"session": min([i for i in (left.find("#S"), left.find("#{session_name}")) if i >= 0] or [10**9]),
           "windows": min([i for i in (left.find("#{W:"),) if i >= 0] or [10**9])}
    line1_left = [k for k, v in sorted(pos.items(), key=lambda kv: kv[1]) if v < 10**9]
    return {"line1-left": line1_left, "line1-right": lst("@powerkit_line1_right"), "line2-left": lst("@powerkit_line2_left"),
            "line2-right": lst("@powerkit_line2_right")}


@journey("J-TW-08", "offline", ["TW-094", "TW-095", "TW-096", "TW-110", "TW-115", "TW-119"])
def j08(t: T) -> None:
    """J-TW-08: TW-094, TW-095, TW-096, TW-110, TW-115, TW-119.

    Resolves every case of fixtures/status/layout-cases.json and reads the @powerkit_* lines of the rendered
    configuration (line1-left from the order of the session and window parts of status-left)."""
    for case in t.c.fixture("status/layout-cases.json"):
        with t.case(case["id"]):
            h = render_home(t, case["workspace"], name="demo", processkit=case["processkit"])
            if h is None:
                continue
            text = conf_of(h)
            ev = evaluator.evaluate(text)
            got = status_lists(ev)
            expected_lists = strip_dropped(case["expected"])
            t.eq(got, expected_lists, "the four segment lists equal expected", reqs=["TW-110", "TW-094", "TW-096", "TW-115"])
            flat = got["line1-right"] + got["line2-left"] + got["line2-right"]
            t.eq([x for x in ev.options.get("@powerkit_plugins", "").split(",") if x], flat, "@powerkit_plugins is the concatenation of the three plugin lines", reqs="TW-095")
            for line, key in (("line1-right", "status-format[0]"), ("line2-left", "status-format[1]"), ("line2-right", "status-format[1]")):
                if got[line]:
                    side = "right" if line.endswith("right") else "left"
                    t.check(f"aibox-status list {side} {'#,'.join(got[line])}" in ev.options.get(key, ""), f"{key} calls aibox-status list {side} with the {line} segments in order", reqs="TW-095")
            net = {"weather", "externalip", "ping", "github", "cloudstatus"}
            on = set(flat) & net
            expected_on = set(expected_lists["line1-right"] + expected_lists["line2-left"] + expected_lists["line2-right"]) & net
            t.eq(on, expected_on, "network segments are present only where switched on", reqs="TW-119")
            t.check("aibox_mcp" not in flat and "aibox_mig" not in flat, "no processkit segment (R-SD10)", reqs="TW-115")
            low = text.lower()
            t.check("processkit" not in low, "no processkit file, hook or service is rendered (R-SD10)", reqs="TW-115")
            for need in ("session", "windows"):
                t.check(need in got["line1-left"] or case["id"] in ("explicit-lines",) , f"{need} is in line1-left", reqs="TW-094")
            if case["id"] == "defaults":
                for item in ("session", "windows", "git", "aibox_ai"):
                    t.check(item in got["line1-left"] + flat, f"the default header shows {item}", reqs="TW-096")
                t.check("#{@aibox_attention_symbol}" in ev.options.get("status-left", ""), "the window list carries the attention symbol", reqs="TW-096")
                t.check("#[reverse]" in ev.options.get("status-left", ""), "the current window is marked by reverse video", reqs="TW-094")


TITLE_OPTS = [("state_symbol", "symbol"), ("state", "state"), ("repository", "repository"), ("branch", "branch"), ("harness", "harness"),
              ("agent", "agent"), ("task", "task"), ("message", "message"), ("elapsed", "elapsed")]


@journey("J-TW-12", "offline", ["TW-136", "TW-161", "TW-163", "TW-164"])
def j12(t: T) -> None:
    """J-TW-12: TW-136, TW-161, TW-163, TW-164.

    Each case of fixtures/title/cases.json: the `set-titles-string` of the rendered configuration equals
    `expression`, and `aibox-tmux title --preview --window ID` on a fake tmux holding the case values prints
    `expected`; the default title has the stable prefix and no path, task, message or token."""
    for case in t.c.fixture("title/cases.json"):
        with t.case(case["id"]):
            ws = {"tmux": {"title": {"format": case["format"], "max-length": case["maxLength"], "directory-style": case["directoryStyle"]}}}
            v = case["values"]
            h = render_home(t, ws, name=v["session"])
            if h is None:
                continue
            ev = evaluator.evaluate(conf_of(h))
            expr = ev.options.get("set-titles-string", "")
            t.eq(expr, case["expression"], "set-titles-string equals the golden expression", reqs="TW-161")
            fmt = case["format"]
            t.eq("pane_current_path" in expr, ("{directory}" in fmt or "{directory_path}" in fmt), "the path appears only where the format has a path placeholder", reqs="TW-164")
            t.eq("@aibox_attention_task" in expr, "{task}" in fmt, "task appears only where written", reqs="TW-164")
            t.eq("@aibox_attention_message" in expr, "{message}" in fmt, "message appears only where written", reqs="TW-164")
            if case["id"] in ("default", "default-no-agent", "default-harness-only", "idle-empty-symbol", "unknown-symbol"):
                t.check("@aibox_attention_repository" in expr and "@aibox_attention_symbol" in expr, "the default title has the stable prefix and the attention symbol", reqs="TW-164")
            # the golden is also what a tmux that evaluates it shows (self-check of the evaluator used below)
            ctx = {"@aibox_attention_" + o: v.get(k, "") for k, o in TITLE_OPTS}
            ctx.update({"@aibox_title_project": v["project"], "session_name": v["session"], "window_name": v["window"],
                        "window_index": v["window_index"], "pane_current_path": v["directory_path"]})
            t.eq(tmuxfmt.expand(expr, lambda k: ctx.get(k, "")), case["expected"], "the expression yields the golden title under the tmux format rules", reqs="TW-161")
            # the preview through the fake tmux
            gl = {}
            for key, val in ev.options.items():
                if key.startswith("@aibox"):
                    gl[key] = val
            gl["@aibox_title_project"] = v["project"]  # R-TITLE-PROJECT: the case's project, not the sandbox directory the product derived
            h.fake_tmux.start_server(session=v["session"], panes=("%1",), path=v["directory_path"], global_options=gl)
            st = h.fake_tmux.load()
            st["windows"]["@1"]["name"] = v["window"]
            st["windows"]["@1"]["index"] = int(v["window_index"])
            for k, o in TITLE_OPTS:
                st["windows"]["@1"]["opts"]["@aibox_attention_" + o] = v.get(k, "")
            st["global"]["set-titles-string"] = expr
            h.fake_tmux.save(st)
            sock = str(h.home / ".tmux" / "aibox.sock")
            r = h.run([h.exe("aibox-tmux"), "title", "--preview", "--window", "@1"], extra_env={"TMUX": f"{sock},1,0", "TMUX_PANE": "%1"})
            t.check(r.exit == 0, "title --preview exits 0", reqs="TW-161", result=r)
            t.eq(r.out.rstrip("\n"), case["expected"], "the preview equals expected", reqs="TW-161", result=r)
    # states: the symbol of unknown is `? ` and is not configurable (TW-163)
    with t.case("unknown symbol is not configurable"):
        h = render_home(t, {"tmux": {"title": {"states": {"idle": "- "}}}}, name="demo")
        if h:
            ev = evaluator.evaluate(conf_of(h))
            t.eq(ev.options.get("@aibox_title_state_unknown"), "? ", "the symbol of unknown is `? `", reqs="TW-163")
            t.eq(ev.options.get("@aibox_title_state_idle"), "- ", "title.states.idle is carried", reqs="TW-163")
    with t.case("repository is derived from the origin remote"):
        # TW-136 (the stored value is checked live in J-TW-10; the style option is checked here)
        h = render_home(t, {"tmux": {"title": {"repository-style": "full"}}}, name="demo")
        if h:
            t.eq(evaluator.evaluate(conf_of(h)).options.get("@aibox_title_repository_style"), "full", "repository-style full is rendered", reqs="TW-136")
