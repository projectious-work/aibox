package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func invoke(t *testing.T, args ...string) (int, string, string) {
	t.Helper()
	var stdout, stderr bytes.Buffer
	code := run(args, &stdout, &stderr)
	return code, stdout.String(), stderr.String()
}

func project(t *testing.T, definition string) string {
	t.Helper()
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, ".devcontainer"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, ".devcontainer", "devcontainer.json"), []byte(definition), 0o644); err != nil {
		t.Fatal(err)
	}
	return dir
}

const ordered = `{"remoteUser":"aibox","mounts":["source=h,target=/home/aibox,type=volume"],
 "features":{"ghcr.io/projectious-work/aibox-features/ai/claude:1":{}},
 "customizations":{"aibox":{"harnesses":{"order":["claude"]}}}}`

func TestVersion(t *testing.T) {
	code, out, _ := invoke(t, "--version")
	if code != 0 || out != "aibox-harness 1.0.0\n" {
		t.Fatalf("%d %q", code, out)
	}
}

func TestUsageErrorsExitTwo(t *testing.T) {
	for _, args := range [][]string{{}, {"nosuch"}, {"plan", "--nosuch"}, {"launch", "a", "b"}, {"plan", "--format", "xml"},
		{"merge", "--kind", "all2"}, {"--version", "x"}} {
		if code, _, _ := invoke(t, args...); code != exitInvalid {
			t.Errorf("%v: exit %d", args, code)
		}
	}
}

// HS-123: the shipped binary has no test seam. The tagged build adds exactly
// the three flags (seams_tagged.go) and is tested separately.
func TestShippedBinaryRejectsTestFlags(t *testing.T) {
	if seamsEnabled {
		t.Skip("harnesstest build")
	}
	dir := project(t, ordered)
	for _, flag := range []string{"--test-bin-dir", "--test-home", "--test-shell"} {
		if code, _, _ := invoke(t, "launch", "claude", "--dry-run", "--project", dir, flag, "/tmp"); code != exitInvalid {
			t.Errorf("%s accepted", flag)
		}
	}
}

func TestShippedBinaryIgnoresEnvironmentSeams(t *testing.T) {
	if seamsEnabled {
		t.Skip("harnesstest build")
	}
	stub := t.TempDir()
	t.Setenv("AIBOX_HARNESS_BIN_DIR", stub)
	t.Setenv("AIBOX_HARNESS_HOME", stub)
	t.Setenv("AIBOX_HARNESS_SHELL", "/bin/true")
	dir := project(t, ordered)
	_, out, _ := invoke(t, "launch", "claude", "--dry-run", "--format", "json", "--project", dir)
	var decision struct {
		Reason string   `json:"reason"`
		Argv   []string `json:"argv"`
	}
	if err := json.Unmarshal([]byte(out), &decision); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(out, stub) {
		t.Fatalf("an environment seam was honoured: %s", out)
	}
}

func TestPlanJSONAndProbeAreSchemaShaped(t *testing.T) {
	dir := project(t, ordered)
	code, out, _ := invoke(t, "plan", "--project", dir, "--format", "json")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	var state map[string]any
	if err := json.Unmarshal([]byte(out), &state); err != nil || state["probed"] != false || state["probe"] != nil {
		t.Fatalf("%v %v", err, state)
	}
	if code, _, _ := invoke(t, "plan", "--project", t.TempDir()); code != exitInvalid {
		t.Fatalf("a project without a definition must exit 2, got %d", code)
	}
	code, out, _ = invoke(t, "plan", "--probe", "--project", dir, "--format", "json")
	if code != 0 || !strings.Contains(out, `"probed": true`) || !strings.Contains(out, `"binaryPresent"`) {
		t.Fatalf("probe: %d %s", code, out)
	}
}

func TestMergeNeedsASourceAndWritesNothing(t *testing.T) {
	dir := project(t, ordered)
	code, _, _ := invoke(t, "merge", "--project", dir, "--harness", "claude")
	if code != exitInvalid {
		t.Fatalf("exit %d", code)
	}
	if _, err := os.Stat(filepath.Join(dir, ".mcp.json")); err == nil {
		t.Fatal("a file was written")
	}
	if code, _, _ := invoke(t, "merge", "--project", dir, "--harness", "nosuch", "--source", "x"); code != exitInvalid {
		t.Fatalf("exit %d", code)
	}
}

func TestMergeExitCodes(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	dir := project(t, strings.Replace(ordered, `"claude"]`, `"claude"]`, 1)+"\n")
	source := filepath.Join(t.TempDir(), "s.json")
	_ = os.WriteFile(source, []byte(`{"schemaVersion":"aibox.managed-entries/v1","owner":"aibox","mcpServers":[{"name":"n","command":"x"}]}`), 0o644)
	if code, _, _ := invoke(t, "merge", "--project", dir, "--source", source, "--format", "json"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if _, err := os.Stat(filepath.Join(dir, ".mcp.json")); err != nil {
		t.Fatal(err)
	}
	// a named harness with no native target exits 2 and writes nothing for it
	if code, _, _ := invoke(t, "merge", "--project", dir, "--source", source, "--harness", "aider"); code != exitInvalid {
		t.Fatalf("exit %d", code)
	}
	// a refused file exits 3
	_ = os.WriteFile(filepath.Join(dir, ".mcp.json"), []byte("{"), 0o644)
	if code, _, _ := invoke(t, "merge", "--project", dir, "--source", source, "--format", "json"); code != exitRefused {
		t.Fatalf("exit %d", code)
	}
	// --project $HOME is refused for every target
	if code, _, _ := invoke(t, "merge", "--project", home, "--source", source, "--harness", "claude"); code != exitRefused {
		t.Fatalf("exit %d", code)
	}
}

const withCursor = `{"remoteUser":"aibox","mounts":["source=h,target=/home/aibox,type=volume"],
 "features":{"ghcr.io/projectious-work/aibox-features/ai/claude:1":{}},
 "customizations":{"aibox":{"harnesses":{"order":["claude","cursor"]}}}}`

// SD-2: cursor has neither binaryPresent nor binaryVersionMatches, with and without --probe.
func TestPlanOmitsBinaryMembersForCursor(t *testing.T) {
	dir := project(t, withCursor)
	for _, args := range [][]string{{"plan", "--project", dir, "--format", "json"}, {"plan", "--probe", "--project", dir, "--format", "json"}} {
		code, out, _ := invoke(t, args...)
		if code != 0 {
			t.Fatalf("%v: exit %d", args, code)
		}
		var state struct {
			Harnesses []map[string]any `json:"harnesses"`
		}
		if err := json.Unmarshal([]byte(out), &state); err != nil {
			t.Fatal(err)
		}
		seen := false
		for _, row := range state.Harnesses {
			if row["id"] != "cursor" {
				continue
			}
			seen = true
			for _, member := range []string{"binaryPresent", "binaryVersionMatches"} {
				if _, ok := row[member]; ok {
					t.Errorf("%v: cursor has %s", args, member)
				}
			}
		}
		if !seen {
			t.Fatalf("%v: no cursor row", args)
		}
	}
}

// SD-3, HS-097: plan and launch read a definition of exactly 2 MiB and refuse one of 2 MiB + 1 with exit 2.
func TestDefinitionLimitIsTwoMiB(t *testing.T) {
	pad := func(size int) string {
		const head = `{"remoteUser":"aibox"}`
		return head + strings.Repeat(" ", size-len(head))
	}
	const limit = 2 * 1024 * 1024
	for _, args := range [][]string{{"plan", "--format", "json"}, {"launch", "--dry-run", "--format", "json"}} {
		ok := project(t, pad(limit))
		if code, _, stderr := invoke(t, append(args, "--project", ok)...); code == exitInvalid {
			t.Errorf("%v: exactly 2 MiB refused: %s", args, stderr)
		}
		big := project(t, pad(limit+1))
		if code, _, _ := invoke(t, append(args, "--project", big)...); code != exitInvalid {
			t.Errorf("%v: 2 MiB + 1 gave exit %d, want %d", args, code, exitInvalid)
		}
	}
}
