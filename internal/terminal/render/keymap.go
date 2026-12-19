package render

import (
	"fmt"
	"strings"
)

func keymap(cfg Config, session string) []KeyBinding {
	c := cfg.c
	prefix := cfg.Prefix()
	type row struct{ table, key, command, note string }
	rows := []row{
		{"prefix", prefix, "send-prefix", "Send the prefix key to the pane"},
		{"prefix", "?", `display-popup -w 110 -h 90% -E "aibox-tmux keys --format text | less -R"`, "Show aibox/tmux key bindings"},
		{"prefix", "h", "select-pane -L", "Select pane left"},
		{"prefix", "j", "select-pane -D", "Select pane down / next harness pane"},
		{"prefix", "k", "select-pane -U", "Select pane up / prev harness pane"},
		{"prefix", "l", "select-pane -R", "Select pane right"},
		{"prefix", "r", `split-window -h -c "#{pane_current_path}"`, "Split pane right"},
		{"prefix", "d", `split-window -v -c "#{pane_current_path}"`, "Split pane down"},
		{"prefix", "x", "kill-pane", "Kill pane"},
		{"prefix", "f", "resize-pane -Z", "Toggle pane zoom"},
		{"prefix", "z", "resize-pane -Z", "Toggle pane zoom (alias)"},
		{"prefix", "q", fmt.Sprintf(`confirm-before -p "kill tmux session %s? (y/n)" "run-shell 'aibox-tmux restore-title --client #{client_tty}' ; kill-session"`, session), "Kill tmux session"},
		{"prefix", "R", `run-shell "aibox-tmux reload"`, "Reload tmux config"},
		{"prefix", "o", `display-popup -E -w 90% -h 80% "aibox-tmux logs"`, "Open log pane"},
		{"prefix", "g", "find-window -Z 'lazygit'", "Switch to lazygit window"},
		{"prefix", "s", "find-window -Z 'shell'", "Switch to shell window"},
	}
	if c.boolean(true, "layout_switch", "enabled") {
		key := c.str("L", "layout_switch", "prefix-key")
		dispatch := "aibox-tmux switch-layout %s " + boolText(c.boolean(true, "layout_switch", "confirm"), "--confirm", "--no-confirm")
		type entry struct{ name, key, label string }
		entries := []entry{{"dev", "d", "Dev (work=files|harness)"}, {"ai", "a", "AI (work=files|harness; ai windows)"},
			{"focus", "f", "Focus (one window per harness)"}, {"cowork", "w", "Cowork (files|shell + ai windows)"}}
		if c.str("menu", "layout_switch", "style") == "table" {
			rows = append(rows, row{"prefix", key, "switch-client -T aibox_layouts", "Choose layout"})
			for _, e := range entries {
				rows = append(rows, row{"aibox_layouts", e.key, fmt.Sprintf("run-shell '"+dispatch+"'", e.name), "Switch to the " + e.name + " layout"})
			}
			rows = append(rows, row{"aibox_layouts", "Escape", `display-message "layout switch cancelled"`, "Cancel layout switch"})
		} else {
			cmd := `display-menu -T "#[align=centre]Layout" -x C -y C`
			for _, e := range entries {
				cmd += fmt.Sprintf(` "%s" %s "run-shell '%s'"`, e.label, e.key, fmt.Sprintf(dispatch, e.name))
			}
			cmd += ` "" "Cancel" q ""`
			rows = append(rows, row{"prefix", key, cmd, "Choose layout"})
		}
	}
	out := make([]KeyBinding, 0, len(rows))
	for _, r := range rows {
		out = append(out, KeyBinding{Table: r.table, Key: r.key, Command: r.command, Note: r.note, Source: "aibox"})
	}
	return out
}

// ThemeSwitch is workspace.tmux.theme_switch as the keymap reads it.
func (c Config) ThemeSwitch() map[string]any { return c.c.m("theme_switch") }

// ThemeSwitchEnabled is workspace.tmux.theme_switch.enabled (default true).
func (c Config) ThemeSwitchEnabled() bool { return c.c.boolean(true, "theme_switch", "enabled") }

// ThemeSwitchKey is workspace.tmux.theme_switch.prefix-key (default T).
func (c Config) ThemeSwitchKey() string { return c.c.str("T", "theme_switch", "prefix-key") }

// LayoutSwitchKey is workspace.tmux.layout_switch.prefix-key (default L).
func (c Config) LayoutSwitchKey() string { return c.c.str("L", "layout_switch", "prefix-key") }

func keymapWithTheme(cfg Config, session string) ([]KeyBinding, error) {
	km := keymap(cfg, session)
	if !cfg.ThemeSwitchEnabled() {
		return km, nil
	}
	key := cfg.ThemeSwitchKey()
	if cfg.LayoutSwitchEnabled() && key == cfg.LayoutSwitchKey() {
		return nil, &ValidationError{Path: "workspace.tmux.theme_switch.prefix-key", Message: fmt.Sprintf("the key %q is used by workspace.tmux.layout_switch.prefix-key", key)}
	}
	for _, b := range km {
		if b.Table == "prefix" && b.Key == key {
			return nil, &ValidationError{Path: "workspace.tmux.theme_switch.prefix-key", Message: fmt.Sprintf("the key %q is used by the binding prefix %s (%s)", key, b.Key, b.Note)}
		}
	}
	return append(km, KeyBinding{Table: "prefix", Key: key, Command: `run-shell -b "aibox-theme menu --client '#{client_name}'"`, Note: "Choose theme", Source: "theme"}), nil
}

func keysText(km []KeyBinding, prefix string, themePart bool) string {
	var b strings.Builder
	fmt.Fprintf(&b, "aibox key bindings (prefix %s)\n\n", prefix)
	tableName := map[string]string{"prefix": "prefix", "root": "no prefix", "copy-mode-vi": "copy mode", "aibox_layouts": "layout chooser"}
	for _, k := range km {
		fmt.Fprintf(&b, "  %-14s %-8s %s\n", tableName[k.Table], k.Key, k.Note)
	}
	b.WriteString("\nThe plugins vim-tmux-navigator, tmux-sensible and tmux-yank add their own keys; list them with prefix + ?.\n")
	if !themePart {
		b.WriteString("The theme chooser needs the Feature workspace/theme; it is not bound here.\n")
	}
	return b.String()
}
