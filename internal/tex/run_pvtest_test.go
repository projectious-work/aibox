//go:build pvtest

package tex

import (
	"context"
	"os"
	"path/filepath"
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
