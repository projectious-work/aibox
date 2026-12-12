package render

import "strings"

var (
	metricOrder = [][2]string{{"log", "aibox_log"}, {"oom", "aibox_oom"}, {"proc", "aibox_proc"}, {"ai", "aibox_ai"}, {"mcp", "aibox_mcp"}, {"mig", "aibox_mig"}}
	line1Tail   = [][2]string{{"weather", "weather"}, {"uptime", "uptime"}, {"datetime", "datetime"}}
	line2Left   = [][2]string{{"forge", "forge"}, {"git", "git"}, {"github", "github"}, {"kubernetes", "kubernetes"}, {"terraform", "terraform"}, {"cloud", "cloud"}, {"cloudstatus", "cloudstatus"}}
	line2Right  = [][2]string{{"hostname", "hostname"}, {"external-ip", "externalip"}, {"ssh", "ssh"}, {"netspeed", "netspeed"}, {"ping", "ping"}, {"cpu", "cpu"}, {"loadavg", "loadavg"}, {"mem", "memory"}, {"swap", "swap"}, {"disk", "disk"}, {"gpu", "gpu"}}
	elementOff  = map[string]bool{"external-ip": true, "weather": true, "ping": true, "github": true, "cloudstatus": true}
)

// SegmentNames is status.segments: the aibox, PowerKit and provider segments.
func SegmentNames() []string {
	names := []string{"session", "windows"}
	for _, m := range metricOrder {
		names = append(names, m[1])
	}
	for _, g := range [][][2]string{line1Tail, line2Left, line2Right} {
		for _, e := range g {
			names = append(names, e[1])
		}
	}
	for _, p := range providerIDs {
		names = append(names, "modelstatus_"+p)
	}
	return names
}

func validSegment(s string) bool {
	for _, n := range SegmentNames() {
		if n == s {
			return true
		}
	}
	return false
}

func (c config) element(name string) bool {
	return c.boolean(!elementOff[name], "status", "elements", name)
}

func resolveStatusLayout(cfg Config, processkit bool) StatusLayout {
	c := cfg.c
	lay := func(key string, def func() []string) []string {
		if c.has("status", "layout", key) {
			return c.strs([]string{}, "status", "layout", key)
		}
		return def()
	}
	pick := func(rows [][2]string) func() []string {
		return func() []string {
			out := []string{}
			for _, r := range rows {
				if c.element(r[0]) {
					out = append(out, r[1])
				}
			}
			return out
		}
	}
	right1 := func() []string {
		out := []string{}
		if c.element("aibox") {
			for _, m := range metricOrder {
				on := c.boolean(true, "status", "elements", "aibox-metrics", m[0])
				if (m[0] == "mcp" || m[0] == "mig") && !processkit {
					on = false
				}
				if on {
					out = append(out, m[1])
				}
			}
		}
		if c.boolean(false, "status", "model_providers", "enabled") {
			configured := map[string]bool{}
			for _, p := range providerEntries(c) {
				configured[p["provider"].(string)] = true
			}
			for _, id := range providerIDs {
				if configured[id] {
					out = append(out, "modelstatus_"+id)
				}
			}
		}
		for _, r := range line1Tail {
			if c.element(r[0]) {
				out = append(out, r[1])
			}
		}
		return out
	}
	return StatusLayout{
		Line1Left:  lay("line1-left", func() []string { return []string{"session", "windows"} }),
		Line1Right: lay("line1-right", right1),
		Line2Left:  lay("line2-left", pick(line2Left)),
		Line2Right: lay("line2-right", pick(line2Right)),
	}
}

func providerEntries(c config) []map[string]any {
	l, _ := c.m("status", "model_providers")["providers"].([]any)
	out := []map[string]any{}
	for _, e := range l {
		out = append(out, e.(map[string]any))
	}
	return out
}

// DefaultStatusURL is the v0 default status endpoint of a provider
// (fixtures/status/provider-urls.json); "" where the provider has none.
func DefaultStatusURL(provider string) string { return defaultStatusURL[provider] }

var defaultStatusURL = map[string]string{
	"openai": "https://status.openai.com/api/v2/summary.json", "anthropic": "https://status.claude.com/api/v2/summary.json",
	"google": "https://status.cloud.google.com/incidents.json", "mistral": "https://status.mistral.ai/api/v2/summary.json",
	"deepseek": "https://status.deepseek.com/api/v2/summary.json", "cohere": "https://status.cohere.com/api/v2/summary.json",
}

func join(l []string) string { return strings.Join(l, ",") }
