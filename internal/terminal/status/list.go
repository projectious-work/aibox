package status

import (
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// Options reads tmux server options (the @powerkit_* options and the label
// options); an unset option is the empty string.
type Options func(name string) string

// Lister builds the rows of `aibox-status list left|right SEGMENTS`.
type Lister struct {
	Reader  Reader
	Options Options
	Poller  Poller
	// Hostname defaults to os.Hostname.
	Hostname func() (string, error)
}

// ValidSegment reports whether name has the shape of a segment name; the
// resolved lists are validated by aibox refresh (TW-111), the helper only
// refuses names that could carry anything but a name.
func ValidSegment(name string) bool {
	if name == "" || len(name) > 64 {
		return false
	}
	for _, r := range name {
		if !(r == '_' || (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9')) {
			return false
		}
	}
	return true
}

// separators returns the glyph that joins two segments for a separator style.
func separators(style string) (left, right string) {
	switch style {
	case "rounded":
		return "", ""
	case "arrow", "angle", "powerline":
		return "", ""
	case "slant", "slanted":
		return "", ""
	}
	return "", ""
}

// Row prints the segments in the given order. Segments that fail or that
// aibox-status does not render itself are omitted; no segment stops the others
// (TW-118).
func (l Lister) Row(side string, segments []string) string {
	var parts []string
	for _, name := range segments {
		if !ValidSegment(name) {
			continue
		}
		if text, ok := l.segment(name); ok && text != "" {
			parts = append(parts, text)
		}
	}
	if len(parts) == 0 {
		return ""
	}
	spacing := l.Options("@powerkit_elements_spacing")
	pad := " "
	if spacing == "none" {
		pad = ""
	}
	sepL, sepR := separators(l.Options("@powerkit_separator_style"))
	joiner := pad + "│" + pad
	var b strings.Builder
	if edgeL, edgeR := separators(l.Options("@powerkit_edge_separator_style")); side == "right" {
		b.WriteString(edgeL)
	} else {
		b.WriteString(edgeR)
	}
	_, _ = sepL, sepR
	b.WriteString(pad)
	b.WriteString(strings.Join(parts, joiner))
	b.WriteString(pad)
	return b.String()
}

func (l Lister) label(name, def string) string {
	if v := l.Options("@powerkit_plugin_" + name + "_label"); v != "" {
		return v
	}
	return def
}

func (l Lister) segment(name string) (string, bool) {
	if p, ok := l.Reader.Collect(name); ok {
		text := Display(l.label(name, p.Icon)) + " " + Display(p.Value)
		switch p.Health {
		case "error":
			text = "#[reverse]" + text + "#[noreverse]"
		case "warning":
			text = "#[bold]" + text + "#[nobold]"
		}
		return text, true
	}
	if id, ok := strings.CutPrefix(name, "modelstatus_"); ok {
		return l.provider(id)
	}
	switch name {
	case "datetime":
		return Display(l.Reader.Now().Format("2006-01-02 15:04")), true
	case "uptime":
		if up, ok := l.Reader.uptime(); ok {
			return "up " + Display(humanDuration(up)), true
		}
		return "up " + Unavailable, true
	case "loadavg":
		if data, err := ReadBounded(filepath.Join(l.Reader.ProcRoot, "loadavg")); err == nil {
			if f := strings.Fields(string(data)); len(f) >= 3 {
				return "load " + Display(strings.Join(f[:3], " ")), true
			}
		}
		return "load " + Unavailable, true
	case "memory", "swap":
		return l.meminfo(name), true
	case "hostname":
		hn := os.Hostname
		if l.Hostname != nil {
			hn = l.Hostname
		}
		if h, err := hn(); err == nil {
			return Display(h), true
		}
		return Unavailable, true
	case "disk":
		var st syscall.Statfs_t
		if err := syscall.Statfs("/", &st); err == nil && st.Blocks > 0 {
			used := 100 - int(st.Bavail*100/st.Blocks)
			return "disk " + strconv.Itoa(used) + "%", true
		}
		return "disk " + Unavailable, true
	}
	return "", false
}

func humanDuration(d time.Duration) string {
	s := int64(d.Seconds())
	switch {
	case s >= 86400:
		return fmt.Sprintf("%dd%dh", s/86400, s%86400/3600)
	case s >= 3600:
		return fmt.Sprintf("%dh%dm", s/3600, s%3600/60)
	}
	return fmt.Sprintf("%dm", s/60)
}

func (l Lister) meminfo(name string) string {
	data, err := ReadBounded(filepath.Join(l.Reader.ProcRoot, "meminfo"))
	if err != nil {
		return name + " " + Unavailable
	}
	vals := map[string]int64{}
	for _, line := range strings.Split(string(data), "\n") {
		f := strings.Fields(line)
		if len(f) >= 2 {
			if n, err := strconv.ParseInt(f[1], 10, 64); err == nil {
				vals[strings.TrimSuffix(f[0], ":")] = n
			}
		}
	}
	total, free := vals["MemTotal"], vals["MemAvailable"]
	label := "mem"
	if name == "swap" {
		total, free, label = vals["SwapTotal"], vals["SwapFree"], "swap"
	}
	if total <= 0 {
		return label + " " + Unavailable
	}
	return label + " " + strconv.FormatInt((total-free)*100/total, 10) + "%"
}

// ProviderConfigOf reads the configuration of provider id from the options.
func (l Lister) ProviderConfigOf(id string) ProviderConfig {
	p := "@powerkit_plugin_modelstatus_" + id + "_"
	c := ProviderConfig{
		ID: id, URL: l.Options(p + "status_url"),
		CacheTTL: Atoi(l.Options(p+"cache_ttl"), 300), Timeout: Atoi(l.Options(p+"timeout"), 3),
		Checks:  SplitList(l.Options(p + "checks")),
		Overall: SplitList(l.Options(p + "overall_components")), Models: SplitList(l.Options(p + "model_components")),
		Harness: SplitList(l.Options(p + "harness_components")),
	}
	if c.URL == "" {
		c.URL = DefaultURLs[id]
	}
	return c
}

// ProviderPluginOf polls (or reads the cache of) a provider and returns its plugin object.
func (l Lister) ProviderPluginOf(id string) (PluginJSON, bool) {
	known := false
	for _, p := range ProviderIDs {
		known = known || p == id
	}
	if !known {
		return PluginJSON{}, false
	}
	state := l.Poller.State(l.ProviderConfigOf(id))
	label := l.Options("@powerkit_plugin_modelstatus_" + id + "_label")
	if label == "" {
		label = strings.ToUpper(id)
	}
	return ProviderPlugin(id, label, state), true
}

func (l Lister) provider(id string) (string, bool) {
	p, ok := l.ProviderPluginOf(id)
	if !ok {
		return "", false
	}
	if p.Value == OK && l.Options("@powerkit_plugin_modelstatus_"+id+"_show_ok") != "true" {
		return "", true
	}
	return Display(p.Icon) + " " + Display(p.Value), true
}

// Once returns the compact line of `aibox-status --once`.
func (l Lister) Once() string {
	var parts []string
	for _, name := range []string{"aibox_log", "aibox_oom", "aibox_proc", "aibox_ai"} {
		if p, ok := l.Reader.Collect(name); ok {
			parts = append(parts, Display(p.Icon)+" "+Display(p.Value))
		}
	}
	return strings.Join(parts, " ")
}
