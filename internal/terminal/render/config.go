package render

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
	"unicode"
)

// node is a closed schema node of workspace.tmux (workspace-customization@v1
// plus the ranges and enumerations of terminal-workspace@v1 fields.map).
type node struct {
	kind     string // object, bool, string, int, enum, list, providers
	children map[string]*node
	min, max int
	enum     []string
	item     *node
	maxItems int
	unique   bool
	pattern  *regexp.Regexp
	nonEmpty bool
	maxLen   int
	line     bool // single line, no control character
}

func obj(c map[string]*node) *node { return &node{kind: "object", children: c} }
func boolean() *node               { return &node{kind: "bool"} }
func integer(lo, hi int) *node     { return &node{kind: "int", min: lo, max: hi} }
func enum(v ...string) *node       { return &node{kind: "enum", enum: v} }
func text(max int, ne bool) *node {
	return &node{kind: "string", maxLen: max, nonEmpty: ne, line: true}
}
func pat(p string, max int) *node {
	return &node{kind: "string", pattern: regexp.MustCompile(p), maxLen: max, nonEmpty: true, line: true}
}
func list(item *node, max int, unique bool) *node {
	return &node{kind: "list", item: item, maxItems: max, unique: unique}
}

var (
	keyPattern    = `^(?:[CMS]-){0,3}(?:[^\s'"\;#$~\x00-\x1f\x7f]|[A-Za-z][A-Za-z0-9]{1,15})$`
	attentionList = []string{"working", "question", "done", "error", "idle", "unknown"}
	styleEnum     = []string{"normal", "rounded", "slant", "slantup", "trapezoid", "flame", "pixel", "honeycomb", "none"}
	providerIDs   = []string{"openai", "anthropic", "google", "mistral", "deepseek", "cohere", "xai", "alibaba", "aws", "meta", "microsoft", "minimax", "moonshot", "nvidia", "xiaomi", "zai"}
	envName       = `^[A-Za-z_][A-Za-z0-9_]{0,127}$`
)

func ttl() *node { return integer(0, 86400) }

var tmuxSchema = buildSchema()

func buildSchema() *node {
	elements := map[string]*node{}
	for _, name := range []string{"aibox", "cloud", "cloudstatus", "cpu", "datetime", "disk", "external-ip", "forge", "git", "github", "gpu", "hostname", "kubernetes", "loadavg", "mem", "netspeed", "ping", "ssh", "swap", "terraform", "uptime", "weather"} {
		elements[name] = boolean()
	}
	elements["aibox-metrics"] = obj(map[string]*node{"ai": boolean(), "log": boolean(), "mcp": boolean(), "mig": boolean(), "oom": boolean(), "proc": boolean()})
	labels := map[string]*node{}
	for _, name := range []string{"aibox-ai", "aibox-log", "aibox-mcp", "aibox-mig", "aibox-oom", "aibox-proc", "cloud", "cloud-aws", "cloud-azure", "cloud-gcp", "cloud-multi", "kubernetes", "netspeed", "netspeed-download", "netspeed-upload", "uptime"} {
		labels[name] = text(64, true)
	}
	segmentList := func() *node { return list(&node{kind: "segment"}, 32, false) }
	component := func() *node { return list(pat(`^[^,\x00-\x1f\x7f]{1,64}$`, 64), 32, false) }
	provider := obj(map[string]*node{
		"provider":           enum(providerIDs...),
		"admin-api-key-env":  pat(envName, 128),
		"quota-api-key-env":  pat(envName, 128),
		"agent-binaries":     list(pat(`^[A-Za-z0-9._-]{1,64}$`, 64), 16, false),
		"checks":             list(enum("overall", "models", "harness"), 3, true),
		"harness-components": component(),
		"model-components":   component(),
		"overall-components": component(),
		"label":              text(16, true),
		"quota-window":       enum("tokens", "requests"),
		"show-admin-usage":   boolean(),
		"show-agent-count":   boolean(),
		"show-quota":         boolean(),
		"status-url":         pat(`^https?://[^\s'"`+"`"+`\\$]{1,500}$`, 512),
	})
	return obj(map[string]*node{
		"layout":        enum("dev", "ai", "focus", "cowork"),
		"layout_switch": obj(map[string]*node{"confirm": boolean(), "enabled": boolean(), "prefix-key": pat(keyPattern, 32), "style": enum("menu", "table")}),
		"notifications": obj(map[string]*node{"enabled": boolean(), "include-message": boolean(), "protocol": enum("osc-9", "bell"),
			"states": list(enum(attentionList...), 6, true)}),
		"prefix":       pat(keyPattern, 32),
		"session_name": text(256, false),
		"status": obj(map[string]*node{
			"elements": obj(elements),
			"forge":    obj(map[string]*node{"github-hosts": list(pat(`^[A-Za-z0-9.-]{1,253}$`, 253), 16, false)}),
			"labels":   obj(labels),
			"layout":   obj(map[string]*node{"line1-left": segmentList(), "line1-right": segmentList(), "line2-left": segmentList(), "line2-right": segmentList()}),
			"mode":     enum("extended", "plain", "disabled"),
			"model_providers": obj(map[string]*node{
				"admin-usage-enabled": boolean(), "cache-ttl-seconds": integer(0, 86400), "enabled": boolean(),
				"providers":          {kind: "providers", item: provider, maxItems: 16},
				"show-glyph-when-ok": boolean(), "show-ok": boolean(), "timeout-seconds": integer(0, 300),
			}),
			"refresh": obj(map[string]*node{
				"aibox-metrics-cache-ttl-seconds": ttl(), "cloud-cache-ttl-seconds": ttl(), "github-cache-ttl-seconds": ttl(),
				"interval-seconds": integer(1, 3600), "kubernetes-cache-ttl-seconds": ttl(), "netspeed-cache-ttl-seconds": ttl(),
			}),
			"separators": obj(map[string]*node{"edge-style": enum(styleEnum...), "elements-spacing": enum("false", "true", "both", "windows", "plugins"), "style": enum(styleEnum...)}),
		}),
		"theme_switch": obj(map[string]*node{"confirm-restart-tuis": boolean(), "enabled": boolean(), "include-mode-toggle": boolean(),
			"prefix-key": pat(keyPattern, 32), "themes": list(pat(`^[A-Za-z0-9._-]{1,64}$`, 64), 64, false)}),
		"title": obj(map[string]*node{
			"agent-style": enum("basename", "full"), "directory-style": enum("basename", "abbreviated", "full"),
			"done-ttl-seconds": integer(0, 86400), "enabled": boolean(), "format": {kind: "format"},
			"max-length": integer(1, 240), "message-max-length": integer(1, 256), "repository-style": enum("basename", "full"),
			"states": obj(map[string]*node{"done": text(32, false), "error": text(32, false), "idle": text(32, false), "question": text(32, false), "working": text(32, false)}),
		}),
	})
}

func fail(path, format string, args ...any) error {
	return &ValidationError{Path: path, Message: fmt.Sprintf(format, args...)}
}

func hasControl(s string) bool {
	for _, r := range s {
		if unicode.Is(unicode.Cc, r) {
			return true
		}
	}
	return false
}

func validate(path string, n *node, v any) error {
	switch n.kind {
	case "object":
		m, ok := v.(map[string]any)
		if !ok {
			return fail(path, "must be an object")
		}
		keys := make([]string, 0, len(m))
		for k := range m {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			child, known := n.children[k]
			if !known {
				names := make([]string, 0, len(n.children))
				for name := range n.children {
					names = append(names, name)
				}
				sort.Strings(names)
				return fail(path+"."+k, "is not a setting; the settings here are %s", strings.Join(names, ", "))
			}
			if err := validate(path+"."+k, child, m[k]); err != nil {
				return err
			}
		}
	case "bool":
		if _, ok := v.(bool); !ok {
			return fail(path, "must be true or false")
		}
	case "int":
		f, ok := v.(float64)
		if !ok || f != float64(int64(f)) {
			return fail(path, "must be an integer")
		}
		if int(f) < n.min || int(f) > n.max {
			return fail(path, "must be from %d to %d", n.min, n.max)
		}
	case "enum":
		s, ok := v.(string)
		if ok {
			for _, e := range n.enum {
				if e == s {
					return nil
				}
			}
		}
		return fail(path, "must be one of %s", strings.Join(n.enum, ", "))
	case "string":
		s, ok := v.(string)
		if !ok {
			return fail(path, "must be a string")
		}
		if n.nonEmpty && strings.TrimSpace(s) == "" {
			return fail(path, "must not be empty")
		}
		if n.maxLen > 0 && len([]rune(s)) > n.maxLen {
			return fail(path, "must be at most %d characters", n.maxLen)
		}
		if n.line && hasControl(s) {
			return fail(path, "must be a single line without control characters")
		}
		if n.pattern != nil && !n.pattern.MatchString(s) {
			return fail(path, "has an invalid form")
		}
	case "format":
		s, ok := v.(string)
		if !ok {
			return fail(path, "must be a string")
		}
		if err := validateTitleFormat(s); err != nil {
			return fail(path, "%s", err.Error())
		}
	case "segment":
		s, ok := v.(string)
		if !ok || !validSegment(s) {
			return fail(path, "%q is not a status segment; the segments are %s", fmt.Sprint(v), strings.Join(SegmentNames(), ", "))
		}
	case "list":
		l, ok := v.([]any)
		if !ok {
			return fail(path, "must be a list")
		}
		if len(l) > n.maxItems {
			return fail(path, "must have at most %d entries", n.maxItems)
		}
		seen := map[string]bool{}
		for i, item := range l {
			if err := validate(fmt.Sprintf("%s[%d]", path, i), n.item, item); err != nil {
				return err
			}
			if s, isStr := item.(string); isStr && (n.unique || n.item.kind == "segment") {
				if seen[s] {
					if n.item.kind == "segment" {
						return fail(fmt.Sprintf("%s[%d]", path, i), "%q is listed twice; the segments are %s", s, strings.Join(SegmentNames(), ", "))
					}
					return fail(fmt.Sprintf("%s[%d]", path, i), "%q is listed twice", s)
				}
				seen[s] = true
			}
		}
	case "providers":
		l, ok := v.([]any)
		if !ok {
			return fail(path, "must be a list")
		}
		if len(l) > n.maxItems {
			return fail(path, "must have at most %d entries", n.maxItems)
		}
		seen := map[string]bool{}
		for i, item := range l {
			p := fmt.Sprintf("%s[%d]", path, i)
			if err := validate(p, n.item, item); err != nil {
				return err
			}
			id, _ := item.(map[string]any)["provider"].(string)
			if id == "" {
				return fail(p+".provider", "is required")
			}
			if seen[id] {
				return fail(p+".provider", "%q is listed twice", id)
			}
			seen[id] = true
		}
	}
	return nil
}

// config is the validated section read through typed accessors; the raw map
// stays the source of truth so that absent members take their defaults.
type config struct {
	raw map[string]any
}

func (c config) m(path ...string) map[string]any {
	cur := c.raw
	for _, p := range path {
		next, _ := cur[p].(map[string]any)
		if next == nil {
			return nil
		}
		cur = next
	}
	return cur
}

func (c config) str(def string, path ...string) string {
	m := c.m(path[:len(path)-1]...)
	if s, ok := m[path[len(path)-1]].(string); ok {
		return s
	}
	return def
}

func (c config) boolean(def bool, path ...string) bool {
	m := c.m(path[:len(path)-1]...)
	if b, ok := m[path[len(path)-1]].(bool); ok {
		return b
	}
	return def
}

func (c config) num(def int, path ...string) int {
	m := c.m(path[:len(path)-1]...)
	if f, ok := m[path[len(path)-1]].(float64); ok {
		return int(f)
	}
	return def
}

func (c config) strs(def []string, path ...string) []string {
	m := c.m(path[:len(path)-1]...)
	l, ok := m[path[len(path)-1]].([]any)
	if !ok {
		return def
	}
	out := make([]string, 0, len(l))
	for _, v := range l {
		out = append(out, v.(string))
	}
	return out
}

func (c config) has(path ...string) bool {
	m := c.m(path[:len(path)-1]...)
	_, ok := m[path[len(path)-1]]
	return ok
}

func parseConfig(workspace map[string]any) (Config, error) {
	raw, _ := workspace["tmux"].(map[string]any)
	if workspace != nil {
		if _, present := workspace["tmux"]; present && raw == nil {
			return Config{}, fail("workspace.tmux", "must be an object")
		}
	}
	if raw == nil {
		raw = map[string]any{}
	}
	if err := validate("workspace.tmux", tmuxSchema, raw); err != nil {
		return Config{}, err
	}
	if s, ok := workspace["layout"].(string); ok && !validLayout(s) {
		return Config{}, fail("workspace.layout", "must be one of dev, ai, focus, cowork")
	}
	c := Config{Raw: raw}
	c.c = config{raw: raw}
	c.layoutDefault, _ = workspace["layout"].(string)
	return c, nil
}

func validLayout(s string) bool {
	switch s {
	case "dev", "ai", "focus", "cowork":
		return true
	}
	return false
}
