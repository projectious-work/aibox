package status

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

type mem map[string]struct {
	s  string
	at int64
}

func (m mem) Get(p string) (string, int64, bool) { v, ok := m[p]; return v.s, v.at, ok }
func (m mem) Put(p, s string, at int64) {
	m[p] = struct {
		s  string
		at int64
	}{s, at}
}

func write(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestMissingInputsAreUnavailableNeverZero(t *testing.T) {
	r := Reader{ProcRoot: t.TempDir() + "/none", CgroupRoot: t.TempDir() + "/none", LogDir: t.TempDir(), Now: time.Now}
	for _, n := range Segments {
		p, ok := r.Collect(n)
		if !ok || p.Value != Unavailable || p.Health != "info" {
			t.Errorf("%s: %+v", n, p)
		}
	}
}

func TestCollectorsReadFakeProcAndCgroup(t *testing.T) {
	proc, cg, logs := t.TempDir(), t.TempDir(), t.TempDir()
	write(t, proc+"/uptime", "7200.5 100.0\n")
	write(t, cg+"/memory.events", "low 0\nhigh 0\nmax 0\noom 0\noom_kill 3\n")
	write(t, proc+"/1/status", "Name:\tbash\nThreads:\t2\n")
	write(t, proc+"/1/comm", "bash\n")
	write(t, proc+"/2/status", "Name:\tclaude\nThreads:\t5\n")
	write(t, proc+"/2/comm", "claude\n")
	write(t, proc+"/2/stat", "2 (claude) S 1 2 2 0\n")
	write(t, proc+"/3/status", "Threads:\t1\n")
	write(t, proc+"/3/comm", "claude\n")
	write(t, proc+"/3/stat", "3 (claude) S 2 3 3 0\n")
	write(t, proc+"/self/x", "ignored")
	now := time.Date(2026, 1, 1, 12, 0, 0, 0, time.UTC)
	write(t, logs+"/aibox.log", `{"timestamp":"2026-01-01T11:00:00Z","severity":"error"}`+"\n"+`{"timestamp":"2026-01-01T09:00:00Z","severity":"error"}`+"\n"+`{"timestamp":"2026-01-01T11:30:00Z","severity":"warn"}`+"\nnot json\n")
	r := Reader{ProcRoot: proc, CgroupRoot: cg, LogDir: logs, Now: func() time.Time { return now }}
	check := func(name, value, health string) {
		t.Helper()
		p, _ := r.Collect(name)
		if p.Value != value || p.Health != health || p.Degraded {
			t.Errorf("%s = %+v, want %s %s", name, p, value, health)
		}
	}
	check("aibox_oom", "3", "error")
	check("aibox_proc", "3p/8t", "ok")
	check("aibox_ai", "1", "ok")
	// uptime is 2 h: the window excludes the 09:00 event, keeps 11:00 and 11:30
	check("aibox_log", "2", "error")
}

func TestHostileValuesAreNeverTmuxFormat(t *testing.T) {
	got := Display("a#(rm -rf /)\x1b[31m#{x}" + strings.Repeat("z", 100))
	if strings.ContainsAny(got, "\x1b") || strings.Contains(got, "#(") && !strings.Contains(got, "##(") {
		t.Fatalf("%q", got)
	}
	if n := len([]rune(strings.ReplaceAll(got, "##", "#"))); n > MaxSegmentChars {
		t.Fatalf("%d chars", n)
	}
}

func TestProcLimit(t *testing.T) {
	proc := t.TempDir()
	for i := 1; i <= MaxProcEntries+50; i++ {
		write(t, filepath.Join(proc, strings.TrimSpace(strings.Repeat(" ", 0))+itoa(i), "status"), "Threads:\t1\n")
	}
	p, _ := Reader{ProcRoot: proc, Now: time.Now}.Collect("aibox_proc")
	if !p.Degraded || !strings.HasPrefix(p.Value, "4096p/") {
		t.Fatalf("%+v", p)
	}
}

func itoa(i int) string { b, _ := json.Marshal(i); return string(b) }

func TestProviderPollsOncePerTTLAndFailureIsUnknown(t *testing.T) {
	var hits int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		atomic.AddInt32(&hits, 1)
		if r.URL.Path == "/bad" {
			http.Error(w, "x", 500)
			return
		}
		_, _ = w.Write([]byte(`{"status":{"indicator":"minor"},"components":[{"name":"API","status":"operational"}]}`))
	}))
	defer srv.Close()
	clock := time.Unix(1000, 0)
	p := Poller{Store: mem{}, Now: func() time.Time { return clock }}
	c := ProviderConfig{ID: "openai", URL: srv.URL + "/ok", CacheTTL: 300, Timeout: 2}
	if s := p.State(c); s != Degraded {
		t.Fatal(s)
	}
	p.State(c)
	if hits != 1 {
		t.Fatalf("hits %d, want 1 within the TTL", hits)
	}
	clock = clock.Add(301 * time.Second)
	p.State(c)
	if hits != 2 {
		t.Fatalf("hits %d", hits)
	}
	c.ID, c.URL = "xai", srv.URL+"/bad"
	if s := p.State(c); s != Unknown {
		t.Fatalf("failed poll must be unknown, got %s", s)
	}
	c.URL = "http://127.0.0.1:1/none"
	c.ID = "aws"
	if s := p.State(c); s != Unknown {
		t.Fatal(s)
	}
	if got := Interpret([]byte(`{"status":{"indicator":"none"},"components":[{"name":"API","status":"major_outage"}]}`), ProviderConfig{Overall: []string{"API"}}); got != Outage {
		t.Fatal(got)
	}
}

func TestDefaultsEqualTheFixtureURLs(t *testing.T) {
	raw, err := os.ReadFile("../../../docs/specs/terminal-workspace/v3/fixtures/status/provider-urls.json")
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Providers []struct {
			Provider string  `json:"provider"`
			URL      *string `json:"status-url"`
		} `json:"providers"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}
	if len(doc.Providers) != len(ProviderIDs) {
		t.Fatal("provider count")
	}
	for i, p := range doc.Providers {
		if p.Provider != ProviderIDs[i] {
			t.Errorf("order: %s vs %s", p.Provider, ProviderIDs[i])
		}
		want := ""
		if p.URL != nil {
			want = *p.URL
		}
		if DefaultURLs[p.Provider] != want {
			t.Errorf("%s: %q want %q", p.Provider, DefaultURLs[p.Provider], want)
		}
	}
}

func TestListOmitsWhatItDoesNotRender(t *testing.T) {
	l := Lister{Reader: Reader{ProcRoot: t.TempDir(), CgroupRoot: t.TempDir(), LogDir: t.TempDir(), Now: time.Now}, Options: func(string) string { return "" }}
	row := l.Row("right", []string{"aibox_oom", "git", "bad name", "weather"})
	if !strings.Contains(row, "OOM unavailable") || strings.Contains(row, "weather") {
		t.Fatalf("%q", row)
	}
}
