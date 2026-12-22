package sidebar

import (
	"fmt"
)

// Collection is the member `collection` of the snapshot.
type Collection struct {
	OK         bool  `json:"ok"`
	AgeSeconds int64 `json:"ageSeconds"`
	Stale      bool  `json:"stale"`
}

// HarnessMetrics are the session metrics of a row.
type HarnessMetrics struct {
	Context Metric `json:"context"`
	Usage   Metric `json:"usage"`
}

// HarnessRow is a listed harness pane of the snapshot.
type HarnessRow struct {
	PaneID      string         `json:"paneId"`
	Harness     string         `json:"harness"`
	Label       string         `json:"label"`
	Integration string         `json:"integration"`
	State       string         `json:"state"`
	Reason      string         `json:"reason"`
	ObservedAt  *string        `json:"observedAt"`
	AgeSeconds  *int64         `json:"ageSeconds"`
	Stale       bool           `json:"stale"`
	Agent       string         `json:"agent"`
	Message     string         `json:"message"`
	Metrics     HarnessMetrics `json:"metrics"`
	// WindowID is the window of the pane; it is not part of the snapshot.
	WindowID string `json:"-"`
}

// Account is the account-wide section of one harness.
type Account struct {
	Harness  string `json:"harness"`
	FiveHour Metric `json:"fiveHour"`
	Weekly   Metric `json:"weekly"`
}

// SetupSource is a member of setup.sources.
type SetupSource struct {
	ID        string `json:"id"`
	Qualified bool   `json:"qualified"`
}

// Setup is the member `setup` of once --format json (SB-076).
type Setup struct {
	Enabled         bool          `json:"enabled"`
	TerminalFeature bool          `json:"terminalFeature"`
	SnippetIncluded *bool         `json:"snippetIncluded"`
	KeysBound       *bool         `json:"keysBound"`
	Sources         []SetupSource `json:"sources"`
}

// Snapshot is the document of schemas/sidebar-snapshot.schema.json.
type Snapshot struct {
	SchemaVersion string       `json:"schemaVersion"`
	GeneratedAt   string       `json:"generatedAt"`
	Collection    Collection   `json:"collection"`
	Harnesses     []HarnessRow `json:"harnesses"`
	Accounts      []Account    `json:"accounts"`
	HiddenUnknown int          `json:"hiddenUnknown"`
	Setup         *Setup       `json:"setup,omitempty"`
	OmittedRows   int          `json:"omittedRows"`
}

// SnapshotInput is the input of BuildSnapshot (fixtures/snapshot/cases.json).
type SnapshotInput struct {
	Now           int64
	Pins          Pins
	Settings      Settings
	Panes         []Row
	Records       map[string]Record // "session/%1", "account/claude"
	CollectionOK  bool
	CollectionAge int64
}

// BuildSnapshot builds the snapshot of SB-070 to SB-079 from the parsed panes, the records and the clock.
func BuildSnapshot(in SnapshotInput) Snapshot {
	snap := Snapshot{SchemaVersion: SnapshotSchema, GeneratedAt: ISO(in.Now), Harnesses: []HarnessRow{}, Accounts: []Account{}}
	counts := map[string]int{}
	for _, r := range in.Panes {
		st := DeriveState(r, in.Now)
		h, known := Harnesses[r.Harness]
		if st == nil || !known || h.Kind != "container" {
			continue
		}
		if st.State == "unknown" && !in.Settings.ShowUnknown {
			snap.HiddenUnknown++
			continue
		}
		if len(snap.Harnesses) >= MaxRows {
			snap.OmittedRows++
			continue
		}
		counts[r.Harness]++
		label := r.Harness
		if counts[r.Harness] > 1 {
			label = fmt.Sprintf("%s %d", r.Harness, counts[r.Harness])
		}
		pane := &Pane{PaneID: r.PaneID, ServerPid: r.ServerPid}
		sess := in.Records["session/"+r.PaneID]
		snap.Harnesses = append(snap.Harnesses, HarnessRow{
			PaneID: r.PaneID, Harness: r.Harness, Label: label, Integration: h.Integration,
			State: st.State, Reason: st.Reason, ObservedAt: st.ObservedAt, AgeSeconds: st.AgeSeconds, Stale: st.Stale,
			Agent: StripControls(r.Agent, AgentMax), Message: StripControls(r.Message, MessageMax), WindowID: r.WindowID,
			Metrics: HarnessMetrics{
				Context: EvaluateMetric("context", r.Harness, sess, in.Pins, in.Now, pane),
				Usage:   EvaluateMetric("usage", r.Harness, sess, in.Pins, in.Now, pane),
			},
		})
	}
	seen := map[string]bool{}
	for _, h := range snap.Harnesses {
		if seen[h.Harness] {
			continue
		}
		seen[h.Harness] = true
		rec := in.Records["account/"+h.Harness]
		snap.Accounts = append(snap.Accounts, Account{Harness: h.Harness,
			FiveHour: EvaluateMetric("fiveHour", h.Harness, rec, in.Pins, in.Now, nil),
			Weekly:   EvaluateMetric("weekly", h.Harness, rec, in.Pins, in.Now, nil)})
	}
	snap.Collection = Collection{OK: in.CollectionOK, AgeSeconds: in.CollectionAge, Stale: in.CollectionAge > CollectionStaleSeconds}
	return snap
}

func redrawMetric(m Metric, delta int64) Metric {
	if !m.Available() {
		return m
	}
	age := m.Age + delta
	if age > MetricExpireSeconds {
		return unavailable("expired", m.Source)
	}
	m.Age, m.Stale = age, age > MetricStaleSeconds
	if m.Value.Allowance {
		v := *m.Value
		v.ResetsInSeconds -= delta
		if v.ResetsInSeconds <= 0 {
			return unavailable("window_reset", m.Source)
		}
		m.Value = &v
	}
	return m
}

// Redraw returns the last snapshot drawn again at now (SB-068): every age grows by the time since the snapshot, the
// stale flags and expiries follow the same thresholds, and a reset time that has passed ends the allowance.
func Redraw(s Snapshot, now int64) Snapshot {
	then, _ := ParseTS(s.GeneratedAt)
	delta := now - then
	if delta < 0 {
		delta = 0
	}
	out := s
	out.GeneratedAt = ISO(now)
	out.Collection.AgeSeconds += delta
	out.Collection.Stale = out.Collection.AgeSeconds > CollectionStaleSeconds
	out.Harnesses = make([]HarnessRow, len(s.Harnesses))
	for i, h := range s.Harnesses {
		if h.AgeSeconds != nil {
			age := *h.AgeSeconds + delta
			h.AgeSeconds = &age
			h.Stale = h.State == "working" && age > WorkingStaleSeconds
			if h.Stale {
				h.Reason = "stale_working"
			}
		}
		h.Metrics = HarnessMetrics{Context: redrawMetric(h.Metrics.Context, delta), Usage: redrawMetric(h.Metrics.Usage, delta)}
		out.Harnesses[i] = h
	}
	out.Accounts = make([]Account, len(s.Accounts))
	for i, a := range s.Accounts {
		a.FiveHour, a.Weekly = redrawMetric(a.FiveHour, delta), redrawMetric(a.Weekly, delta)
		out.Accounts[i] = a
	}
	return out
}
