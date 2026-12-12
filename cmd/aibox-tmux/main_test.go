package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/terminal/plan"
)

func call(env map[string]string, args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	code := run(process{args: args, env: func(k string) string { return env[k] }, stdout: &out, stderr: &errb,
		exec: func(string, []string) error { return nil }})
	return code, out.String(), errb.String()
}

func TestUsageErrorsExitTwo(t *testing.T) {
	for _, a := range [][]string{nil, {"bogus"}, {"session", "a", "b", "c"}, {"session", "--socket", "x"}, {"plan", "--format", "yaml"}, {"plan", "--socket"},
		{"keys", "--format", "xml"}, {"logs", "x"}, {"reload", "x"}, {"switch-layout"}, {"switch-layout", "dev", "--force"}, {"pane"}, {"pane", "../x"},
		{"title", "--window", "x"}, {"restore-title"}, {"restore-title", "--tty", "x"}} {
		if code, out, errs := call(map[string]string{"HOME": t.TempDir()}, a...); code != 2 || out != "" || !strings.Contains(errs, "usage:") {
			t.Errorf("%v: %d %q %q", a, code, out, errs)
		}
	}
}

func TestPlanReadsTheGenerationAndEqualsTheProjectPlan(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, ".devcontainer"), 0o755); err != nil {
		t.Fatal(err)
	}
	def := `{"name":"demo","features":{"ghcr.io/projectious-work/aibox-features/ai/claude:1":{}},"customizations":{"aibox":{"schemaVersion":"1","harnesses":{"order":["claude"]}}}}`
	if err := os.WriteFile(filepath.Join(root, ".devcontainer", "devcontainer.json"), []byte(def), 0o644); err != nil {
		t.Fatal(err)
	}
	code, fromProject, errs := call(map[string]string{"HOME": t.TempDir()}, "plan", "--project", root, "--layout", "dev")
	if code != 0 {
		t.Fatalf("%d %s", code, errs)
	}
	var p plan.Plan
	if err := json.Unmarshal([]byte(fromProject), &p); err != nil || p.Layout != "dev" || p.Session != "demo" {
		t.Fatalf("%v %+v", err, p)
	}
	// the generation's plan file is printed as it is
	home := t.TempDir()
	gen := filepath.Join(home, ".config", "aibox", "generated", "current", "tmux")
	if err := os.MkdirAll(gen, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(gen, "plan.dev.json"), []byte(fromProject), 0o644); err != nil {
		t.Fatal(err)
	}
	code, fromGen, _ := call(map[string]string{"HOME": home}, "plan", "--layout", "dev")
	if code != 0 || fromGen != fromProject {
		t.Fatalf("%d: generation plan differs from the project plan", code)
	}
	if code, _, _ := call(map[string]string{"HOME": home}, "plan", "--layout", "nope"); code == 0 {
		t.Fatal("unknown layout must fail")
	}
}

func TestRestoreTitleIgnoresNonDeviceTargets(t *testing.T) {
	f := filepath.Join(t.TempDir(), "x")
	_ = os.WriteFile(f, nil, 0o600)
	if code, _, _ := call(nil, "restore-title", "--client", f); code != 0 {
		t.Fatal(code)
	}
	if b, _ := os.ReadFile(f); len(b) != 0 {
		t.Fatal("a file outside /dev must never be written")
	}
}
