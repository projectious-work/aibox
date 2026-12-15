package status

import (
	"context"
	"encoding/json"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// DefaultURLs are the default status URLs of the 16 providers
// (fixtures/status/provider-urls.json, the v0 values).
var DefaultURLs = map[string]string{
	"openai": "https://status.openai.com/api/v2/summary.json", "anthropic": "https://status.claude.com/api/v2/summary.json",
	"google": "https://status.cloud.google.com/incidents.json", "mistral": "https://status.mistral.ai/api/v2/summary.json",
	"deepseek": "https://status.deepseek.com/api/v2/summary.json", "cohere": "https://status.cohere.com/api/v2/summary.json",
}

// ProviderIDs are the 16 providers of status.segments.providers, in order.
var ProviderIDs = []string{"openai", "anthropic", "google", "mistral", "deepseek", "cohere", "xai", "alibaba", "aws", "meta", "microsoft", "minimax", "moonshot", "nvidia", "xiaomi", "zai"}

// Provider states (status.providers.states).
const (
	OK       = "ok"
	Degraded = "degraded"
	Outage   = "outage"
	Unknown  = "unknown"
)

// ProviderConfig is the polling configuration of one provider, read from the
// @powerkit_plugin_modelstatus_<p>_* options of the server.
type ProviderConfig struct {
	ID                       string
	URL                      string
	CacheTTL, Timeout        int
	Checks                   []string
	Overall, Models, Harness []string
}

// Store keeps the last poll of a provider between two invocations. The
// production store is the tmux server (user options), so that aibox-status
// writes nothing but its output (TW-114, TW-116).
type Store interface {
	Get(provider string) (state string, at int64, ok bool)
	Put(provider, state string, at int64)
}

// Poller polls a provider at most once per cache TTL.
type Poller struct {
	Store  Store
	Now    func() time.Time
	Client *http.Client
}

// State returns the cached state within the TTL and otherwise polls; a failed
// poll is unknown, never ok (TW-116).
func (p Poller) State(c ProviderConfig) string {
	now := p.Now().Unix()
	if st, at, ok := p.Store.Get(c.ID); ok && c.CacheTTL > 0 && now-at < int64(c.CacheTTL) && now >= at {
		return st
	}
	state := p.poll(c)
	p.Store.Put(c.ID, state, now)
	return state
}

func (p Poller) poll(c ProviderConfig) string {
	u, err := url.Parse(c.URL)
	if err != nil || (u.Scheme != "https" && u.Scheme != "http") || u.Host == "" {
		return Unknown
	}
	timeout := time.Duration(c.Timeout) * time.Second
	if timeout <= 0 {
		timeout = 3 * time.Second
	}
	client := p.Client
	if client == nil {
		client = &http.Client{}
	}
	hc := *client
	hc.Timeout = timeout
	// only the status URL is contacted: a redirect is a failed poll
	hc.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, c.URL, nil)
	if err != nil {
		return Unknown
	}
	req.Header.Set("User-Agent", "aibox-status")
	seam.Trace("connect", c.URL)
	resp, err := hc.Do(req)
	if err != nil {
		return Unknown
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return Unknown
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return Unknown
	}
	return Interpret(body, c)
}

func worse(a, b string) string {
	rank := map[string]int{OK: 0, Unknown: 1, Degraded: 2, Outage: 3}
	if rank[b] > rank[a] {
		return b
	}
	return a
}

func componentState(s string) string {
	switch s {
	case "operational":
		return OK
	case "degraded_performance", "partial_outage", "under_maintenance":
		return Degraded
	case "major_outage":
		return Outage
	}
	return Unknown
}

func indicatorState(s string) string {
	switch s {
	case "none":
		return OK
	case "minor", "maintenance":
		return Degraded
	case "major", "critical":
		return Outage
	}
	return Unknown
}

func filtered(components []struct{ Name, Status string }, names []string) string {
	state, seen := OK, false
	for _, c := range components {
		if len(names) > 0 {
			found := false
			for _, n := range names {
				if n == c.Name {
					found = true
				}
			}
			if !found {
				continue
			}
		}
		seen = true
		state = worse(state, componentState(c.Status))
	}
	if !seen {
		return Unknown
	}
	return state
}

// Interpret reduces a status document to a state: the Statuspage summary
// format (status.indicator, components) and the Google incidents list; the
// worst of the configured checks wins.
func Interpret(body []byte, c ProviderConfig) string {
	var summary struct {
		Status struct {
			Indicator string `json:"indicator"`
		} `json:"status"`
		Components []struct{ Name, Status string } `json:"components"`
	}
	if err := json.Unmarshal(body, &summary); err == nil && (summary.Status.Indicator != "" || summary.Components != nil) {
		checks := c.Checks
		if len(checks) == 0 {
			checks = []string{"overall", "models", "harness"}
		}
		state, any := OK, false
		for _, check := range checks {
			switch check {
			case "overall":
				any = true
				if len(c.Overall) > 0 {
					state = worse(state, filtered(summary.Components, c.Overall))
				} else {
					state = worse(state, indicatorState(summary.Status.Indicator))
				}
			case "models":
				if len(c.Models) > 0 {
					any = true
					state = worse(state, filtered(summary.Components, c.Models))
				}
			case "harness":
				if len(c.Harness) > 0 {
					any = true
					state = worse(state, filtered(summary.Components, c.Harness))
				}
			}
		}
		if any {
			return state
		}
		return Unknown
	}
	var incidents []struct {
		End      json.RawMessage `json:"end"`
		Severity string          `json:"severity"`
	}
	if err := json.Unmarshal(body, &incidents); err == nil {
		state := OK
		for _, in := range incidents {
			if len(in.End) == 0 || string(in.End) == "null" || string(in.End) == `""` {
				if in.Severity == "high" {
					state = worse(state, Outage)
				} else {
					state = worse(state, Degraded)
				}
			}
		}
		return state
	}
	return Unknown
}

// Health maps a provider state to the plugin health.
func Health(state string) string {
	switch state {
	case OK:
		return "ok"
	case Degraded:
		return "warning"
	case Outage:
		return "error"
	}
	return "info"
}

// ProviderPlugin builds the plugin object of a provider segment.
func ProviderPlugin(id, label string, state string) PluginJSON {
	return PluginJSON{Name: "modelstatus_" + id, Value: state, Health: Health(state), Icon: label, Degraded: state == Degraded || state == Outage}
}

// SplitList splits a comma list option.
func SplitList(s string) []string {
	var out []string
	for _, p := range strings.Split(s, ",") {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

// Atoi parses a positive option, returning def where it is not one.
func Atoi(s string, def int) int {
	if n, err := strconv.Atoi(strings.TrimSpace(s)); err == nil && n > 0 {
		return n
	}
	return def
}
