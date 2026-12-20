//go:build pvtest

package tex

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func project(t *testing.T, engine string) (*Project, string) {
	ws := t.TempDir()
	_ = os.MkdirAll(filepath.Join(ws, ".devcontainer"), 0o755)
	_ = os.MkdirAll(filepath.Join(ws, "docs"), 0o755)
	_ = os.WriteFile(filepath.Join(ws, "docs", "a.tex"), []byte("x"), 0o644)
	_ = os.WriteFile(filepath.Join(ws, ".devcontainer", "devcontainer.json"), []byte(`{
 // comment
 "customizations":{"aibox":{"latex":{"engine":"`+engine+`","documents":[{"name":"a","source":"docs/a.tex"}]}}}}`), 0o644)
	p, err := Locate(ws, "", "")
	if err != nil {
		t.Fatal(err)
	}
	return p, ws
}

func fakeBin(t *testing.T, body string) {
	d := t.TempDir()
	for _, n := range []string{"latexmk", "pdflatex"} {
		_ = os.WriteFile(filepath.Join(d, n), []byte("#!/bin/sh\n"+body), 0o755)
	}
	t.Setenv("PV_TEST_PATH", d)
}

const okEngine = `for a; do case $a in -outdir=*) o=${a#-outdir=};; esac; done
printf '%%PDF-1.4\nx\n%%%%EOF\n' > "$o/a.pdf"
printf 'INPUT docs/a.tex\n' > "$o/a.fls"
echo built
`

func TestBuildPublishesAtomicallyAndKeepsLastGood(t *testing.T) {
	p, ws := project(t, "pdflatex")
	fakeBin(t, okEngine)
	r := NewRunner(p)
	res := r.Build(context.Background(), nil)
	if res.Exit != 0 || res.Documents[0].Status != "built" {
		t.Fatalf("%+v", res)
	}
	pdf := filepath.Join(ws, ".latex-cache", "a", "a.pdf")
	if _, err := os.Stat(pdf); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(ws, ".latex-cache", "preview", "documents.json")); err != nil {
		t.Fatal("manifest missing")
	}
	fakeBin(t, "echo broken; exit 1\n")
	res = NewRunner(p).Build(context.Background(), nil)
	if res.Exit != 1 || !res.Documents[0].LastGoodPDF {
		t.Fatalf("%+v", res)
	}
	if b, _ := os.ReadFile(pdf); string(b[:5]) != "%PDF-" {
		t.Fatal("last good lost")
	}
}

func TestBuildTimeoutKillsTheProcessGroup(t *testing.T) {
	p, _ := project(t, "pdflatex")
	fakeBin(t, "trap '' TERM\nwhile :; do :; done\n")
	r := NewRunner(p)
	r.Timeout = 300 * time.Millisecond
	start := time.Now()
	res := r.Build(context.Background(), nil)
	if res.Documents[0].Status != "timeout" || res.Exit != 1 {
		t.Fatalf("%+v", res)
	}
	if time.Since(start) > 15*time.Second {
		t.Fatal("too slow")
	}
}

func TestCleanRefusesSymlinkedCache(t *testing.T) {
	p, ws := project(t, "pdflatex")
	out := t.TempDir()
	_ = os.Symlink(out, filepath.Join(ws, ".latex-cache"))
	res := NewRunner(p).Clean(nil, true, true)
	if res.Exit != 4 {
		t.Fatalf("%+v", res)
	}
}

// holdLock takes the lock of document a as another build would, and returns its release.
func holdLock(t *testing.T, ws string) func() {
	t.Helper()
	dir := filepath.Join(ws, ".latex-cache", "state")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	rel, err := LockDocument(context.Background(), filepath.Join(dir, "a.lock"), 0, nil)
	if err != nil {
		t.Fatal(err)
	}
	return rel
}

// F15 (latex.lock): the wait for the lock counts against the timeout; at the end of the budget the document has the
// status timeout, the finding timeout and no stage and no engine process was made; one line after 2 seconds.
func TestBuildWaitForTheLockCountsAgainstTheTimeout(t *testing.T) {
	p, ws := project(t, "pdflatex")
	ran := filepath.Join(t.TempDir(), "ran")
	fakeBin(t, "touch "+ran+"\n"+okEngine)
	rel := holdLock(t, ws)
	defer rel()
	r := NewRunner(p)
	r.Timeout = 2500 * time.Millisecond
	var notes []string
	r.Notice = func(s string) { notes = append(notes, s) }
	start := time.Now()
	res := r.Build(context.Background(), nil)
	if el := time.Since(start); el < 2*time.Second || el > 8*time.Second {
		t.Fatalf("waited %v for a budget of 2.5 s", el)
	}
	d := res.Documents[0]
	if d.Status != "timeout" || res.Exit != 1 || d.ExitCode != nil {
		t.Fatalf("%+v", res)
	}
	found := false
	for _, f := range res.Findings {
		found = found || f.ID == "timeout"
	}
	if !found {
		t.Fatalf("no finding timeout: %+v", res.Findings)
	}
	if _, err := os.Stat(ran); err == nil {
		t.Fatal("an engine process was started without the lock")
	}
	if _, err := os.Stat(filepath.Join(ws, ".latex-cache", "a", ".stage")); err == nil {
		t.Fatal("a stage was made without the lock")
	}
	if len(notes) != 1 || notes[0] != "waiting for the lock of a (held by another build or clean)" {
		t.Fatalf("notes %q", notes)
	}
}

func TestBuildWaitUnderTwoSecondsSaysNothingAndTheEngineGetsTheRest(t *testing.T) {
	p, ws := project(t, "pdflatex")
	fakeBin(t, okEngine)
	rel := holdLock(t, ws)
	r := NewRunner(p)
	var notes []string
	r.Notice = func(s string) { notes = append(notes, s) }
	go func() { time.Sleep(600 * time.Millisecond); rel() }()
	res := r.Build(context.Background(), nil)
	if res.Exit != 0 || len(notes) != 0 {
		t.Fatalf("%+v notes %q", res, notes)
	}
}

// clean takes the same lock: it does not delete the stage of a document that is being built, waits at most
// the bound, names the document and exits 1 (latex.clean.lock).
func TestCleanDoesNotCleanADocumentThatIsLocked(t *testing.T) {
	p, ws := project(t, "pdflatex")
	rel := holdLock(t, ws)
	stage := filepath.Join(ws, ".latex-cache", "a", ".stage")
	_ = os.MkdirAll(stage, 0o700)
	r := NewRunner(p)
	r.CleanLockWait = 300 * time.Millisecond
	var notes []string
	r.Notice = func(s string) { notes = append(notes, s) }
	res := r.Clean([]string{"a"}, false, false)
	if res.Exit != 1 {
		t.Fatalf("%+v", res)
	}
	if _, err := os.Stat(stage); err != nil {
		t.Fatal("clean deleted the stage of a document that is being built")
	}
	if len(notes) == 0 || !strings.Contains(notes[len(notes)-1], "a") {
		t.Fatalf("notes %q", notes)
	}
	rel()
	if res = r.Clean([]string{"a"}, false, false); res.Exit != 0 {
		t.Fatalf("%+v", res)
	}
	if _, err := os.Stat(stage); err == nil {
		t.Fatal("the stage stayed")
	}
}

// F14 (PV-238): watch with a cache directory that cannot be used says so and emits the finding cache_unavailable.
func TestWatchWithAnUnusableCacheSaysSo(t *testing.T) {
	p, ws := project(t, "latexmk")
	fakeBin(t, okEngine)
	_ = os.WriteFile(filepath.Join(ws, ".latex-cache"), []byte("a file, not a directory"), 0o644)
	r := NewRunner(p)
	var notes []string
	r.Notice = func(s string) { notes = append(notes, s) }
	var got []Result
	if code := r.Watch("a", func(res Result) { got = append(got, res) }); code != 1 {
		t.Fatalf("exit %d", code)
	}
	if len(notes) == 0 || !strings.Contains(notes[0], "cache_unavailable") || len(got) != 1 || len(got[0].Findings) != 1 || got[0].Findings[0].ID != "cache_unavailable" {
		t.Fatalf("notes %q result %+v", notes, got)
	}
}
