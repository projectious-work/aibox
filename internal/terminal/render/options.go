package render

import (
	"strconv"
	"strings"
)

const updateEnvironment = "TERM_PROGRAM TERM_PROGRAM_VERSION KITTY_WINDOW_ID KITTY_PUBLIC_KEY WEZTERM_PANE WEZTERM_EXECUTABLE " +
	"WEZTERM_CONFIG_FILE ITERM_SESSION_ID ITERM_PROFILE GHOSTTY_RESOURCES_DIR ALACRITTY_LOG ALACRITTY_SOCKET " +
	"KONSOLE_VERSION KONSOLE_DBUS_SERVICE VTE_VERSION WT_SESSION WT_PROFILE_ID FOOT_VERSION HYPER_VERSION " +
	"XTERM_VERSION VSCODE_INJECTION"

// Thresholds of TW-093 are options of the generation, not settings (Q10).
const (
	hideRightBelow  = "100"
	singleRowBelow  = "60"
	vimDown         = "C-Down"
	navigatorPrefix = "@vim_navigator_mapping_"
)

type options struct {
	list  []Option
	index map[string]int
}

func (o *options) set(name, value string) {
	if o.index == nil {
		o.index = map[string]int{}
	}
	if i, ok := o.index[name]; ok {
		o.list[i].Value = value
		return
	}
	o.index[name] = len(o.list)
	o.list = append(o.list, Option{name, value})
}

func (o *options) get(name string) (string, bool) {
	i, ok := o.index[name]
	if !ok {
		return "", false
	}
	return o.list[i].Value, true
}

func boolText(b bool, yes, no string) string {
	if b {
		return yes
	}
	return no
}

var stateNames = []string{"working", "question", "done", "error", "idle"}
var defaultStates = map[string]string{"working": "● ", "question": "❓ ", "done": "✓ ", "error": "! ", "idle": ""}

var labelOption = map[string][2]string{
	"aibox-log": {"aibox_log", "label"}, "aibox-oom": {"aibox_oom", "label"}, "aibox-proc": {"aibox_proc", "label"},
	"aibox-ai":   {"aibox_ai", "label"},
	"kubernetes": {"kubernetes", "icon"}, "cloud": {"cloud", "icon"}, "cloud-aws": {"cloud", "icon_aws"},
	"cloud-gcp": {"cloud", "icon_gcp"}, "cloud-azure": {"cloud", "icon_azure"}, "cloud-multi": {"cloud", "icon_multi"},
	"uptime": {"uptime", "icon"}, "netspeed": {"netspeed", "icon"}, "netspeed-download": {"netspeed", "icon_download"},
	"netspeed-upload": {"netspeed", "icon_upload"},
}

var labelOrder = []string{"aibox-log", "aibox-oom", "aibox-proc", "aibox-ai", "aibox-mcp", "aibox-mig", "kubernetes", "cloud", "cloud-aws", "cloud-gcp", "cloud-azure", "cloud-multi", "uptime", "netspeed", "netspeed-download", "netspeed-upload"}

// effectiveOptions is the ordered option list of the managed tmux.conf; its
// evaluation equals fixtures/render/option-cases.json for the compared keys.
func effectiveOptions(cfg Config, project, layout string) []Option {
	c := cfg.c
	mode := c.str("extended", "status", "mode")
	interval := c.num(15, "status", "refresh", "interval-seconds")
	titleEnabled := c.boolean(true, "title", "enabled")
	notifEnabled := c.boolean(false, "notifications", "enabled")
	maxLen := c.num(60, "title", "max-length")
	states := map[string]string{}
	for _, s := range stateNames {
		states[s] = c.str(defaultStates[s], "title", "states", s)
	}
	o := &options{}
	for _, kv := range [][2]string{{"default-shell", "/bin/bash"}, {"default-command", "/bin/bash"}, {"base-index", "1"}, {"pane-base-index", "1"},
		{"renumber-windows", "on"}, {"mouse", "on"}, {"history-limit", "50000"}, {"escape-time", "10"}, {"focus-events", "on"},
		{"xterm-keys", "on"}, {"extended-keys", "on"}, {"allow-passthrough", "on"}, {"set-clipboard", "external"}, {"mode-keys", "vi"},
		{"default-terminal", "tmux-256color"},
		{"terminal-features", ",*:extkeys,wezterm:RGB,clipboard,xterm-256color:RGB,clipboard,tmux-256color:RGB"},
		{"terminal-overrides", ",xterm-256color:Tc,tmux-256color:Tc"}, {"update-environment", updateEnvironment}} {
		o.set(kv[0], kv[1])
	}
	o.set("status-interval", strconv.Itoa(map[bool]int{true: 60, false: interval}[mode == "disabled"]))
	o.set("prefix", cfg.Prefix())
	o.set("status", map[string]string{"extended": "2", "plain": "on", "disabled": "off"}[mode])
	// TW-094: the first row shows exactly session and windows, in the order of line1-left.
	const sessionPart, windowsPart = "#S ", "#{W:#I:#W#{@aibox_attention_symbol} ,#[reverse]#I:#W#{@aibox_attention_symbol}#[noreverse] }"
	statusLeft := " "
	for _, name := range resolveStatusLayout(cfg).Line1Left {
		switch name {
		case "session":
			statusLeft += sessionPart
		case "windows":
			statusLeft += windowsPart
		}
	}
	o.set("status-left", statusLeft)
	o.set("status-left-length", "80")
	o.set("status-right", boolText(mode == "extended", "#(aibox-status --once 2>/dev/null || true) %H:%M", "%H:%M"))
	o.set("set-titles", boolText(titleEnabled, "on", "off"))
	if titleEnabled {
		o.set("set-titles-string", titleExpression(cfg.TitleFormat(), c.str("basename", "title", "directory-style"), maxLen))
	} else {
		o.set("set-titles-string", "")
	}
	o.set("@aibox_title_project", project)
	o.set("@aibox_title_message_max_length", strconv.Itoa(c.num(32, "title", "message-max-length")))
	o.set("@aibox_title_repository_style", c.str("basename", "title", "repository-style"))
	o.set("@aibox_title_agent_style", c.str("basename", "title", "agent-style"))
	o.set("@aibox_done_ttl_seconds", strconv.Itoa(c.num(10, "title", "done-ttl-seconds")))
	o.set("@aibox_notifications_enabled", boolText(notifEnabled, "1", "0"))
	o.set("@aibox_notifications_protocol", c.str("osc-9", "notifications", "protocol"))
	o.set("@aibox_notifications_include_message", boolText(c.boolean(true, "notifications", "include-message"), "1", "0"))
	o.set("@aibox_notification_states", strings.Join(c.strs([]string{"question", "error"}, "notifications", "states"), ","))
	for _, s := range stateNames {
		o.set("@aibox_title_state_"+s, states[s])
	}
	o.set("@aibox_title_state_unknown", "? ")
	if titleEnabled || notifEnabled {
		o.set("pane-died[90]", `run-shell -b "aibox-agent-signal refresh --window \"#{window_id}\""`)
	}
	o.set("@aibox_layout", layout)
	o.set("@aibox_status_hide_right_below", hideRightBelow)
	o.set("@aibox_status_single_row_below", singleRowBelow)
	if mode != "extended" {
		return o.list
	}
	lay := resolveStatusLayout(cfg)
	plugins := append(append(append([]string{}, lay.Line1Right...), lay.Line2Left...), lay.Line2Right...)
	has := func(name string) bool {
		for _, p := range plugins {
			if p == name {
				return true
			}
		}
		return false
	}
	o.set("@powerkit_plugins", join(plugins))
	o.set("@powerkit_bar_layout", "double")
	o.set("@powerkit_status_order", "session,plugins")
	o.set("@powerkit_separator_style", c.str("rounded", "status", "separators", "style"))
	o.set("@powerkit_edge_separator_style", c.str("rounded", "status", "separators", "edge-style"))
	o.set("@powerkit_elements_spacing", c.str("both", "status", "separators", "elements-spacing"))
	o.set("@powerkit_status_interval", strconv.Itoa(interval))
	o.set("@powerkit_line1_right", join(lay.Line1Right))
	o.set("@powerkit_line2_left", join(lay.Line2Left))
	o.set("@powerkit_line2_right", join(lay.Line2Right))
	o.set("@powerkit_plugin_netspeed_speed_width", "7")
	metricTTL := strconv.Itoa(c.num(30, "status", "refresh", "aibox-metrics-cache-ttl-seconds"))
	for _, m := range metricOrder {
		if containsString(lay.Line1Right, m[1]) {
			o.set("@powerkit_plugin_"+m[1]+"_cache_ttl", metricTTL)
		}
	}
	for _, t := range []struct {
		plugin, key string
		def         int
	}{{"netspeed", "netspeed-cache-ttl-seconds", 10}, {"kubernetes", "kubernetes-cache-ttl-seconds", 120}, {"cloud", "cloud-cache-ttl-seconds", 120},
		{"forge", "github-cache-ttl-seconds", 120}, {"github", "github-cache-ttl-seconds", 120}} {
		if has(t.plugin) {
			o.set("@powerkit_plugin_"+t.plugin+"_cache_ttl", strconv.Itoa(c.num(t.def, "status", "refresh", t.key)))
		}
	}
	o.set("pane-border-indicators", "both")
	// TW-093: the narrow-client thresholds are tmux format conditionals on #{client_width} that read the two options of the
	// generation, so `aibox-status list` needs no width. A comma inside a branch is written `#,` (the commas of the segment
	// lists), which tmux turns back into a comma before it runs the command.
	narrowRight := "#{e|<:#{client_width},#{@aibox_status_hide_right_below}}"
	narrowRow := "#{e|<:#{client_width},#{@aibox_status_single_row_below}}"
	esc := func(list []string) string { return strings.ReplaceAll(join(list), ",", "#,") }
	branch := func(cond, text string) string { return "#{?" + cond + ",," + text + "}" }
	o.set("status-format[0]", "#[align=left]#{T:status-left}"+branch(narrowRight, "#[nolist align=right range=right]#[push-default]#(aibox-status list right "+
		esc(lay.Line1Right)+")#[pop-default]#[norange default]"))
	o.set("status-format[1]", branch(narrowRow, "#[align=left]#(aibox-status list left "+esc(lay.Line2Left)+")"+
		branch(narrowRight, "#[align=right]#(aibox-status list right "+esc(lay.Line2Right)+")")))
	for _, k := range labelOrder {
		if c.has("status", "labels", k) {
			t := labelOption[k]
			o.set("@powerkit_plugin_"+t[0]+"_"+t[1], c.str("", "status", "labels", k))
		}
	}
	mp := c.m("status", "model_providers")
	if c.boolean(false, "status", "model_providers", "enabled") {
		for _, pr := range providerEntries(c) {
			id := pr["provider"].(string)
			pre := "@powerkit_plugin_modelstatus_" + id + "_"
			o.set(pre+"cache_ttl", strconv.Itoa(c.num(300, "status", "model_providers", "cache-ttl-seconds")))
			o.set(pre+"timeout", strconv.Itoa(c.num(3, "status", "model_providers", "timeout-seconds")))
			glyph := boolText(mp["show-glyph-when-ok"] == true || mp["show-ok"] == true, "true", "false")
			o.set(pre+"show_ok", glyph)
			o.set(pre+"show_glyph_when_ok", glyph)
			o.set(pre+"force_render", "true")
			url, _ := pr["status-url"].(string)
			if url == "" {
				url = defaultStatusURL[id]
			}
			if url != "" {
				o.set(pre+"status_url", url)
			}
			if s, _ := pr["label"].(string); s != "" {
				o.set(pre+"label", s)
			}
			if l := strList(pr["checks"]); len(l) > 0 {
				o.set(pre+"checks", join(l))
			}
			for _, kv := range [][2]string{{"overall-components", "overall_components"}, {"model-components", "model_components"},
				{"harness-components", "harness_components"}, {"agent-binaries", "agent_binaries"}} {
				if l := strList(pr[kv[0]]); len(l) > 0 {
					o.set(pre+kv[1], join(l))
				}
			}
			if s, ok := pr["quota-window"].(string); ok {
				o.set(pre+"quota_window", s)
			}
			if b, ok := pr["show-agent-count"].(bool); ok {
				o.set(pre+"show_agent_count", boolText(b, "true", "false"))
			}
		}
	}
	if has("forge") {
		o.set("@powerkit_plugin_forge_github_hosts", strings.Join(c.strs([]string{"github.com"}, "status", "forge", "github-hosts"), " "))
	}
	return o.list
}

func strList(v any) []string {
	l, _ := v.([]any)
	out := make([]string, 0, len(l))
	for _, e := range l {
		out = append(out, e.(string))
	}
	return out
}

func containsString(l []string, s string) bool {
	for _, e := range l {
		if e == s {
			return true
		}
	}
	return false
}
