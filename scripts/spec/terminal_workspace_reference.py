"""Reference model of terminal-workspace@v1 (V1-11).

It computes, from the rules of the specification, the values that the goldens of
docs/specs/terminal-workspace/v1/fixtures hold: session plans, resolved status layouts,
effective tmux options, the title preview, the attention aggregate, the keymap and the
retention decision of the local record store. It is not the product (Go); it is the
evidence that the goldens follow the stated rules, and `terminal_workspace_checks.py`
compares the goldens with it. Standard library only.

Run `python3 terminal_workspace_reference.py --write` to regenerate the generated
goldens (plan cases, status layout cases, option cases, title cases, attention cases).
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

NARROW_CONDITIONALS = False
BACKGROUND_WORK = False  # terminal-workspace@v3 TW-300, TW-301
ROOT = Path(__file__).resolve().parents[2] / "docs/specs/terminal-workspace/v1"
DEFAULT_BINDINGS = Path(__file__).resolve().parents[2] / "docs/specs/terminal-workspace/v1/fixtures/render/tmux-default-bindings.json"

# harness-state@v2 catalog order and binaries (interfaces.json harnesses.identities)
CATALOG = [("claude", "claude", "container"), ("codex", "codex", "container"), ("gemini", "gemini", "container"),
           ("aider", "aider", "container"), ("continue", "cn", "container"), ("cursor", None, "host_only"),
           ("copilot", "copilot", "container"), ("opencode", "opencode", "container"), ("hermes", "hermes", "container"),
           ("tau", "tau", "container"), ("vibe", "vibe", "container"), ("pi", "pi", "container")]
BINARY = {i: b for i, b, k in CATALOG if k == "container"}
CONTAINER_ORDER = [i for i, b, k in CATALOG if k == "container"]
FEATURE_RE = re.compile(r"^(?:[a-z0-9.-]+(?::[0-9]+)?/)(?:[a-z0-9._/-]+/)?aibox-features/([a-z-]+/[a-z0-9-]+)(?:[:@].+)?$")
LAYOUTS = ["dev", "ai", "focus", "cowork"]


# ---------------------------------------------------------------- selection and plan
def features(defn):
    out = set()
    for key in (defn.get("features") or {}):
        m = FEATURE_RE.match(key)
        if m:
            out.add(m.group(1))
    return out


def harness_panes(defn):
    aib = (defn.get("customizations") or {}).get("aibox") or {}
    hs = aib.get("harnesses")
    if not isinstance(hs, dict):
        return []
    order = [h for h in hs.get("order", []) if h in BINARY]
    launch = hs.get("launch", {})

    def requested(h):
        e = launch.get(h, {}).get("enabled") if isinstance(launch.get(h), dict) else None
        return e if isinstance(e, bool) else h in hs.get("order", [])
    first = [h for h in order if requested(h)]
    rest = [h for h in CONTAINER_ORDER if h not in first and requested(h)]
    return first + rest


def sanitize_session(s):
    s = "".join("-" if c in ":." else c for c in s)
    s = "".join(c for c in s if (c.isascii() and c.isalnum()) or c in "-_")
    s = re.sub(r"-+", "-", s).strip("-")
    return s or None


def session_name(defn, project_root_name):
    tmux = workspace(defn).get("tmux", {})
    for cand in (tmux.get("session_name", ""), defn.get("name", ""), project_root_name):
        if cand and cand.strip():
            r = sanitize_session(cand)
            if r:
                return r
    return "aibox"


def workspace(defn):
    return ((defn.get("customizations") or {}).get("aibox") or {}).get("workspace") or {}


def layout_of(defn):
    ws = workspace(defn)
    return ws.get("tmux", {}).get("layout") or ws.get("layout") or "dev"


def pane(pid, role, kind, harness=None):
    p = {"id": pid, "role": role, "command": {"kind": kind}}
    if harness:
        p["harness"] = harness
        p["command"]["harness"] = harness
    return p


def split(pid, frm, placement, percent):
    return {"pane": pid, "from": frm, "placement": placement, "percent": percent}


def ai_window(harnesses):
    if not harnesses:
        return []
    panes = [pane("harness-" + h, "harness", "harness", h) for h in harnesses]
    splits = [split(panes[i]["id"], panes[i - 1]["id"], "right", None) for i in range(1, len(panes))]
    return [{"name": "ai", "panes": panes, "splits": splits, "arrange": "even-horizontal" if len(panes) > 1 else None,
             "focusPane": panes[0]["id"]}]


def lazygit_window(on):
    return [{"name": "lazygit", "panes": [pane("lazygit", "lazygit", "lazygit")], "splits": [], "arrange": None,
             "focusPane": "lazygit"}] if on else []


def shell_window():
    return [{"name": "shell", "panes": [pane("shell", "shell", "shell")], "splits": [], "arrange": None, "focusPane": "shell"}]


def build_plan(layout, harnesses, lazygit, session, workspace_dir):
    first = harnesses[0] if harnesses else None
    if layout == "ai":
        files = pane("files", "files", "files")
        second = pane("harness-" + first, "harness", "harness", first) if first else pane("shell-side", "shell", "shell")
        wins = [{"name": "work", "panes": [files, second], "splits": [split(second["id"], "files", "right", 50)],
                 "arrange": None, "focusPane": "files"}]
        wins += ai_window(harnesses[1:]) + lazygit_window(lazygit) + shell_window()
        focus = "work"
    elif layout == "dev":
        files = pane("files", "files", "files")
        side = pane("shell-side", "shell", "shell")
        below = pane("harness-" + first, "harness", "harness", first) if first else pane("shell-below", "shell", "shell")
        wins = [{"name": "work", "panes": [files, side, below],
                 "splits": [split("shell-side", "files", "right", 50), split(below["id"], "files", "below", 50)],
                 "arrange": None, "focusPane": "files"}]
        wins += lazygit_window(lazygit) + ai_window(harnesses[1:]) + shell_window()
        focus = "work"
    elif layout == "focus":
        wins = [{"name": "files", "panes": [pane("files", "files", "files")], "splits": [], "arrange": None, "focusPane": "files"}]
        for h in harnesses:
            wins.append({"name": BINARY[h], "panes": [pane("harness-" + h, "harness", "harness", h)], "splits": [],
                         "arrange": None, "focusPane": "harness-" + h})
        wins += lazygit_window(lazygit) + shell_window()
        focus = "files"
    elif layout == "cowork":
        files = pane("files", "files", "files")
        side = pane("shell-side", "shell", "shell")
        wins = [{"name": "work", "panes": [files, side], "splits": [split("shell-side", "files", "right", 50)],
                 "arrange": None, "focusPane": "files"}]
        wins += ai_window(harnesses) + lazygit_window(lazygit)
        focus = "work"
    else:
        raise ValueError(layout)
    for i, w in enumerate(wins, 1):
        w["index"] = i
        w = w
    return {"schemaVersion": "aibox.session-plan/v1", "session": session, "layout": layout, "workspaceDir": workspace_dir,
            "windows": [{"index": w["index"], "name": w["name"], "panes": w["panes"], "splits": w["splits"],
                         "arrange": w["arrange"], "focusPane": w["focusPane"]} for w in wins], "focusWindow": focus}


def plan_for(defn, project_root, layout_override=None):
    layout = layout_override or layout_of(defn)
    return build_plan(layout, harness_panes(defn), "git-ui/lazygit" in features(defn),
                      session_name(defn, Path(project_root).name), project_root)


# ---------------------------------------------------------------- status layout
STATUS_DEFAULT_ELEMENTS = dict(hostname=True, **{"external-ip": False}, ssh=True, uptime=True, weather=False, datetime=True,
                               forge=True, git=True, github=False, kubernetes=True, terraform=True, cloud=True,
                               cloudstatus=False, cpu=True, loadavg=True, mem=True, swap=True, disk=True, gpu=True,
                               netspeed=True, ping=False, aibox=True)
METRIC_ORDER = [("log", "aibox_log"), ("oom", "aibox_oom"), ("proc", "aibox_proc"), ("ai", "aibox_ai"),
                ("mcp", "aibox_mcp"), ("mig", "aibox_mig")]
LINE1_RIGHT_TAIL = [("weather", "weather"), ("uptime", "uptime"), ("datetime", "datetime")]
LINE2_LEFT = [("forge", "forge"), ("git", "git"), ("github", "github"), ("kubernetes", "kubernetes"),
              ("terraform", "terraform"), ("cloud", "cloud"), ("cloudstatus", "cloudstatus")]
LINE2_RIGHT = [("hostname", "hostname"), ("external-ip", "externalip"), ("ssh", "ssh"), ("netspeed", "netspeed"),
               ("ping", "ping"), ("cpu", "cpu"), ("loadavg", "loadavg"), ("mem", "memory"), ("swap", "swap"),
               ("disk", "disk"), ("gpu", "gpu")]
PROVIDER_ORDER = ["openai", "anthropic", "google", "mistral", "deepseek", "cohere", "xai", "alibaba", "aws", "meta",
                  "microsoft", "minimax", "moonshot", "nvidia", "xiaomi", "zai"]
POWERKIT_PLUGINS = [p for _, p in METRIC_ORDER] + ["weather", "uptime", "datetime", "forge", "git", "github", "kubernetes",
                                                   "terraform", "cloud", "cloudstatus", "hostname", "externalip", "ssh",
                                                   "netspeed", "ping", "cpu", "loadavg", "memory", "swap", "disk", "gpu"]


def status_layout(ws, processkit=False):
    st = ws.get("tmux", {}).get("status", {})
    el = dict(STATUS_DEFAULT_ELEMENTS)
    el.update({k: v for k, v in st.get("elements", {}).items() if k != "aibox-metrics"})
    met = {k: True for k, _ in METRIC_ORDER}
    met.update(st.get("elements", {}).get("aibox-metrics", {}))
    lay = st.get("layout", {})
    mp = st.get("model_providers", {})
    l2l = lay.get("line2-left") if "line2-left" in lay else [p for k, p in LINE2_LEFT if el[k]]
    l2r = lay.get("line2-right") if "line2-right" in lay else [p for k, p in LINE2_RIGHT if el[k]]
    if "line1-right" in lay:
        l1r = lay["line1-right"]
    else:
        l1r = []
        if el["aibox"]:
            for k, p in METRIC_ORDER:
                on = met[k] and (processkit if k in ("mcp", "mig") else True)
                if on:
                    l1r.append(p)
        if mp.get("enabled", False):
            configured = {p["provider"] for p in mp.get("providers", [])}
            l1r += ["modelstatus_" + p for p in PROVIDER_ORDER if p in configured]
        l1r += [p for k, p in LINE1_RIGHT_TAIL if el[k]]
    l1l = lay.get("line1-left") if "line1-left" in lay else ["session", "windows"]
    return {"line1-left": l1l, "line1-right": l1r, "line2-left": l2l, "line2-right": l2r}


DEFAULT_STATUS_URL = {"openai": "https://status.openai.com/api/v2/summary.json", "anthropic": "https://status.claude.com/api/v2/summary.json",
                      "google": "https://status.cloud.google.com/incidents.json", "mistral": "https://status.mistral.ai/api/v2/summary.json",
                      "deepseek": "https://status.deepseek.com/api/v2/summary.json", "cohere": "https://status.cohere.com/api/v2/summary.json"}


# ---------------------------------------------------------------- effective tmux options
DEFAULTS = {
    "prefix": "C-g", "status_mode": "extended", "interval": 15, "metrics_ttl": 30,
    "title": {"enabled": True, "format": "{state_symbol}{repository}{agent_suffix}", "max-length": 60,
              "done-ttl-seconds": 10, "message-max-length": 32, "directory-style": "basename",
              "repository-style": "basename", "agent-style": "basename",
              "states": {"working": "● ", "question": "❓ ", "done": "✓ ", "error": "! ", "idle": ""}},
    "notifications": {"enabled": False, "protocol": "osc-9", "states": ["question", "error"], "include-message": True},
}
UPDATE_ENV = ("TERM_PROGRAM TERM_PROGRAM_VERSION KITTY_WINDOW_ID KITTY_PUBLIC_KEY WEZTERM_PANE WEZTERM_EXECUTABLE "
              "WEZTERM_CONFIG_FILE ITERM_SESSION_ID ITERM_PROFILE GHOSTTY_RESOURCES_DIR ALACRITTY_LOG ALACRITTY_SOCKET "
              "KONSOLE_VERSION KONSOLE_DBUS_SERVICE VTE_VERSION WT_SESSION WT_PROFILE_ID FOOT_VERSION HYPER_VERSION "
              "XTERM_VERSION VSCODE_INJECTION")
TITLE_PLACEHOLDERS = ["state_symbol", "state", "project", "session", "window", "window_index", "pane", "directory",
                      "directory_path", "repository", "branch", "harness", "agent", "agent_suffix", "task", "message",
                      "elapsed"]


def title_expression(fmt, directory_style, max_length):
    out = ""
    rest = fmt
    while "{" in rest:
        i = rest.index("{")
        out += rest[:i].replace("\\", "\\\\").replace('"', '\\"').replace("#", "##")
        j = rest.index("}", i)
        out += placeholder_expr(rest[i + 1:j], directory_style)
        rest = rest[j + 1:]
    out += rest.replace("\\", "\\\\").replace('"', '\\"').replace("#", "##")
    return "#{=%d:%s}" % (max_length, out)


def placeholder_expr(p, directory_style):
    simple = {"state_symbol": "#{@aibox_attention_symbol}", "state": "#{@aibox_attention_state}",
              "project": "#{@aibox_title_project}", "session": "#S", "window": "#W", "window_index": "#I", "pane": "#P",
              "directory_path": "#{pane_current_path}", "repository": "#{@aibox_attention_repository}",
              "branch": "#{@aibox_attention_branch}", "harness": "#{@aibox_attention_harness}",
              "agent": "#{@aibox_attention_agent}", "task": "#{@aibox_attention_task}",
              "message": "#{@aibox_attention_message}", "elapsed": "#{@aibox_attention_elapsed}",
              "agent_suffix": "#{?#{@aibox_attention_harness}, — #{?#{@aibox_attention_agent},#{@aibox_attention_agent}@,}#{@aibox_attention_harness},}"}
    if p == "directory":
        return {"full": "#{pane_current_path}", "abbreviated": "#{s|^/home/[^/]*/|~/|:pane_current_path}"}.get(directory_style, "#{b:pane_current_path}")
    return simple[p]


def effective_options(ws, project, session, processkit=False):
    """The effective tmux options after sequential evaluation of the managed tmux.conf (palette absent)."""
    tmux = ws.get("tmux", {})
    st = tmux.get("status", {})
    mode = st.get("mode", "extended")
    interval = st.get("refresh", {}).get("interval-seconds", 15)
    title = json.loads(json.dumps(DEFAULTS["title"]))
    t_in = tmux.get("title", {})
    for k, v in t_in.items():
        if k == "states":
            title["states"].update(v)
        else:
            title[k] = v
    notif = dict(DEFAULTS["notifications"])
    notif.update(tmux.get("notifications", {}))
    o = {}
    o.update({"default-shell": "/bin/bash", "default-command": "/bin/bash", "base-index": "1", "pane-base-index": "1",
              "renumber-windows": "on", "mouse": "on", "history-limit": "50000", "escape-time": "10", "focus-events": "on",
              "xterm-keys": "on", "extended-keys": "on", "allow-passthrough": "on", "set-clipboard": "external",
              "mode-keys": "vi", "default-terminal": "tmux-256color",
              "terminal-features": ",*:extkeys,wezterm:RGB,clipboard,xterm-256color:RGB,clipboard,tmux-256color:RGB",
              "terminal-overrides": ",xterm-256color:Tc,tmux-256color:Tc", "update-environment": None})
    o["status-interval"] = str(60 if mode == "disabled" else interval)
    o["prefix"] = tmux.get("prefix", DEFAULTS["prefix"])
    o["status"] = {"extended": "2", "plain": "on", "disabled": "off"}[mode]
    o["status-left"] = " #S #{W:#I:#W#{@aibox_attention_symbol} ,#[reverse]#I:#W#{@aibox_attention_symbol}#[noreverse] }"
    o["status-left-length"] = "80"
    o["status-right"] = "#(aibox-status --once 2>/dev/null || true) %H:%M" if mode == "extended" else "%H:%M"
    o["set-titles"] = "on" if title["enabled"] else "off"
    o["set-titles-string"] = title_expression(title["format"], title["directory-style"], title["max-length"]) if title["enabled"] else ""
    o["@aibox_title_project"] = project
    o["@aibox_title_message_max_length"] = str(title["message-max-length"])
    o["@aibox_title_repository_style"] = title["repository-style"]
    o["@aibox_title_agent_style"] = title["agent-style"]
    o["@aibox_done_ttl_seconds"] = str(title["done-ttl-seconds"])
    o["@aibox_notifications_enabled"] = "1" if notif["enabled"] else "0"
    o["@aibox_notifications_protocol"] = notif["protocol"]
    o["@aibox_notifications_include_message"] = "1" if notif["include-message"] else "0"
    o["@aibox_notification_states"] = ",".join(notif["states"])
    for s in ("working", "question", "done", "error", "idle"):
        o["@aibox_title_state_" + s] = title["states"][s]
    o["@aibox_title_state_unknown"] = "? "
    if title["enabled"] or notif["enabled"]:
        o["pane-died[90]"] = 'run-shell -b "aibox-agent-signal refresh --window \\"#{window_id}\\""'
    o["update-environment"] = UPDATE_ENV
    if mode == "extended":
        lay = status_layout(ws, processkit)
        sep = st.get("separators", {})
        ref = st.get("refresh", {})
        plugins = lay["line1-right"] + lay["line2-left"] + lay["line2-right"]
        o["@powerkit_plugins"] = ",".join(plugins)
        o["@powerkit_bar_layout"] = "double"
        o["@powerkit_status_order"] = "session,plugins"
        o["@powerkit_separator_style"] = sep.get("style", "rounded")
        o["@powerkit_edge_separator_style"] = sep.get("edge-style", "rounded")
        o["@powerkit_elements_spacing"] = sep.get("elements-spacing", "both")
        o["@powerkit_status_interval"] = str(interval)
        o["@powerkit_line1_right"] = ",".join(lay["line1-right"])
        o["@powerkit_line2_left"] = ",".join(lay["line2-left"])
        o["@powerkit_line2_right"] = ",".join(lay["line2-right"])
        o["@powerkit_plugin_netspeed_speed_width"] = "7"
        mttl = str(ref.get("aibox-metrics-cache-ttl-seconds", 30))
        for _, p in METRIC_ORDER:
            if p in lay["line1-right"]:
                o["@powerkit_plugin_%s_cache_ttl" % p] = mttl
        for plugin, key, d in (("netspeed", "netspeed-cache-ttl-seconds", 10), ("kubernetes", "kubernetes-cache-ttl-seconds", 120),
                               ("cloud", "cloud-cache-ttl-seconds", 120), ("forge", "github-cache-ttl-seconds", 120),
                               ("github", "github-cache-ttl-seconds", 120)):
            if plugin in plugins:
                o["@powerkit_plugin_%s_cache_ttl" % plugin] = str(ref.get(key, d))
        o["pane-border-indicators"] = "both"
        o["status-format[0]"] = ("#[align=left]#{T:status-left}#[nolist align=right range=right]#[push-default]#(aibox-status list right %s)#[pop-default]#[norange default]"
                                 % ",".join(lay["line1-right"]))
        o["status-format[1]"] = "#[align=left]#(aibox-status list left %s)#[align=right]#(aibox-status list right %s)" % (",".join(lay["line2-left"]), ",".join(lay["line2-right"]))
        if NARROW_CONDITIONALS:  # terminal-workspace@v2 TW-093 (V1-11 SD-31): the thresholds are applied by tmux; a comma inside a branch is written #,
            o["@aibox_status_hide_right_below"] = "100"
            o["@aibox_status_single_row_below"] = "60"
            esc = lambda xs: "#,".join(xs)
            hide = "#{e|<:#{client_width},#{@aibox_status_hide_right_below}}"
            single = "#{e|<:#{client_width},#{@aibox_status_single_row_below}}"
            o["status-format[0]"] = ("#{?%s,#[align=left]#{T:status-left},#[align=left]#{T:status-left}#[nolist align=right range=right]#[push-default]#(aibox-status list right %s)#[pop-default]#[norange default]}"
                                     % (hide, esc(lay["line1-right"])))
            o["status-format[1]"] = ("#{?%s,,#[align=left]#(aibox-status list left %s)#{?%s,,#[align=right]#(aibox-status list right %s)}}"
                                     % (single, esc(lay["line2-left"]), hide, esc(lay["line2-right"])))
        labels = st.get("labels", {})
        LABEL_OPT = {"aibox-log": ("aibox_log", "label"), "aibox-oom": ("aibox_oom", "label"), "aibox-proc": ("aibox_proc", "label"),
                     "aibox-ai": ("aibox_ai", "label"), "aibox-mcp": ("aibox_mcp", "label"), "aibox-mig": ("aibox_mig", "label"),
                     "kubernetes": ("kubernetes", "icon"), "cloud": ("cloud", "icon"), "cloud-aws": ("cloud", "icon_aws"),
                     "cloud-gcp": ("cloud", "icon_gcp"), "cloud-azure": ("cloud", "icon_azure"), "cloud-multi": ("cloud", "icon_multi"),
                     "uptime": ("uptime", "icon"), "netspeed": ("netspeed", "icon"), "netspeed-download": ("netspeed", "icon_download"),
                     "netspeed-upload": ("netspeed", "icon_upload")}
        for k, v in labels.items():
            p, suffix = LABEL_OPT[k]
            o["@powerkit_plugin_%s_%s" % (p, suffix)] = v
        mp = st.get("model_providers", {})
        if mp.get("enabled", False):
            for pr in mp.get("providers", []):
                pn = "modelstatus_" + pr["provider"]
                pre = "@powerkit_plugin_%s_" % pn
                o[pre + "cache_ttl"] = str(mp.get("cache-ttl-seconds", 300))
                o[pre + "timeout"] = str(mp.get("timeout-seconds", 3))
                glyph = "true" if (mp.get("show-glyph-when-ok") or mp.get("show-ok")) else "false"
                o[pre + "show_ok"] = glyph
                o[pre + "show_glyph_when_ok"] = glyph
                o[pre + "force_render"] = "true"
                url = pr.get("status-url") or DEFAULT_STATUS_URL.get(pr["provider"])
                if url:
                    o[pre + "status_url"] = url
                if pr.get("label"):
                    o[pre + "label"] = pr["label"]
                if pr.get("checks"):
                    o[pre + "checks"] = ",".join(pr["checks"])
                for key, opt in (("overall-components", "overall_components"), ("model-components", "model_components"),
                                 ("harness-components", "harness_components"), ("agent-binaries", "agent_binaries")):
                    if pr.get(key):
                        o[pre + opt] = ",".join(pr[key])
                if "quota-window" in pr:
                    o[pre + "quota_window"] = pr["quota-window"]
                if "show-agent-count" in pr:
                    o[pre + "show_agent_count"] = "true" if pr["show-agent-count"] else "false"
        if "forge" in plugins:
            o["@powerkit_plugin_forge_github_hosts"] = " ".join(st.get("forge", {}).get("github-hosts", ["github.com"]))
    return {k: v for k, v in o.items()}


# ---------------------------------------------------------------- title preview
def clean(value, limit):
    return "".join(c for c in (value or "") if unicodedata.category(c) != "Cc")[:limit]


def agent_suffix(harness, agent):
    if not harness:
        return ""
    return " — " + (agent + "@" if agent else "") + harness


def title_preview(fmt, directory_style, max_length, v):
    """v: the values of the placeholders (strings); returns the string tmux shows as the title."""
    out = ""
    rest = fmt
    while "{" in rest:
        i = rest.index("{")
        out += rest[:i]
        j = rest.index("}", i)
        p = rest[i + 1:j]
        if p == "directory":
            path = v.get("directory_path", "")
            if directory_style == "full":
                out += path
            elif directory_style == "abbreviated":
                out += re.sub(r"^/home/[^/]*/", "~/", path)
            else:
                out += path.rstrip("/").rsplit("/", 1)[-1] if path != "/" else "/"
        elif p == "agent_suffix":
            out += agent_suffix(v.get("harness", ""), v.get("agent", ""))
        else:
            out += v.get(p, "")
        rest = rest[j + 1:]
    out += rest
    return out[:max_length]


# ---------------------------------------------------------------- attention
RANK = {"error": 5, "question": 4, "working": 3, "done": 2, "unknown": 1, "idle": 0}


def simulate(case):
    """case: {config:{done-ttl-seconds,message-max-length,agent-style,states,notifications:{...}}, panes:[ids], steps:[...]}"""
    cfg = case["config"]
    panes = {p: {"state": "", "harness": "", "agent": "", "task": "", "message": "", "updated": None} for p in case["panes"]}
    window = {"state": None}
    out = []
    notes = []
    now = 0
    for step in case["steps"]:
        now = step["at"]
        if "signal" in step:
            s = step["signal"]
            p = panes[step["pane"]]
            st = "idle" if s["state"] == "clear" else s["state"]
            if s["state"] == "clear":
                s = dict(s, message="", task="")
            p["state"] = st
            p["harness"] = clean(s.get("harness", p["harness"]), 160)
            agent = clean(s.get("agent", ""), 160)
            effort = clean(s.get("effort", ""), 32)
            if cfg.get("agent-style") == "full" and agent and effort:
                agent = agent + " " + effort
            p["agent"] = agent
            p["task"] = clean(s.get("task", ""), 160)
            p["message"] = clean(s.get("message", ""), cfg.get("message-max-length", 32))
            p["updated"] = now
        agg = aggregate(panes, cfg, now)
        prev = window["state"]
        window["state"] = agg["state"]
        sent = None
        n = cfg.get("notifications", {})
        if n.get("enabled") and prev != agg["state"] and agg["state"] in n.get("states", []) and "signal" in step:
            note = agg["state"]
            if n.get("include-message", True) and agg["message"]:
                note += ": " + agg["message"]
            sent = {"protocol": n.get("protocol", "osc-9"), "text": clean(note, 200) if n.get("protocol", "osc-9") == "osc-9" else ""}
            notes.append(sent)
        out.append({"at": now, "window": agg, "notification": sent})
    return out


BACKGROUND_TYPES = ("shell", "subagent", "workflow")


def hook_signal(pane, state, harness, stdin):
    """terminal-workspace@v3 TW-300, TW-301: the pane {state, background} after `aibox-agent-signal STATE --harness H
    --hook-input`, and whether the signal was stored."""
    try:
        doc = json.loads(stdin)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or len(stdin.encode()) > 1048576:
        doc = {}
    if harness == "claude":
        if state == "question" and doc.get("notification_type") == "idle_prompt" and pane["background"]:
            return dict(pane), False
        tasks = doc.get("background_tasks")
        if state == "done" and isinstance(tasks, list) and any(
                isinstance(t, dict) and t.get("status") == "running" and t.get("type") in BACKGROUND_TYPES for t in tasks):
            return {"state": "working", "background": True}, True
    return {"state": state, "background": False}, True


def aggregate(panes, cfg, now):
    ttl = cfg.get("done-ttl-seconds", 10)
    best = {"state": "idle", "rank": 0, "harness": "", "agent": "", "task": "", "message": "", "have": False}
    for pid, p in panes.items():
        st = p["state"]
        msg = p["message"]
        if st == "done" and ttl and p["updated"] is not None and now - p["updated"] >= ttl:
            p["state"] = st = "idle"
            p["message"] = msg = ""
        if st not in RANK:
            st = "idle"
        rank = RANK[st]
        if rank > best["rank"] or not best["have"] or (rank == best["rank"] and not best["harness"] and p["harness"]):
            best = {"state": st, "rank": rank, "harness": p["harness"], "agent": p["agent"], "task": p["task"],
                    "message": msg, "have": True}
    symbols = cfg["states"]
    sym = symbols.get(best["state"], "? " if best["state"] == "unknown" else "")
    return {"state": best["state"], "symbol": sym, "harness": best["harness"], "agent": best["agent"],
            "task": best["task"], "message": best["message"]}


# ---------------------------------------------------------------- local record store retention
TERMINAL_STATES = ("succeeded", "no_change", "failed", "cancelled", "partial", "timed_out", "refused", "rebuild_required")


def retention(files, cap=100):
    """files: [{name, kind: 'record'|'tombstone'|'stray', state, ageDays}] -> result of one retention pass.

    Eligible: a record in a terminal state other than partial that is at least 30 days old, and a tombstone at least
    180 days old; a stray file never. Oldest first (ageDays descending, then name), at most `cap` deletions; each deleted
    record is replaced by a tombstone (created first, not counted); `remaining` lists what is left, tombstones as
    tombstones/<name>."""
    eligible = []
    for f in files:
        if f["kind"] == "record" and f["state"] in TERMINAL_STATES and f["state"] != "partial" and f["ageDays"] >= 30:
            eligible.append(f)
        elif f["kind"] == "tombstone" and f["ageDays"] >= 180:
            eligible.append(f)
    eligible.sort(key=lambda f: (-f["ageDays"], f["name"]))
    chosen = eligible[:cap]
    deleted = sorted(f["name"] for f in chosen)
    created = sorted(f["name"] for f in chosen if f["kind"] == "record")
    gone = {(f["kind"], f["name"]) for f in chosen}
    remaining = [("tombstones/" if f["kind"] == "tombstone" else "") + f["name"] for f in files if (f["kind"], f["name"]) not in gone]
    remaining += ["tombstones/" + n for n in created]
    return {"expectedDeleted": deleted, "expectedTombstones": created, "remaining": sorted(remaining)}


# ---------------------------------------------------------------- reload reset (TW-201)
def reload_commands(prev_bindings, prev_option_names, default_lines, candidate="<candidate>/tmux.conf", prev_environment=()):
    """The commands sent to the running server before `source-file` of the new generation, from the previous generation."""
    import re as _re
    defaults = {}
    for ln in default_lines:
        m = _re.match(r"^bind-key\s+(?:-r\s+)?-T\s+(\S+)\s+(\S+)\s+(.*)$", ln)
        if m:
            defaults[(m.group(1), m.group(2))] = ln
    cmds = []
    for b in prev_bindings:
        if b["table"] == "aibox_layouts":
            continue
        cmds.append("unbind-key -T %s %s" % (b["table"], b["key"]))
        if (b["table"], b["key"]) in defaults:
            cmds.append(defaults[(b["table"], b["key"])])
    cmds.append("unbind-key -a -T aibox_layouts")
    for n in sorted(prev_option_names):
        cmds.append("set-option -gu %s" % n)
    for n in sorted(prev_environment):
        cmds.append("set-environment -gu %s" % n)
    cmds.append("set-hook -gu pane-died[90]")
    cmds.append("source-file " + candidate)
    return cmds


def write(path, doc):
    p = ROOT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__" and "--write" in sys.argv:
    import terminal_workspace_cases as cases
    cases.write_all(sys.modules[__name__])
