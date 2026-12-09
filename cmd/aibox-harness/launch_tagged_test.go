//go:build harnesstest

package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

type decision struct {
	Harness *string  `json:"harness"`
	Verdict string   `json:"decision"`
	Reason  string   `json:"reason"`
	Argv    []string `json:"argv"`
	Warning *string  `json:"warning"`
	Added   []string `json:"environmentAdded"`
}

func stub(t *testing.T, dir, name string, mode os.FileMode) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, name), []byte("#!/bin/sh\nexit 0\n"), mode); err != nil {
		t.Fatal(err)
	}
}

// TestLaunchDecisions covers launchSemantics.decision in order with stub
// executables in a replaced bin directory (aibox-harness-test only).
func TestLaunchDecisions(t *testing.T) {
	bin := t.TempDir()
	stub(t, bin, "claude", 0o755)
	stub(t, bin, "opencode", 0o644)
	dir := project(t, `{"remoteUser":"aibox","features":{
 "ghcr.io/projectious-work/aibox-features/ai/claude:1":{},
 "ghcr.io/projectious-work/aibox-features/ai/opencode:1":{},
 "ghcr.io/projectious-work/aibox-features/ai/gemini:1":{},
 "ghcr.io/projectious-work/aibox-features/ai/aider:1":{}},
 "customizations":{"aibox":{"harnesses":{"order":["claude","opencode","gemini","cursor"]}}}}`)
	want := map[string][2]string{
		"claude": {"exec", "launched"}, "opencode": {"shell_fallback", "binary_not_executable"},
		"gemini": {"shell_fallback", "binary_missing"}, "cursor": {"shell_fallback", "host_only"},
		"aider": {"shell_fallback", "not_requested"}, "nosuch": {"shell_fallback", "not_in_catalog"},
		"BAD ID": {"shell_fallback", "not_in_catalog"}, "": {"exec", "launched"},
	}
	for id, expected := range want {
		args := []string{"launch", "--dry-run", "--format", "json", "--project", dir, "--test-bin-dir", bin}
		if id != "" {
			args = append(args, id)
		}
		code, out, _ := invoke(t, args...)
		var got decision
		if err := json.Unmarshal([]byte(out), &got); code != 0 || err != nil {
			t.Fatalf("%q: %d %v %s", id, code, err, out)
		}
		if got.Verdict != expected[0] || got.Reason != expected[1] {
			t.Errorf("%q: %+v", id, got)
		}
		if got.Verdict == "exec" && (len(got.Argv) != 1 || got.Argv[0] != filepath.Join(bin, "claude") || len(got.Added) != 1) {
			t.Errorf("%q: %+v", id, got)
		}
		if got.Verdict != "exec" && (got.Warning == nil || len(*got.Warning) > 300 || len(got.Argv) != 0) {
			t.Errorf("%q: %+v", id, got)
		}
	}
	// invalid id: harness null; no harnesses section: no_selection
	_, out, _ := invoke(t, "launch", "BAD ID", "--dry-run", "--format", "json", "--project", dir, "--test-bin-dir", bin)
	var got decision
	_ = json.Unmarshal([]byte(out), &got)
	if got.Harness != nil {
		t.Errorf("an invalid id must give harness null: %s", out)
	}
	empty := project(t, `{"features":{}}`)
	_, out, _ = invoke(t, "launch", "--dry-run", "--format", "json", "--project", empty, "--test-bin-dir", bin)
	_ = json.Unmarshal([]byte(out), &got)
	if got.Reason != "no_selection" || got.Harness != nil {
		t.Errorf("no section: %s", out)
	}
}

func TestSeamsNeedAValue(t *testing.T) {
	if code, _, _ := invoke(t, "plan", "--test-home"); code != exitInvalid {
		t.Fatalf("exit %d", code)
	}
}
