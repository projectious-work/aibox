package sidebar

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"reflect"
	"regexp"
	"strconv"
	"strings"
)

// Payload limits of sources.claude-statusline.grammar.
const (
	PayloadMaxBytes = 1048576
	PayloadMaxDepth = 64
)

var tokenIntRe = regexp.MustCompile(`^(0|[1-9][0-9]{0,11})$`)

// ParsePayload parses a status-line document by the grammar of SB-041: at most PayloadMaxBytes bytes, depth
// PayloadMaxDepth, no duplicate member name, numbers kept as written (json.Number), no NaN or Infinity. The reason is
// "too_large" or "invalid_json" where the document is refused.
func ParsePayload(raw []byte) (any, string) {
	if len(raw) > PayloadMaxBytes {
		return nil, "too_large"
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	v, err := parseValue(dec, 1)
	if err != nil {
		return nil, "invalid_json"
	}
	if _, err := dec.Token(); !errors.Is(err, io.EOF) {
		return nil, "invalid_json"
	}
	return v, ""
}

var errGrammar = errors.New("grammar")

func parseValue(dec *json.Decoder, level int) (any, error) {
	if level > PayloadMaxDepth {
		return nil, errGrammar
	}
	tok, err := dec.Token()
	if err != nil {
		return nil, err
	}
	d, isDelim := tok.(json.Delim)
	if !isDelim {
		return tok, nil
	}
	switch d {
	case '{':
		obj := map[string]any{}
		for dec.More() {
			kt, err := dec.Token()
			if err != nil {
				return nil, err
			}
			key, ok := kt.(string)
			if !ok {
				return nil, errGrammar
			}
			if _, dup := obj[key]; dup {
				return nil, errGrammar
			}
			val, err := parseValue(dec, level+1)
			if err != nil {
				return nil, err
			}
			obj[key] = val
		}
		if _, err := dec.Token(); err != nil {
			return nil, err
		}
		return obj, nil
	case '[':
		arr := []any{}
		for dec.More() {
			val, err := parseValue(dec, level+1)
			if err != nil {
				return nil, err
			}
			arr = append(arr, val)
		}
		if _, err := dec.Token(); err != nil {
			return nil, err
		}
		return arr, nil
	}
	return nil, errGrammar
}

// pointer reads a JSON pointer of the fixed list of the source; nil where absent.
func pointer(doc any, path string) any {
	cur := doc
	for _, p := range strings.Split(strings.Trim(path, "/"), "/") {
		m, ok := cur.(map[string]any)
		if !ok {
			return nil
		}
		if cur, ok = m[p]; !ok {
			return nil
		}
	}
	return cur
}

func isoNumber(v any, lo, hi float64) (json.Number, float64, bool) {
	n, ok := v.(json.Number)
	if !ok {
		return "", 0, false
	}
	f, err := n.Float64()
	if err != nil || f < lo || f > hi {
		return "", 0, false
	}
	return n, f, true
}

// tokenInt reads an integer token of the grammar: 0|[1-9][0-9]{0,11}, no sign, fraction or exponent.
func tokenInt(v any) (int64, bool) {
	n, ok := v.(json.Number)
	if !ok || !tokenIntRe.MatchString(n.String()) {
		return 0, false
	}
	i, err := strconv.ParseInt(n.String(), 10, 64)
	return i, err == nil
}

// ProviderVersion reads /version: a string x.y.z of at most 32 bytes, else "" (stored as null).
func ProviderVersion(doc any) string {
	s, ok := pointer(doc, "/version").(string)
	if ok && len(s) <= 32 && versionRe.MatchString(s) {
		return s
	}
	return ""
}

// OutRecord is a record as it is written (schemas/metrics-record.schema.json).
type OutRecord struct {
	SchemaVersion   string         `json:"schemaVersion"`
	Source          string         `json:"source"`
	Harness         string         `json:"harness"`
	Scope           string         `json:"scope"`
	PaneID          string         `json:"paneId,omitempty"`
	TmuxServerPid   int            `json:"tmuxServerPid,omitempty"`
	ObservedAt      string         `json:"observedAt"`
	ProviderVersion *string        `json:"providerVersion"`
	Metrics         map[string]any `json:"metrics"`
}

// IngestEnv is what ingest knows of its pane (SB-043): empty PaneID or ServerPid <= 0 where TMUX_PANE or TMUX is unusable.
type IngestEnv struct {
	PaneID    string
	ServerPid int
}

// IngestResult is the outcome of the mapping (the golden of fixtures/ingest).
type IngestResult struct {
	Outcome string       `json:"outcome"`
	Reason  *string      `json:"reason"`
	Records []*OutRecord `json:"records"`
	// NoPane is true where session metrics were mapped but dropped for want of a pane (log reason no_pane).
	NoPane bool `json:"-"`
}

func refusedResult(reason string) IngestResult {
	return IngestResult{Outcome: "refused", Reason: &reason, Records: []*OutRecord{}}
}

// Ingest maps a decoded payload to records (SB-041, SB-043). existing holds the records already on disk by scope
// ("session", "account"); it keeps the observedAt of a record whose values and version did not change (SB-033).
func Ingest(source string, payload any, env IngestEnv, now int64, existing map[string]Record) IngestResult {
	if source != SourceClaude {
		return refusedResult("invalid_json")
	}
	doc, ok := payload.(map[string]any)
	if !ok {
		return refusedResult("invalid_json")
	}
	mets := map[string]map[string]any{"session": {}, "account": {}}
	// context
	parts := []any{
		pointer(doc, "/context_window/current_usage/input_tokens"),
		pointer(doc, "/context_window/current_usage/cache_creation_input_tokens"),
		pointer(doc, "/context_window/current_usage/cache_read_input_tokens"),
	}
	win := pointer(doc, "/context_window/context_window_size")
	var sum int64
	all := true
	for _, p := range parts {
		n, ok := tokenInt(p)
		all = all && ok
		sum += n
	}
	if w, wok := tokenInt(win); all && wok && sum > 0 && w >= 1 {
		mets["session"]["context"] = map[string]any{"usedTokens": sum, "windowTokens": w}
	}
	for _, f := range []struct {
		name, pct, reset string
		window           int64
	}{
		{"fiveHour", "/rate_limits/five_hour/used_percentage", "/rate_limits/five_hour/resets_at", 18000},
		{"weekly", "/rate_limits/seven_day/used_percentage", "/rate_limits/seven_day/resets_at", 604800},
	} {
		pc, _, pok := isoNumber(pointer(doc, f.pct), 0, 100)
		rs, rok := tokenInt(pointer(doc, f.reset))
		if pok && rok && now < rs && rs <= now+f.window+SkewSeconds {
			mets["account"][f.name] = map[string]any{"usedPercent": pc, "resetsAt": ISO(rs)}
		}
	}
	var pv *string
	if v := ProviderVersion(doc); v != "" {
		pv = &v
	}
	res := IngestResult{Outcome: "written", Records: []*OutRecord{}}
	for _, scope := range []string{"session", "account"} {
		m := mets[scope]
		if len(m) == 0 {
			continue
		}
		rec := &OutRecord{SchemaVersion: MetricsSchema, Source: source, Harness: claudeHarness, Scope: scope, ObservedAt: ISO(now), ProviderVersion: pv, Metrics: m}
		if scope == "session" {
			if env.PaneID == "" || env.ServerPid <= 0 {
				res.NoPane = true
				continue
			}
			rec.PaneID, rec.TmuxServerPid = env.PaneID, env.ServerPid
		}
		if old := existing[scope]; old != nil && !aheadOfClock(old, now) && sameValues(old, rec) {
			if s, ok := old["observedAt"].(string); ok {
				rec.ObservedAt = s // SB-033: observedAt is the last change, never the last receipt
			}
		}
		res.Records = append(res.Records, rec)
	}
	if len(res.Records) == 0 {
		reason := "no_mapped_field"
		return IngestResult{Outcome: "nothing", Reason: &reason, Records: []*OutRecord{}, NoPane: res.NoPane}
	}
	return res
}

// claudeHarness is the harness of the source claude-statusline.
const claudeHarness = "claude"

// normalize converts a value to the generic JSON form (float64 numbers) for comparison.
func normalize(v any) any {
	data, err := json.Marshal(v)
	if err != nil {
		return nil
	}
	var out any
	_ = json.Unmarshal(data, &out)
	return out
}

func sameValues(old Record, rec *OutRecord) bool {
	oldPV, _ := old["providerVersion"].(string)
	newPV := ""
	if rec.ProviderVersion != nil {
		newPV = *rec.ProviderVersion
	}
	if _, has := old["providerVersion"]; !has || oldPV != newPV {
		return false
	}
	if old["paneId"] != nil || rec.PaneID != "" {
		if p, _ := old["paneId"].(string); p != rec.PaneID {
			return false
		}
	}
	return reflect.DeepEqual(normalize(old["metrics"]), normalize(rec.Metrics))
}

// aheadOfClock tells whether a record is dated more than SkewSeconds after the time of receipt: such a record is ignored
// as if it did not exist (records.futureRecord, SB-045), so that a clock that was once ahead blocks no later update.
func aheadOfClock(r Record, now int64) bool {
	s, _ := r["observedAt"].(string)
	ts, ok := ParseTS(s)
	return ok && ts > now+SkewSeconds
}

// MergeAccount keeps the existing account record where it is newer than the new one (SB-045); an equal or later
// observation replaces it. The returned bool is true where the new record wins.
func MergeAccount(existing Record, rec *OutRecord, now int64) bool {
	if existing == nil || aheadOfClock(existing, now) {
		return true
	}
	if s, ok := existing["observedAt"].(string); ok && s > rec.ObservedAt {
		return false
	}
	return true
}
