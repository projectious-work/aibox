"""Case definitions that generate the goldens of terminal-workspace@v1 (see terminal_workspace_reference.py)."""
import copy
import json

FEAT = "ghcr.io/projectious-work/aibox-features/"


def definition(harnesses=(), lazygit=False, order=None, launch=None, workspace=None, name=None, installed=None):
    feats = {FEAT + "workspace/runtime:1": {}}
    for h in (installed if installed is not None else harnesses):
        feats[FEAT + "ai/%s:1" % h] = {}
    if lazygit:
        feats[FEAT + "git-ui/lazygit:1"] = {}
    aib = {"schemaVersion": "1"}
    hs = {}
    if harnesses or order is not None:
        hs["order"] = list(order if order is not None else harnesses)
    if launch:
        hs["launch"] = launch
    if hs:
        aib["harnesses"] = hs
    if workspace:
        aib["workspace"] = workspace
    d = {"features": feats, "customizations": {"aibox": aib}}
    if name:
        d["name"] = name
    return d


def keymap(prefix="C-g", style="menu", enabled=True, confirm=True, key="L", session="aibox"):
    rows = [
        ("prefix", prefix, "send-prefix", "Send the prefix key to the pane"),
        ("prefix", "?", 'display-popup -w 110 -h 90% -E "aibox-tmux keys --format text | less -R"', "Show aibox/tmux key bindings"),
        ("prefix", "h", "select-pane -L", "Select pane left"),
        ("prefix", "j", "select-pane -D", "Select pane down / next harness pane"),
        ("prefix", "k", "select-pane -U", "Select pane up / prev harness pane"),
        ("prefix", "l", "select-pane -R", "Select pane right"),
        ("prefix", "r", 'split-window -h -c "#{pane_current_path}"', "Split pane right"),
        ("prefix", "d", 'split-window -v -c "#{pane_current_path}"', "Split pane down"),
        ("prefix", "x", "kill-pane", "Kill pane"),
        ("prefix", "f", "resize-pane -Z", "Toggle pane zoom"),
        ("prefix", "z", "resize-pane -Z", "Toggle pane zoom (alias)"),
        ("prefix", "q", 'confirm-before -p "kill tmux session %s? (y/n)" "run-shell \'aibox-tmux restore-title --client #{client_tty}\' ; kill-session"' % session, "Kill tmux session"),
        ("prefix", "R", 'run-shell "aibox-tmux reload"', "Reload tmux config"),
        ("prefix", "o", 'display-popup -E -w 90% -h 80% "aibox-tmux logs"', "Open log pane"),
        ("prefix", "g", "find-window -Z 'lazygit'", "Switch to lazygit window"),
        ("prefix", "s", "find-window -Z 'shell'", "Switch to shell window"),
    ]
    dispatch = "aibox-tmux switch-layout %s " + ("--confirm" if confirm else "--no-confirm")
    layouts = [("dev", "d", "Dev (work=files|harness)"), ("ai", "a", "AI (work=files|harness; ai windows)"),
               ("focus", "f", "Focus (one window per harness)"), ("cowork", "w", "Cowork (files|shell + ai windows)")]
    if enabled:
        if style == "table":
            rows.append(("prefix", key, "switch-client -T aibox_layouts", "Choose layout"))
            for n, k, _ in layouts:
                rows.append(("aibox_layouts", k, "run-shell '%s'" % (dispatch % n), "Switch to the %s layout" % n))
            rows.append(("aibox_layouts", "Escape", 'display-message "layout switch cancelled"', "Cancel layout switch"))
        else:
            cmd = 'display-menu -T "#[align=centre]Layout" -x C -y C'
            for n, k, d in layouts:
                cmd += ' "%s" %s "run-shell \'%s\'"' % (d, k, dispatch % n)
            cmd += ' "" "Cancel" q ""'
            rows.append(("prefix", key, cmd, "Choose layout"))
    out = [{"table": t, "key": k, "command": c, "note": n, "source": "aibox"} for t, k, c, n in rows]
    return out


def hook_input_cases(R):
    """Replay of hook inputs (terminal-workspace@v3 TW-300, TW-301); the member names and values are those of observed inputs."""
    def task(type_, status="running", **kw):
        return dict({"id": "CANARY-TASK-id", "type": type_, "status": status, "description": "CANARY-TASK description"}, **kw)
    shell = task("shell", command="CANARY-TASK command")
    agent = task("subagent", agent_type="general-purpose")
    prompt = ("working", {"hook_event_name": "UserPromptSubmit", "prompt": "CANARY-TASK prompt"})
    idle = ("question", {"hook_event_name": "Notification", "message": "Claude is waiting for your input", "notification_type": "idle_prompt"})
    permission = ("question", {"hook_event_name": "Notification", "notification_type": "permission_prompt"})

    def stop(tasks, **kw):
        return ("done", dict({"hook_event_name": "Stop", "model": "claude-x", "effort": {"level": "medium"}, "background_tasks": tasks, "session_crons": []}, **kw))
    no_member = ("done", {"hook_event_name": "Stop"})
    rows = [
        ("shell-then-finished", "claude", [prompt, stop([shell]), prompt, stop([])]),
        ("subagent-then-finished", "claude", [prompt, stop([agent]), prompt, stop([])]),
        ("workflow-keeps-working", "claude", [prompt, stop([task("workflow", name="CANARY-TASK name")])]),
        ("idle-reminder-ignored", "claude", [prompt, stop([shell]), idle, idle, prompt, stop([])]),
        ("idle-reminder-without-background", "claude", [prompt, stop([]), idle]),
        ("permission-during-background", "claude", [prompt, stop([agent]), permission, idle, prompt, stop([agent]), idle]),
        ("monitor-only-is-done", "claude", [prompt, stop([task("monitor", command="CANARY-TASK command")]), idle]),
        ("monitor-and-shell", "claude", [prompt, stop([task("monitor"), shell])]),
        ("one-of-two-ended", "claude", [prompt, stop([shell, agent]), prompt, stop([agent]), prompt, stop([])]),
        ("not-running-status", "claude", [prompt, stop([task("shell", "completed"), task("subagent", "Running")])]),
        ("unknown-types", "claude", [prompt, stop([task("teammate"), task("Shell"), task("")])]),
        ("member-absent", "claude", [prompt, no_member]),
        ("member-not-an-array", "claude", [prompt, stop({"type": "shell", "status": "running"}), prompt, stop("shell"), prompt, stop(None)]),
        ("malformed-entries", "claude", [prompt, stop([None, "shell", 1, {"type": ["shell"], "status": "running"}, {"type": "shell"}])]),
        ("malformed-entry-before-valid", "claude", [prompt, stop([None, {"type": 1}, shell])]),
        ("malformed-json", "claude", [prompt, ("done", '{"background_tasks":[{"type":"shell","status":"running"}')]),
        ("other-harness", "codex", [prompt, stop([shell]), idle]),
        ("new-session-clears", "claude", [prompt, stop([shell]), ("idle", {"hook_event_name": "SessionStart"}), idle]),
        ("failure-clears", "claude", [prompt, stop([shell]), ("error", {"hook_event_name": "StopFailure", "background_tasks": [shell]}), idle]),
    ]
    out = []
    for id_, harness, steps in rows:
        pane, done = {"state": "unknown", "background": False}, []
        for state, doc in steps:
            stdin = doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False)
            pane, stored = R.hook_signal(pane, state, harness, stdin)
            done.append({"state": state, "stdin": stdin, "expected": dict(pane, stored=stored)})
        out.append({"id": id_, "harness": harness, "steps": done})
    return out


def write_all(R):
    # ---- plans
    P = "/workspace"
    cases = []

    def add(id_, defn, layout=None):
        args = {"layout": layout} if layout else {}
        cases.append({"id": id_, "definition": defn, "projectRoot": P, "args": args, "expected": R.plan_for(defn, P, layout)})
    for lay in R.LAYOUTS:
        ws = {"tmux": {"layout": lay}}
        add("%s-none" % lay, definition(workspace=ws, name="demo"))
        add("%s-one" % lay, definition(["claude"], True, workspace=ws, name="demo"))
        add("%s-three" % lay, definition(["claude", "codex", "gemini"], True, workspace=ws, name="demo"))
        add("%s-three-nolazygit" % lay, definition(["claude", "codex", "gemini"], False, workspace=ws, name="demo"))
    add("default-layout-is-dev", definition(["claude"], name="demo"))
    add("workspace-layout-key", definition(["claude"], workspace={"layout": "focus"}, name="demo"))
    add("tmux-layout-wins", definition(["claude"], workspace={"layout": "focus", "tmux": {"layout": "cowork"}}, name="demo"))
    add("invocation-override", definition(["claude", "codex"], workspace={"tmux": {"layout": "dev"}}, name="demo"), "ai")
    add("order-and-disabled", definition(["claude", "codex", "pi"], order=["pi", "claude"], launch={"codex": {"enabled": False}}, name="demo"), "focus")
    add("requested-not-installed", definition(["claude"], order=["claude", "aider"], installed=["claude"], name="demo"), "ai")
    add("continue-binary-name", definition(["continue", "claude"], order=["continue", "claude"], name="demo"), "focus")
    add("session-name-sanitized", definition(["claude"], workspace={"tmux": {"session_name": "my.project:x y"}}, name="demo"))
    add("session-name-from-definition", definition(["claude"], name="Demo App.v2"))
    add("session-name-fallback-root", definition(["claude"]))
    R.write("fixtures/plan/cases.json", cases)

    # ---- status layout
    scases = []

    def sadd(id_, ws, processkit=False):
        scases.append({"id": id_, "workspace": ws, "processkit": processkit, "expected": R.status_layout(ws, processkit)})
    sadd("defaults", {})
    sadd("defaults-processkit", {}, True)
    sadd("aibox-off", {"tmux": {"status": {"elements": {"aibox": False}}}})
    sadd("one-metric-off", {"tmux": {"status": {"elements": {"aibox-metrics": {"proc": False, "ai": False}}}}}, True)
    sadd("system-off-git-off", {"tmux": {"status": {"elements": {"cpu": False, "gpu": False, "forge": False, "git": False, "github": True}}}})
    sadd("network-segments-opt-in", {"tmux": {"status": {"elements": {"weather": True, "external-ip": True, "ping": True}}}})
    sadd("providers-enabled", {"tmux": {"status": {"model_providers": {"enabled": True, "providers": [{"provider": "zai"}, {"provider": "anthropic"}, {"provider": "openai"}]}}}})
    sadd("providers-disabled-explicit-line", {"tmux": {"status": {"model_providers": {"enabled": False, "providers": [{"provider": "openai"}]}, "layout": {"line1-right": ["modelstatus_openai", "datetime"]}}}})
    sadd("explicit-lines", {"tmux": {"status": {"layout": {"line1-left": ["windows", "session"], "line1-right": ["datetime"], "line2-left": [], "line2-right": ["cpu", "memory"]}}}})
    R.write("fixtures/status/layout-cases.json", scases)

    # ---- effective options
    ocases = []

    def oadd(id_, ws, session="demo", project="demo", processkit=False):
        ocases.append({"id": id_, "workspace": ws, "project": project, "session": session, "processkit": processkit,
                       "expected": R.effective_options(ws, project, session, processkit)})
    oadd("defaults", {})
    oadd("plain", {"tmux": {"status": {"mode": "plain"}}})
    oadd("disabled", {"tmux": {"status": {"mode": "disabled", "refresh": {"interval-seconds": 20}}}})
    oadd("prefix-and-refresh", {"tmux": {"prefix": "C-a", "status": {"refresh": {"interval-seconds": 5, "aibox-metrics-cache-ttl-seconds": 9, "netspeed-cache-ttl-seconds": 3}}}})
    oadd("separators", {"tmux": {"status": {"separators": {"style": "slant", "edge-style": "none", "elements-spacing": "windows"}}}})
    oadd("title-custom", {"tmux": {"title": {"format": "[{session}] {state_symbol}{window}#{directory}", "max-length": 40, "done-ttl-seconds": 0, "directory-style": "abbreviated", "states": {"working": "W ", "idle": "- "}}}})
    oadd("title-off", {"tmux": {"title": {"enabled": False}}})
    oadd("notifications-on", {"tmux": {"title": {"enabled": False}, "notifications": {"enabled": True, "protocol": "bell", "states": ["question", "done"], "include-message": False}}})
    oadd("forge-hosts", {"tmux": {"status": {"forge": {"github-hosts": ["github.com", "ghe.example.org"]}, "refresh": {"github-cache-ttl-seconds": 60}}}})
    oadd("labels", {"tmux": {"status": {"labels": {"aibox-log": "L", "kubernetes": "K8S", "cloud-aws": "AWS", "netspeed-download": "DN", "netspeed-upload": "UP", "uptime": "UP"}}}})
    oadd("providers", {"tmux": {"status": {"model_providers": {"enabled": True, "cache-ttl-seconds": 120, "timeout-seconds": 5, "show-glyph-when-ok": True,
         "providers": [{"provider": "openai", "overall-components": ["API"], "agent-binaries": ["codex"], "show-agent-count": True}, {"provider": "xai"}]}}}})
    oadd("providers-all-leaves", {"tmux": {"status": {"model_providers": {"enabled": True, "admin-usage-enabled": True, "providers": [{"provider": "anthropic", "label": "ANT", "checks": ["overall", "models"], "status-url": "https://status.example.org/api/v2/summary.json", "overall-components": ["API"], "model-components": ["Models"], "harness-components": ["Console"], "agent-binaries": ["claude"], "show-agent-count": False, "show-quota": True, "quota-window": "requests", "quota-api-key-env": "ANT_QUOTA_KEY", "show-admin-usage": True, "admin-api-key-env": "ANT_ADMIN_KEY"}]}}}})
    oadd("refresh-ttls", {"tmux": {"status": {"refresh": {"kubernetes-cache-ttl-seconds": 7, "cloud-cache-ttl-seconds": 8}, "elements": {"git": True, "github": True}}}})
    oadd("network-segments-opt-in", {"tmux": {"status": {"elements": {"weather": True, "external-ip": True, "ping": True}}}})
    R.write("fixtures/render/option-cases.json", ocases)

    # ---- title
    base_v = {"state_symbol": "● ", "state": "working", "project": "demo", "session": "demo", "window": "work", "window_index": "1",
              "pane": "1", "directory_path": "/home/aibox/src/app", "repository": "app", "branch": "main", "harness": "claude",
              "agent": "opus", "task": "fix bug", "message": "need input", "elapsed": "5s"}
    tcases = []

    def tadd(id_, fmt, v=None, ds="basename", ml=60):
        vals = dict(base_v)
        vals.update(v or {})
        tcases.append({"id": id_, "format": fmt, "directoryStyle": ds, "maxLength": ml, "values": vals,
                       "expression": R.title_expression(fmt, ds, ml), "expected": R.title_preview(fmt, ds, ml, vals)})
    tadd("default", "{state_symbol}{repository}{agent_suffix}")
    tadd("default-no-agent", "{state_symbol}{repository}{agent_suffix}", {"harness": "", "agent": ""})
    tadd("default-harness-only", "{state_symbol}{repository}{agent_suffix}", {"agent": ""})
    tadd("idle-empty-symbol", "{state_symbol}{repository}{agent_suffix}", {"state": "idle", "state_symbol": ""})
    tadd("unknown-symbol", "{state_symbol}{repository}{agent_suffix}", {"state": "unknown", "state_symbol": "? ", "agent": ""})
    tadd("project-session", "{project}/{session}:{window_index}.{window} {state}")
    tadd("directory-basename", "{directory}", ds="basename")
    tadd("directory-abbreviated", "{directory}", ds="abbreviated")
    tadd("directory-full", "{directory}", ds="full")
    tadd("directory-path", "{directory_path}")
    tadd("branch-elapsed", "{branch} {elapsed}")
    tadd("task-message", "{task}: {message}")
    tadd("literal-hash", "# {project} #", ml=60)
    tadd("truncated", "{state_symbol}{repository}{agent_suffix}", {"repository": "a-very-long-repository-name-that-exceeds-the-limit-by-far"}, ml=24)
    tadd("empty-optional", "{repository}{branch}", {"repository": "", "branch": ""})
    R.write("fixtures/title/cases.json", tcases)
    R.write("fixtures/title/invalid-formats.json", [
        {"format": "", "reason": "empty"}, {"format": "   ", "reason": "empty"}, {"format": "{unknown}", "reason": "unknown placeholder"},
        {"format": "{project", "reason": "unterminated placeholder"}, {"format": "project}", "reason": "closing brace without placeholder"},
        {"format": "{{project}}", "reason": "nested opening brace"}, {"format": "a\u001b[31m{state}", "reason": "control character in literal"},
        {"format": "a\u009bb{state}", "reason": "C1 control character in literal"}, {"format": "{project}\nx", "reason": "line break in literal"}])
    R.write("fixtures/title/invalid-values.json", [
        {"field": "max-length", "value": 0}, {"field": "max-length", "value": 241}, {"field": "message-max-length", "value": 0},
        {"field": "message-max-length", "value": 257}, {"field": "done-ttl-seconds", "value": 86401},
        {"field": "directory-style", "value": "short"}, {"field": "repository-style", "value": "abbreviated"},
        {"field": "agent-style", "value": "abbreviated"}, {"field": "states.working", "value": "a\nb"},
        {"field": "notifications.protocol", "value": "osc-777"}, {"field": "notifications.states", "value": ["question", "question"]},
        {"field": "notifications.states", "value": ["waiting"]}])

    # ---- attention
    cfg = {"done-ttl-seconds": 10, "message-max-length": 32, "agent-style": "basename",
           "states": {"working": "● ", "question": "❓ ", "done": "✓ ", "error": "! ", "idle": ""},
           "notifications": {"enabled": True, "protocol": "osc-9", "states": ["question", "error"], "include-message": True}}
    acases = []

    def aadd(id_, integration, panes, steps, c=None):
        case = {"id": id_, "integration": integration, "config": c or cfg, "panes": panes, "steps": steps}
        case["expected"] = R.simulate(case)
        acases.append(case)

    def sig(at, pane, state, **kw):
        s = {"state": state}
        s.update(kw)
        return {"at": at, "pane": pane, "signal": s}
    aadd("claude-turn", "native", ["%1"], [
        sig(0, "%1", "unknown", harness="claude"), sig(1, "%1", "idle", harness="claude", agent="opus-4"),
        sig(5, "%1", "working", harness="claude", agent="opus-4"),
        sig(20, "%1", "question", harness="claude", agent="opus-4", message="Allow Bash?"),
        sig(30, "%1", "working", harness="claude", agent="opus-4"), sig(60, "%1", "done", harness="claude", agent="opus-4"),
        {"at": 69, "tick": True}, {"at": 70, "tick": True}])
    aadd("codex-question-cleared-by-reply", "native", ["%1"], [
        sig(0, "%1", "idle", harness="codex"), sig(2, "%1", "working", harness="codex"),
        sig(9, "%1", "question", harness="codex", message="Pick one"), sig(15, "%1", "working", harness="codex"),
        sig(40, "%1", "done", harness="codex")])
    aadd("gemini-after-agent-question-mark", "native", ["%1"], [
        sig(0, "%1", "working", harness="gemini"), sig(8, "%1", "question", harness="gemini", message="Proceed?"),
        sig(12, "%1", "working", harness="gemini"), sig(20, "%1", "done", harness="gemini")])
    aadd("priority-across-panes", "native", ["%1", "%2", "%3"], [
        sig(0, "%1", "working", harness="claude"), sig(1, "%2", "question", harness="codex", message="Allow?"),
        sig(2, "%3", "error", harness="gemini"), sig(3, "%3", "idle", harness="gemini"),
        sig(4, "%2", "working", harness="codex"), sig(5, "%1", "done", harness="claude")])
    aadd("codex-partial-no-stop", "partial", ["%1"], [
        sig(0, "%1", "unknown", harness="codex"), sig(1, "%1", "idle", harness="codex"),
        sig(2, "%1", "working", harness="codex"), sig(30, "%1", "working", harness="codex"), {"at": 600, "tick": True}])
    aadd("manual-no-fake-idle", "manual", ["%1"], [
        sig(0, "%1", "unknown", harness="aider"), sig(30, "%1", "error", harness="aider"), sig(31, "%1", "idle", harness="aider")])
    aadd("unknown-outranks-idle", "manual", ["%1", "%2"], [
        sig(0, "%1", "idle", harness="claude"), sig(1, "%2", "unknown", harness="aider")])
    aadd("done-ttl-zero-never-expires", "native", ["%1"], [sig(0, "%1", "done", harness="claude"), {"at": 100000, "tick": True}],
         dict(cfg, **{"done-ttl-seconds": 0}))
    aadd("bounds-and-sanitizing", "native", ["%1"], [
        sig(0, "%1", "question", harness="cl\u001b]0;x\u0007aude", agent="op" + "u" * 300, effort="high\u0000",
            task="t" * 300, message="m\u001b[31m" + "x" * 80)],
         dict(cfg, **{"agent-style": "full"}))
    aadd("notifications-transition-only", "native", ["%1"], [
        sig(0, "%1", "working", harness="claude"), sig(1, "%1", "question", harness="claude", message="Allow?"),
        sig(2, "%1", "question", harness="claude", message="Allow again?"), sig(3, "%1", "working", harness="claude"),
        sig(4, "%1", "error", harness="claude", message="boom")])
    aadd("notifications-bell-no-message", "native", ["%1"], [
        sig(0, "%1", "question", harness="claude", message="secret?")],
         dict(cfg, notifications={"enabled": True, "protocol": "bell", "states": ["question"], "include-message": False}))
    aadd("notifications-disabled", "native", ["%1"], [sig(0, "%1", "error", harness="claude")],
         dict(cfg, notifications={"enabled": False, "protocol": "osc-9", "states": ["error"], "include-message": True}))
    aadd("clear-resets-to-idle", "native", ["%1"], [
        sig(0, "%1", "question", harness="claude", message="Allow?", task="t"), sig(1, "%1", "clear", harness="claude")])
    R.write("fixtures/attention/cases.json", acases)
    if R.BACKGROUND_WORK:  # terminal-workspace@v3
        R.write("fixtures/attention/hook-input-cases.json", hook_input_cases(R))

    # ---- keymap goldens
    R.write("fixtures/keymap/default.json", keymap())
    R.write("fixtures/keymap/plugin-owned.json", {
        "note": "Bindings created by the vendored plugins when the managed tmux.conf runs them; aibox writes none of them. Compared in J-TW-13 by list-keys, never by text. C-j is deliberately not bound; the down key is C-Down through the plugin option.",
        "plugins": [
            {"plugin": "vim-tmux-navigator", "bindings": [["root", "C-h"], ["root", "C-Down"], ["root", "C-k"], ["root", "C-l"], ["root", "C-\\"]]},
            {"plugin": "tmux-yank", "bindings": [["copy-mode-vi", "y"], ["copy-mode-vi", "Y"], ["prefix", "y"], ["prefix", "Y"]]},
            {"plugin": "tmux-sensible", "bindings": [["prefix", "C-p"], ["prefix", "C-n"]],
             "collides": [["prefix", "R"], ["prefix", "g"]], "status": "unverified", "check": "at the pinned commit of tmux-sensible read its bindings and record every key; the colliding keys R (source-file) and the prefix letter (last-window, only where the prefix is not C-b) are bound by the plugin when unbound, and the managed tmux.conf loads the plugins before the aibox bindings so that the aibox binding stays (TW-071)"}],
        "loadOrder": "plugins first, aibox bindings last"})
    R.write("fixtures/keymap/variants.json", [
        {"id": "prefix-c-a", "workspace": {"tmux": {"prefix": "C-a"}}, "bindings": keymap(prefix="C-a")},
        {"id": "layout-table-key-m", "workspace": {"tmux": {"layout_switch": {"style": "table", "prefix-key": "M"}}}, "bindings": keymap(style="table", key="M")},
        {"id": "layout-switch-disabled", "workspace": {"tmux": {"layout_switch": {"enabled": False}}}, "bindings": keymap(enabled=False)},
        {"id": "layout-confirm-off", "workspace": {"tmux": {"layout_switch": {"confirm": False}}}, "bindings": keymap(confirm=False)}])

    # ---- scenarios named by the parity cases of operator-interface@v2 (prefix tw:)
    sess = json.load(open(R.DEFAULT_BINDINGS.parents[1] / "results/read-logs-session.json"))
    R.write("fixtures/scenarios/refresh-workspace.json", {
        "id": "tw-refresh-workspace", "journeys": ["J-TW-16", "J-TW-20", "J-OI-37"], "kind": "refresh",
        "description": "A temporary home and a copy of examples/customized, a fake tmux with no server, the marker root seam holding a feature.json at the running version; the first refresh saves one record in the local store; the second uses a stale expectedInputDigest",
        "steps": [{"id": "first", "run": "refresh --scope tmux", "result": "fixtures/results/refresh-succeeded.json"},
                  {"id": "stale", "run": "refresh --scope tmux --expected-input-digest <STALE>", "result": "fixtures/results/refresh-input-changed.json"}],
        "records": "the step first saves the record that <PRIOR_ID> names; the local inspect_operation reads it (fixtures/results/inspect-operation-succeeded.json)"})
    R.write("fixtures/scenarios/session-log.json", {
        "id": "tw-session-log", "journeys": ["J-TW-21", "J-OI-37"], "kind": "session-log",
        "description": "session.log below the state directory of the temporary home holds these lines, oldest first; logging.level off",
        "lines": [e["text"] for e in sess["data"]["entries"]], "result": "fixtures/results/read-logs-session.json"})

    # ---- delivery pins (draft; values that cannot be verified offline stay unverified with a check step)
    GIT = "at the Feature build: git ls-remote the repository, choose the tag, record its 40-character commit, fetch the archive of that commit twice, compare the SHA-256 values and record them; set status verified"
    REL = "at the Feature build: download the release archive for amd64 and arm64, compare each SHA-256 with the checksum the producer publishes, record both; set status verified"
    def pin(name, kind, source, check, **kw):
        d = {"name": name, "kind": kind, "source": source, "version": None, "status": "unverified", "check": check}
        d.update(kw)
        return d
    pins = {"schemaVersion": "aibox.terminal-pins/v1", "items": [
        pin("tmux", "debian-package", "package tmux of the base snapshot (tool-catalog TOOL-024)", "apt-cache policy tmux in the image built from the starter snapshot; record the candidate version (3.5a-3 was seen in Debian 13.7); set status verified", version="3.5a-3"),
        pin("yazi", "release-archive", "producer release archive, linux amd64 and arm64: confirm the repository and the asset name", REL, sha256={"amd64": None, "arm64": None}),
        pin("lnav", "release-archive", "producer release archive, linux amd64 and arm64: confirm the repository and the asset name", REL, sha256={"amd64": None, "arm64": None}),
        pin("powerkit", "git-archive", "archive of a pinned commit of the producer repository: confirm the repository", GIT, commit=None, sha256={"any": None}),
        pin("vim-tmux-navigator", "git-archive", "archive of a pinned commit of the producer repository: confirm the repository", GIT, commit=None, sha256={"any": None}),
        pin("tmux-sensible", "git-archive", "archive of a pinned commit of the producer repository: confirm the repository", GIT, commit=None, sha256={"any": None}),
        pin("tmux-yank", "git-archive", "archive of a pinned commit of the producer repository: confirm the repository", GIT, commit=None, sha256={"any": None})]}
    R.write("fixtures/delivery/pins.draft.json", pins)
    bad = json.loads(json.dumps(pins)); bad["items"][3]["status"] = "verified"
    R.write("fixtures/delivery/invalid/pins-verified-with-null.json", bad)
    bad2 = json.loads(json.dumps(pins)); bad2["items"][0]["sha256"] = {"amd64": "abc"}
    R.write("fixtures/delivery/invalid/pins-short-sha256.json", bad2)

    # ---- retention
    files = [
        {"name": "a1.json", "kind": "record", "state": "succeeded", "ageDays": 29}, {"name": "a2.json", "kind": "record", "state": "succeeded", "ageDays": 30},
        {"name": "a3.json", "kind": "record", "state": "failed", "ageDays": 400}, {"name": "a4.json", "kind": "record", "state": "partial", "ageDays": 400},
        {"name": "a5.json", "kind": "record", "state": "executing", "ageDays": 400}, {"name": "a6.json", "kind": "record", "state": "validated", "ageDays": 400},
        {"name": "a7.json", "kind": "record", "state": "no_change", "ageDays": 31}, {"name": "t1.json", "kind": "tombstone", "state": "tombstone", "ageDays": 179},
        {"name": "t2.json", "kind": "tombstone", "state": "tombstone", "ageDays": 180}, {"name": "a8.json", "kind": "record", "state": "refused", "ageDays": 30},
        {"name": "notes.txt", "kind": "stray", "state": "none", "ageDays": 900}]
    many = [{"name": "r%03d.json" % i, "kind": "record", "state": "succeeded", "ageDays": 30 + i} for i in range(1, 106)]
    many.append({"name": "notes.txt", "kind": "stray", "state": "none", "ageDays": 999})
    many.append({"name": "old-t.json", "kind": "tombstone", "state": "tombstone", "ageDays": 500})
    R.write("fixtures/store/retention-case.json", {"cap": 100, "cases": [
        dict({"id": "mixed", "files": files}, **R.retention(files)),
        dict({"id": "cap-oldest-first", "note": "105 eligible records and one eligible tombstone: the 100 oldest by age are deleted (the tombstone is the oldest of all); each deleted record gets a tombstone that does not count toward the cap", "files": many}, **R.retention(many))]})
    # ---- reload reset
    dflt = json.load(open(R.DEFAULT_BINDINGS))["lines"]
    prev_opts = next(o for o in ocases if o["id"] == "defaults")["expected"]
    next_opts = next(o for o in ocases if o["id"] == "title-off")["expected"]
    pb = keymap()
    nb = keymap(enabled=False)
    R.write("fixtures/render/reload-cases.json", [{
        "id": "a-to-b-chooser-and-title-off",
        "note": "A is the default generation, B turns the layout chooser and the title off; the commands run in this order before source-file of B; the bytes of the generations do not depend on A",
        "previousBindings": [[b["table"], b["key"]] for b in pb], "previousOptions": sorted(prev_opts),
        "nextBindings": [[b["table"], b["key"]] for b in nb], "nextOptions": sorted(next_opts),
        "expectedCommands": R.reload_commands(pb, prev_opts, dflt)}])
