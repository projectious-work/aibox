package sidebar

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestWriteReadRecordModes(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "aibox", "sidebar")
	rec := &OutRecord{SchemaVersion: MetricsSchema, Source: SourceClaude, Harness: "claude", Scope: "session", PaneID: "%3", TmuxServerPid: 42,
		ObservedAt: "2026-11-30T00:53:20Z", Metrics: map[string]any{"context": map[string]any{"usedTokens": 1, "windowTokens": 2}}}
	if err := WriteRecord(dir, SessionFile("%3"), rec); err != nil {
		t.Fatal(err)
	}
	fi, _ := os.Stat(dir)
	if fi.Mode().Perm() != 0o700 {
		t.Fatalf("dir mode %v", fi.Mode().Perm())
	}
	fi, _ = os.Stat(filepath.Join(dir, "session-3.json"))
	if fi.Mode().Perm() != 0o600 {
		t.Fatalf("file mode %v", fi.Mode().Perm())
	}
	entries, _ := os.ReadDir(dir)
	if len(entries) != 1 {
		t.Fatalf("leftovers: %v", entries)
	}
	got := ReadRecord(dir, "session-3.json")
	if got["paneId"] != "%3" {
		t.Fatalf("got %v", got)
	}
	if ReadRecord(dir, "session-9.json") != nil {
		t.Fatal("a missing record is nil")
	}
	os.WriteFile(filepath.Join(dir, "session-4.json"), []byte(strings.Repeat("x", RecordMaxBytes+1)), 0o600)
	if r := ReadRecord(dir, "session-4.json"); r == nil || len(r) != 0 {
		t.Fatalf("oversized record must be empty, got %v", r)
	}
}

func TestRetentionDeletesOnlyItsFiles(t *testing.T) {
	dir := t.TempDir()
	write := func(name, observed string) {
		os.WriteFile(filepath.Join(dir, name), []byte(`{"observedAt":"`+observed+`"}`), 0o600)
	}
	now := int64(1796000000)
	old, fresh := ISO(now-4000), ISO(now-100)
	write("session-1.json", old)      // pane absent, old: deleted
	write("session-2.json", old)      // pane present: kept
	write("session-3.json", fresh)    // absent but fresh: kept
	write("account-claude.json", old) // account is older than 3600 but not 604800: kept
	write("account-codex.json", ISO(now-700000))
	write("notes.txt", old)
	write("session-5.json.bak", old)
	os.Mkdir(filepath.Join(dir, "session-6.json"), 0o700)
	n := Retention(dir, map[string]bool{"%2": true}, now)
	if n != 2 {
		t.Fatalf("deleted %d", n)
	}
	for _, kept := range []string{"session-2.json", "session-3.json", "account-claude.json", "notes.txt", "session-5.json.bak", "session-6.json"} {
		if _, err := os.Stat(filepath.Join(dir, kept)); err != nil {
			t.Errorf("%s was deleted", kept)
		}
	}
}

func TestLoggerFieldsAndRepeat(t *testing.T) {
	path := filepath.Join(t.TempDir(), "logs", "sidebar.log")
	clock := time.Unix(1796000000, 0)
	l := OpenLog(path, func() time.Time { return clock })
	defer l.Close()
	l.Emit("sidebar.opened", map[string]string{"window": "@1", "state": "expanded", "path": "/home/x"})
	l.EmitOnce("sidebar.source_failed", map[string]string{"source": SourceClaude, "reason": "invalid_json"}, time.Minute)
	l.EmitOnce("sidebar.source_failed", map[string]string{"source": SourceClaude, "reason": "invalid_json"}, time.Minute)
	l.EmitOnce("sidebar.source_failed", map[string]string{"source": SourceClaude, "reason": "too_large"}, time.Minute)
	clock = clock.Add(61 * time.Second)
	l.EmitOnce("sidebar.source_failed", map[string]string{"source": SourceClaude, "reason": "invalid_json"}, time.Minute)
	data, _ := os.ReadFile(path)
	lines := strings.Split(strings.TrimSpace(string(data)), "\n")
	if len(lines) != 4 {
		t.Fatalf("%d lines:\n%s", len(lines), data)
	}
	if strings.Contains(string(data), "/home/x") {
		t.Fatal("a field outside the table was logged")
	}
	fi, _ := os.Stat(path)
	if fi.Mode().Perm() != 0o600 {
		t.Fatalf("log mode %v", fi.Mode().Perm())
	}
}

func TestPinsLoad(t *testing.T) {
	root := t.TempDir()
	if p := LoadPins(root); len(p) != 0 {
		t.Fatal("pins without a marker must be empty")
	}
	os.MkdirAll(filepath.Join(root, "sidebar"), 0o755)
	os.MkdirAll(filepath.Join(root, "1.0.0", "sidebar"), 0o755)
	os.WriteFile(filepath.Join(root, "sidebar", "feature.json"), []byte(`{"featureVersion":"1.0.0","assetRoot":"x","items":[]}`), 0o644)
	os.WriteFile(filepath.Join(root, "1.0.0", "sidebar", "pins.json"), []byte(`{"schemaVersion":"aibox.sidebar-pins/v1","sources":[{"name":"claude-statusline","verifiedVersion":"2.1","metrics":{"context":"verified","fiveHour":"verified","weekly":"unverified"}}]}`), 0o644)
	p := LoadPins(root)
	if p.Status(SourceClaude, "context") != "verified" || p.Status(SourceClaude, "weekly") != "unverified" || p[SourceClaude].VerifiedVersion != "2.1" {
		t.Fatalf("%v", p)
	}
	if SourceQualified(p, SourceClaude) {
		t.Fatal("a source with one unverified metric is not qualified")
	}
}

func TestEscapeSemicolons(t *testing.T) {
	got := EscapeSemicolons([]string{"split-window", "NO_COLOR=1;", ";", `x\;`, "a;b"})
	want := []string{"split-window", `NO_COLOR=1\;`, `\;`, `x\\;`, "a;b"}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("arg %d: got %q want %q", i, got[i], want[i])
		}
	}
}
