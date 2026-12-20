package sidebar

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

const fixtures = "../../docs/specs/harness-sidebar/v2/fixtures"

// load decodes a fixture file with numbers kept as written.
func load(t *testing.T, rel string) map[string]any {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(fixtures, rel))
	if err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var v map[string]any
	if err := dec.Decode(&v); err != nil {
		t.Fatalf("%s: %v", rel, err)
	}
	return v
}

// canon converts any value to the generic JSON form for comparison.
func canon(t *testing.T, v any) any {
	t.Helper()
	data, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var out any
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func decodeInto(t *testing.T, v any, into any) {
	t.Helper()
	data, _ := json.Marshal(v)
	if err := json.Unmarshal(data, into); err != nil {
		t.Fatal(err)
	}
}

func cases(t *testing.T, doc map[string]any) []map[string]any {
	var out []map[string]any
	for _, c := range doc["cases"].([]any) {
		out = append(out, c.(map[string]any))
	}
	return out
}

func expect(t *testing.T, id string, got, want any) {
	t.Helper()
	if !reflect.DeepEqual(got, want) {
		g, _ := json.MarshalIndent(got, "", " ")
		w, _ := json.MarshalIndent(want, "", " ")
		t.Errorf("%s differs\n got: %s\nwant: %s", id, g, w)
	}
}

func goldenOf(t *testing.T, rel string) map[string]any {
	return load(t, rel)
}

func TestListingGolden(t *testing.T) {
	golden := goldenOf(t, "listing/cases.golden.json")
	for _, c := range cases(t, load(t, "listing/cases.json")) {
		id := c["id"].(string)
		expect(t, id, canon(t, ParseListing(c["text"].(string))), canon(t, golden[id]))
	}
}

func TestStateGolden(t *testing.T) {
	golden := goldenOf(t, "state/cases.golden.json")
	for _, c := range cases(t, load(t, "state/cases.json")) {
		id := c["id"].(string)
		var row Row
		decodeInto(t, c["row"], &row)
		now, _ := c["now"].(json.Number).Int64()
		expect(t, id, canon(t, DeriveState(row, now)), canon(t, golden[id]))
	}
}

// pinsOf reads the pin of a fixture: a status string for every metric, or {verifiedVersion, metrics}.
func pinsOf(t *testing.T, v any) Pins {
	if s, ok := v.(string); ok {
		return Pins{SourceClaude: {VerifiedVersion: "2.1", Metrics: map[string]string{"context": s, "fiveHour": s, "weekly": s}}}
	}
	var p struct {
		VerifiedVersion string            `json:"verifiedVersion"`
		Metrics         map[string]string `json:"metrics"`
	}
	decodeInto(t, v, &p)
	return Pins{SourceClaude: {VerifiedVersion: p.VerifiedVersion, Metrics: p.Metrics}}
}

func recordOf(v any) Record {
	if m, ok := v.(map[string]any); ok {
		return m
	}
	return nil
}

func TestMetricsGolden(t *testing.T) {
	golden := goldenOf(t, "metrics/cases.golden.json")
	for _, c := range cases(t, load(t, "metrics/cases.json")) {
		id := c["id"].(string)
		var pane *Pane
		if p, ok := c["pane"].(map[string]any); ok {
			pid, _ := p["serverPid"].(json.Number).Int64()
			pane = &Pane{PaneID: p["paneId"].(string), ServerPid: int(pid)}
		}
		now, _ := c["now"].(json.Number).Int64()
		m := EvaluateMetric(c["metric"].(string), c["harness"].(string), recordOf(c["record"]), pinsOf(t, c["pin"]), now, pane)
		expect(t, id, canon(t, m), canon(t, golden[id]))
	}
}

func TestIngestGolden(t *testing.T) {
	doc := load(t, "ingest/cases.json")
	golden := goldenOf(t, "ingest/cases.golden.json")
	now, _ := doc["now"].(json.Number).Int64()
	source := doc["source"].(string)
	for _, c := range cases(t, doc) {
		id := c["id"].(string)
		var payload any
		var refused *IngestResult
		switch {
		case c["pad"] != nil:
			n, _ := c["pad"].(json.Number).Int64()
			p, why := ParsePayload([]byte(`{"pad":"` + strings.Repeat("a", int(n)) + `"}`))
			payload = p
			if why != "" {
				r := refusedResult(why)
				refused = &r
			}
		case c["text"] != nil:
			p, why := ParsePayload([]byte(c["text"].(string)))
			payload = p
			if why != "" {
				r := refusedResult(why)
				refused = &r
			}
		default:
			payload = c["payload"]
		}
		var res IngestResult
		if refused != nil {
			res = *refused
		} else {
			env := IngestEnv{}
			if e, ok := c["env"].(map[string]any); ok {
				if s, ok := e["paneId"].(string); ok {
					env.PaneID = s
				}
				if n, ok := e["tmuxServerPid"].(json.Number); ok {
					pid, _ := n.Int64()
					env.ServerPid = int(pid)
				}
			}
			existing := map[string]Record{}
			if e, ok := c["existing"].(map[string]any); ok {
				for k, v := range e {
					existing[k] = v.(map[string]any)
				}
			}
			res = Ingest(source, payload, env, now, existing)
		}
		expect(t, id, canon(t, res), canon(t, golden["cases"].(map[string]any)[id]))
	}
	merge := golden["accountMerge"].(map[string]any)
	for _, c := range doc["accountMerge"].([]any) {
		cc := c.(map[string]any)
		id := cc["id"].(string)
		var newRec OutRecord
		decodeInto(t, cc["new"], &newRec)
		want := cc["new"]
		if !MergeAccount(recordOf(cc["existing"]), &newRec, now) {
			want = cc["existing"]
		}
		expect(t, "merge/"+id, canon(t, want), canon(t, merge[id]))
	}
}

func TestSettingsGolden(t *testing.T) {
	golden := goldenOf(t, "settings/cases.golden.json")
	for _, c := range cases(t, load(t, "settings/cases.json")) {
		id := c["id"].(string)
		def, _ := c["definition"].(map[string]any)
		expect(t, id, canon(t, ResolveSettings(def)), canon(t, golden[id]))
	}
}

func TestLayoutGolden(t *testing.T) {
	golden := goldenOf(t, "layout/cases.golden.json")
	for _, c := range cases(t, load(t, "layout/cases.json")) {
		id := c["id"].(string)
		n := func(k string) int { v, _ := c[k].(json.Number).Int64(); return int(v) }
		expect(t, id, canon(t, ResolveLayout(c["desired"].(string), n("configured"), n("windowWidth"), n("windowHeight"))), canon(t, golden[id]))
	}
}

func snapshotInput(t *testing.T, c map[string]any) SnapshotInput {
	in := SnapshotInput{CollectionOK: true, Records: map[string]Record{}, Settings: DefaultSettings()}
	in.Now, _ = c["now"].(json.Number).Int64()
	in.Pins = pinsOf(t, c["pins"].(map[string]any)[SourceClaude])
	decodeInto(t, c["panes"], &in.Panes)
	if r, ok := c["records"].(map[string]any); ok {
		for k, v := range r {
			in.Records[k] = v.(map[string]any)
		}
	}
	if s, ok := c["settings"].(map[string]any); ok {
		in.Settings = ResolveSettings(map[string]any{"customizations": map[string]any{"aibox": map[string]any{"workspace": map[string]any{"sidebar": s}}}}).Settings.copy()
	}
	if b, ok := c["collectionOk"].(bool); ok {
		in.CollectionOK = b
	}
	if n, ok := c["collectionAgeSeconds"].(json.Number); ok {
		in.CollectionAge, _ = n.Int64()
	}
	return in
}

func (s *Settings) copy() Settings { return *s }

func builtSnapshots(t *testing.T) map[string]Snapshot {
	out := map[string]Snapshot{}
	for _, c := range cases(t, load(t, "snapshot/cases.json")) {
		out[c["id"].(string)] = BuildSnapshot(snapshotInput(t, c))
	}
	return out
}

func TestSnapshotGolden(t *testing.T) {
	golden := goldenOf(t, "snapshot/cases.golden.json")
	for id, s := range builtSnapshots(t) {
		expect(t, id, canon(t, s), canon(t, golden[id]))
	}
}

func TestRenderGolden(t *testing.T) {
	snaps := builtSnapshots(t)
	golden := goldenOf(t, "render/cases.golden.json")
	for _, c := range cases(t, load(t, "render/cases.json")) {
		id := c["id"].(string)
		n := func(k string) int { v, _ := c[k].(json.Number).Int64(); return int(v) }
		lines := Render(snaps[c["snapshot"].(string)], n("width"), n("height"), c["color"].(bool), n("selected"))
		expect(t, id, canon(t, lines), canon(t, golden[id]))
	}
}

func TestRedrawGolden(t *testing.T) {
	snaps := builtSnapshots(t)
	golden := goldenOf(t, "redraw/cases.golden.json")
	for _, c := range cases(t, load(t, "redraw/cases.json")) {
		id := c["id"].(string)
		n := func(k string) int { v, _ := c[k].(json.Number).Int64(); return int(v) }
		now, _ := c["now"].(json.Number).Int64()
		r := Redraw(snaps[c["snapshot"].(string)], now)
		got := map[string]any{"snapshot": r, "lines": Render(r, n("width"), n("height"), false, 0)}
		expect(t, id, canon(t, got), canon(t, golden[id]))
	}
}
