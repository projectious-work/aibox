package sidebar

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

// Thresholds are written as literals on purpose: a changed constant of the contract (freshness.*) must fail a test.

func TestRedrawEndsAnAllowanceAtItsResetTime(t *testing.T) { // mutant V02
	m := Metric{Status: "available", Source: SourceClaude, ObservedAt: "2026-11-30T00:53:20Z", Value: &MetricValue{Allowance: true, UsedPercent: 5, ResetsAt: "x", ResetsInSeconds: 10}}
	s := Snapshot{GeneratedAt: ISO(1000), Accounts: []Account{{Harness: "claude", FiveHour: m, Weekly: m}}}
	if got := Redraw(s, 1009).Accounts[0].FiveHour; !got.Available() || got.Value.ResetsInSeconds != 1 {
		t.Fatalf("9 seconds later the allowance has 1 second left: %+v", got)
	}
	for _, d := range []int64{10, 11} {
		got := Redraw(s, 1000+d).Accounts[0]
		if got.FiveHour.Available() || got.FiveHour.Reason != "window_reset" || got.Weekly.Reason != "window_reset" {
			t.Fatalf("%d seconds later the allowance has reset: %+v", d, got)
		}
	}
}

func TestFreshnessBoundariesOfARedraw(t *testing.T) { // mutant V06 and its neighbours
	age := int64(0)
	ctx := Metric{Status: "available", Source: SourceClaude, Value: &MetricValue{UsedTokens: 1, WindowTokens: 2, UsedPercent: 50}}
	row := HarnessRow{PaneID: "%1", State: "working", AgeSeconds: &age, Metrics: HarnessMetrics{Context: ctx}}
	s := Snapshot{GeneratedAt: ISO(1000), Harnesses: []HarnessRow{row}}
	type at struct {
		delta                                           int64
		collStale, rowStale, metricStale, metricExpired bool
	}
	for _, c := range []at{
		{10, false, false, false, false}, {11, true, false, false, false},
		{300, true, false, false, false}, {301, true, false, true, false},
		{600, true, false, true, false}, {601, true, true, true, false},
		{3600, true, true, true, false}, {3601, true, true, false, true},
	} {
		r := Redraw(s, 1000+c.delta)
		h := r.Harnesses[0]
		if r.Collection.Stale != c.collStale || h.Stale != c.rowStale || h.Metrics.Context.Stale != c.metricStale || (h.Metrics.Context.Reason == "expired") != c.metricExpired {
			t.Errorf("delta %d: collection %v row %v metric %v/%q", c.delta, r.Collection.Stale, h.Stale, h.Metrics.Context.Stale, h.Metrics.Context.Reason)
		}
	}
	for _, c := range []struct {
		age   int64
		stale bool
	}{{10, false}, {11, true}} {
		if got := BuildSnapshot(SnapshotInput{Now: 1000, CollectionOK: true, CollectionAge: c.age}).Collection.Stale; got != c.stale {
			t.Errorf("collection age %d stale %v", c.age, got)
		}
	}
}

func TestReadRecordRefusesLinksPipesAndForeignFiles(t *testing.T) { // mutant V12
	dir := t.TempDir()
	good := `{"schemaVersion":"aibox.sidebar-metrics/v1","observedAt":"2026-11-30T00:53:20Z"}`
	os.WriteFile(filepath.Join(dir, "target.json"), []byte(good), 0o600)
	if err := os.Symlink(filepath.Join(dir, "target.json"), filepath.Join(dir, "session-1.json")); err != nil {
		t.Fatal(err)
	}
	if r := ReadRecord(dir, "session-1.json"); r == nil || len(r) != 0 {
		t.Fatalf("a symbolic link must read as an invalid record, got %v", r)
	}
	if err := syscall.Mkfifo(filepath.Join(dir, "session-2.json"), 0o600); err != nil {
		t.Fatal(err)
	}
	done := make(chan Record, 1)
	go func() { done <- ReadRecord(dir, "session-2.json") }()
	select {
	case r := <-done:
		if r == nil || len(r) != 0 {
			t.Fatalf("a named pipe must read as an invalid record, got %v", r)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("reading a named pipe blocks")
	}
	os.WriteFile(filepath.Join(dir, "account-claude.json"), []byte(good), 0o600)
	if os.Getuid() == 0 {
		if err := os.Chown(filepath.Join(dir, "account-claude.json"), 12345, 12345); err != nil {
			t.Fatal(err)
		}
		if r := ReadRecord(dir, "account-claude.json"); r == nil || len(r) != 0 {
			t.Fatalf("a record of another user must read as invalid, got %v", r)
		}
	}
	if r := ReadRecord(dir, "target.json"); r["observedAt"] == nil {
		t.Fatalf("a record of the user is read: %v", r)
	}
}

func TestDirsFixtures(t *testing.T) { // SB-124
	gold := goldenOf(t, "dirs/cases.golden.json")
	for _, c := range cases(t, load(t, "dirs/cases.json")) {
		id := c["id"].(string)
		env := c["env"].(map[string]any)
		d := DirsFrom(func(k string) string { s, _ := env[k].(string); return s })
		want := gold[id].(map[string]any)
		if st, ok := want["state"].(string); ok {
			if !d.Usable() || d.State != st {
				t.Errorf("%s: state %q usable %v, want %q", id, d.State, d.Usable(), st)
			}
		} else if d.Usable() || d.Records() != "" || d.LogFile() != "" {
			t.Errorf("%s: must be refused, got records %q log %q", id, d.Records(), d.LogFile())
		}
	}
}

func TestAloneInWindowFixtures(t *testing.T) { // SB-123
	gold := goldenOf(t, "lastpane/cases.golden.json")
	for _, c := range cases(t, load(t, "lastpane/cases.json")) {
		id := c["id"].(string)
		var rows []Row
		for _, r := range c["rows"].([]any) {
			m := r.(map[string]any)
			d, _ := m["dead"].(json.Number).Int64()
			rows = append(rows, Row{PaneID: m["paneId"].(string), WindowID: m["windowId"].(string), Role: m["role"].(string), Dead: int(d)})
		}
		if got := AloneInWindow(rows, c["paneId"].(string)); got != gold[id].(bool) {
			t.Errorf("%s: %v", id, got)
		}
	}
}

func TestEscapeSemicolonsFixtures(t *testing.T) { // tmux.argumentRule
	gold := goldenOf(t, "tmux/args.golden.json")
	for _, v := range load(t, "tmux/args.json")["values"].([]any) {
		in := v.(string)
		if got := EscapeSemicolons([]string{in})[0]; got != gold[in].(string) {
			t.Errorf("%q written as %q, want %q", in, got, gold[in])
		}
	}
}

func TestRetentionRemovesOldTemporaryFiles(t *testing.T) { // SB-047 (version 2), m11
	dir := t.TempDir()
	now := time.Now().Unix()
	mk := func(name string, ageSeconds int64) {
		p := filepath.Join(dir, name)
		os.WriteFile(p, []byte("x"), 0o600)
		ts := time.Unix(now-ageSeconds, 0)
		os.Chtimes(p, ts, ts)
	}
	mk(".session-3.json.tmp-123456", 4000)
	mk(".account-claude.json.tmp-9", 4000)
	mk(".session-3.json.tmp-654321", 100)
	mk(".other.tmp-1", 4000)
	mk("notes.txt", 4000)
	os.Mkdir(filepath.Join(dir, ".session-4.json.tmp-1"), 0o700)
	if n := Retention(dir, map[string]bool{}, now); n != 2 {
		t.Fatalf("deleted %d, want the two old temporary files", n)
	}
	left, _ := os.ReadDir(dir)
	names := map[string]bool{}
	for _, e := range left {
		names[e.Name()] = true
	}
	for _, keep := range []string{".session-3.json.tmp-654321", ".other.tmp-1", "notes.txt", ".session-4.json.tmp-1"} {
		if !names[keep] {
			t.Errorf("%s must stay", keep)
		}
	}
}

func TestIngestIgnoresARecordAheadOfTheClock(t *testing.T) { // SB-045 version 2, m8
	now := int64(1796000000)
	payload := map[string]any{"version": "2.1.5", "rate_limits": map[string]any{"five_hour": map[string]any{"used_percentage": json.Number("5"), "resets_at": json.Number("1796003000")}}}
	rec := &OutRecord{ObservedAt: ISO(now)}
	for _, c := range []struct {
		ahead int64
		wins  bool
	}{{6, true}, {5, false}, {5 * 365 * 86400, true}} {
		ex := Record{"observedAt": ISO(now + c.ahead)}
		if got := MergeAccount(ex, rec, now); got != c.wins && c.ahead != 0 {
			t.Errorf("existing %d s ahead: new record wins %v, want %v", c.ahead, got, c.wins)
		}
	}
	_ = payload
}

func TestRetentionDeletesNothingThroughALink(t *testing.T) { // m7
	target := t.TempDir()
	name := filepath.Join(target, "session-77.json")
	if err := os.WriteFile(name, []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	old := time.Unix(1, 0)
	if err := os.Chtimes(name, old, old); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(t.TempDir(), "sidebar")
	if err := os.Symlink(target, link); err != nil {
		t.Fatal(err)
	}
	if n := Retention(link, map[string]bool{}, time.Now().Unix()); n != 0 {
		t.Fatalf("%d files deleted through the link", n)
	}
	if _, err := os.Stat(name); err != nil {
		t.Fatal(err)
	}
}

func TestADeepDefinitionIsRefusedNotACrash(t *testing.T) {
	if _, ok := ParseDefinition([]byte(strings.Repeat("[", MaxDefinitionBytes-1))); ok {
		t.Fatal("a definition of a million brackets parsed")
	}
}
