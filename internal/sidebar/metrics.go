package sidebar

import (
	"encoding/json"
	"math"
	"regexp"
	"strconv"
	"strings"
)

// Record is a decoded metrics record (a JSON object); numbers are json.Number so that an integer stays an integer.
type Record = map[string]any

// PinEntry is the pins.json entry of one source: the verified major.minor and a status per metric.
type PinEntry struct {
	VerifiedVersion string
	Metrics         map[string]string
}

// Pins maps a source to its entry.
type Pins map[string]PinEntry

// Status is the pin status of a metric ("unverified" where unknown).
func (p Pins) Status(src, metric string) string {
	if s, ok := p[src].Metrics[metric]; ok {
		return s
	}
	return "unverified"
}

// Metric is a metric of the snapshot (schemas/sidebar-snapshot.schema.json).
type Metric struct {
	Status     string
	Reason     string // "" where available
	Source     string // "" is null
	ObservedAt string // "" is null
	Age        int64
	Stale      bool
	Value      *MetricValue
}

// MetricValue holds the value of an available metric: usedTokens/windowTokens for the context, resetsAt for an allowance.
type MetricValue struct {
	UsedTokens      int64
	WindowTokens    int64
	UsedPercent     int64
	ResetsAt        string
	ResetsInSeconds int64
	Allowance       bool
}

// Available reports whether the metric holds a value.
func (m Metric) Available() bool { return m.Status == "available" }

// MarshalJSON writes the member sets of the two variants of the schema.
func (m Metric) MarshalJSON() ([]byte, error) {
	src := any(nil)
	if m.Source != "" {
		src = m.Source
	}
	if !m.Available() {
		return json.Marshal(map[string]any{"status": "unavailable", "reason": m.Reason, "source": src, "observedAt": nil, "ageSeconds": nil, "stale": false})
	}
	var value any
	if m.Value.Allowance {
		value = map[string]any{"usedPercent": m.Value.UsedPercent, "resetsAt": m.Value.ResetsAt, "resetsInSeconds": m.Value.ResetsInSeconds}
	} else {
		value = map[string]any{"usedTokens": m.Value.UsedTokens, "windowTokens": m.Value.WindowTokens, "usedPercent": m.Value.UsedPercent}
	}
	return json.Marshal(map[string]any{"status": "available", "value": value, "source": src, "observedAt": m.ObservedAt, "ageSeconds": m.Age, "stale": m.Stale, "reason": nil})
}

// UnmarshalJSON reads what MarshalJSON writes (used by redraw tests and by the once consumers).
func (m *Metric) UnmarshalJSON(data []byte) error {
	var raw struct {
		Status     string         `json:"status"`
		Reason     *string        `json:"reason"`
		Source     *string        `json:"source"`
		ObservedAt *string        `json:"observedAt"`
		Age        *int64         `json:"ageSeconds"`
		Stale      bool           `json:"stale"`
		Value      map[string]any `json:"value"`
	}
	if err := json.Unmarshal(data, &raw); err != nil {
		return err
	}
	*m = Metric{Status: raw.Status, Stale: raw.Stale}
	if raw.Reason != nil {
		m.Reason = *raw.Reason
	}
	if raw.Source != nil {
		m.Source = *raw.Source
	}
	if raw.ObservedAt != nil {
		m.ObservedAt = *raw.ObservedAt
	}
	if raw.Age != nil {
		m.Age = *raw.Age
	}
	if raw.Value != nil {
		v := &MetricValue{}
		num := func(k string) int64 { f, _ := raw.Value[k].(float64); return int64(f) }
		if s, ok := raw.Value["resetsAt"].(string); ok {
			v.Allowance, v.ResetsAt = true, s
			v.ResetsInSeconds = num("resetsInSeconds")
		} else {
			v.UsedTokens, v.WindowTokens = num("usedTokens"), num("windowTokens")
		}
		v.UsedPercent = num("usedPercent")
		m.Value = v
	}
	return nil
}

func unavailable(reason, src string) Metric {
	return Metric{Status: "unavailable", Reason: reason, Source: src}
}

// PctHalfUp is the context ratio: floor(x + 0.5).
func PctHalfUp(x float64) int64 { return int64(math.Floor(x + 0.5)) }

// PctDown is the allowance: floor(x), so that 99.5 never shows as 100.
func PctDown(x float64) int64 { return int64(math.Floor(x)) }

var (
	versionRe = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)
	intRe     = regexp.MustCompile(`^-?[0-9]+$`)
)

// recInt reads a JSON integer of a decoded record the way the reference model does: an integer token (no fraction,
// no exponent) with 0 <= v < 10^12.
func recInt(v any) (int64, bool) {
	n, ok := v.(json.Number)
	if !ok || !intRe.MatchString(n.String()) {
		return 0, false
	}
	i, err := strconv.ParseInt(n.String(), 10, 64)
	if err != nil || i < 0 || i >= 1e12 {
		return 0, false
	}
	return i, true
}

func recNum(v any, lo, hi float64) (float64, bool) {
	n, ok := v.(json.Number)
	if !ok {
		return 0, false
	}
	f, err := n.Float64()
	if err != nil || f < lo || f > hi || math.IsNaN(f) {
		return 0, false
	}
	return f, true
}

// Pane identifies the pane a session metric is asked for.
type Pane struct {
	PaneID    string
	ServerPid int
}

// EvaluateMetric evaluates one metric by the evaluation order of the reference model (SB-031). record is nil where no
// file exists; pane is nil for an account metric.
func EvaluateMetric(name, harness string, record Record, pins Pins, now int64, pane *Pane) Metric {
	info := Metrics[name]
	src := Harnesses[harness].MetricsSrc
	provides := false
	for _, n := range SourceProvides[src] {
		provides = provides || n == name
	}
	if src == "" || !provides {
		return unavailable("no_source", "")
	}
	if pins.Status(src, name) != "verified" {
		return unavailable("source_not_qualified", src)
	}
	if record == nil {
		return unavailable("not_configured", src)
	}
	str := func(k string) string { s, _ := record[k].(string); return s }
	_, hasPV := record["providerVersion"]
	mets, isMap := record["metrics"].(map[string]any)
	observedAt := str("observedAt")
	ok := str("schemaVersion") == MetricsSchema && str("source") == src && str("harness") == harness && str("scope") == info.Scope &&
		isMap && hasPV && isoRe.MatchString(observedAt)
	if ok && info.Scope == "session" {
		pid, _ := record["tmuxServerPid"].(json.Number)
		ok = pane != nil && str("paneId") == pane.PaneID && pid.String() == strconv.Itoa(pane.ServerPid)
		if !ok {
			return unavailable("not_configured", src)
		}
	}
	if !ok {
		return unavailable("invalid_record", src)
	}
	pv, _ := record["providerVersion"].(string)
	if !(versionRe.MatchString(pv) && majorMinor(pv) == pins[src].VerifiedVersion) {
		return unavailable("version_not_qualified", src)
	}
	obs, _ := ParseTS(observedAt)
	if obs > now+SkewSeconds {
		return unavailable("clock_skew", src)
	}
	age := now - obs
	if age < 0 {
		age = 0
	}
	if age > MetricExpireSeconds {
		return unavailable("expired", src)
	}
	v, present := mets[name]
	if !present || v == nil {
		return unavailable("not_provided", src)
	}
	obj, _ := v.(map[string]any)
	var value MetricValue
	if name == "context" {
		used, uok := recInt(obj["usedTokens"])
		win, wok := recInt(obj["windowTokens"])
		if obj == nil || !uok || !wok || win <= 0 {
			return unavailable("invalid_record", src)
		}
		p := PctHalfUp(100 * float64(used) / float64(win))
		if p > 100 {
			p = 100
		}
		value = MetricValue{UsedTokens: used, WindowTokens: win, UsedPercent: p}
	} else {
		pc, pok := recNum(obj["usedPercent"], 0, 100)
		rs, _ := obj["resetsAt"].(string)
		if obj == nil || !pok || !isoRe.MatchString(rs) {
			return unavailable("invalid_record", src)
		}
		rst, _ := ParseTS(rs)
		if rst <= now {
			return unavailable("window_reset", src)
		}
		p := PctDown(pc)
		if p > 100 {
			p = 100
		}
		value = MetricValue{Allowance: true, UsedPercent: p, ResetsAt: rs, ResetsInSeconds: rst - now}
	}
	return Metric{Status: "available", Source: src, ObservedAt: observedAt, Age: age, Stale: age > MetricStaleSeconds, Value: &value}
}

func majorMinor(v string) string {
	p := strings.SplitN(v, ".", 3)
	return p[0] + "." + p[1]
}
