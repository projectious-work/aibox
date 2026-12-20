package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func runCLI(t *testing.T, env []string, args ...string) (int, string, string) {
	t.Helper()
	var stdout, stderr bytes.Buffer
	code := run(args, env, &stdout, &stderr)
	return code, stdout.String(), stderr.String()
}

func fakeBin(t *testing.T, scripts map[string]string) string {
	t.Helper()
	dir := t.TempDir()
	for name, body := range scripts {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("#!/bin/sh\n"+body), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

// AU-050: the version line and the exit codes of the commands.
func TestVersionAndUsageErrors(t *testing.T) {
	code, out, _ := runCLI(t, nil, "--version")
	if code != 0 || out != "aibox-audio 1.0.0\n" {
		t.Fatalf("%d %q", code, out)
	}
	for _, args := range [][]string{
		{}, {"bogus"}, {"check", "--bogus"}, {"check", "--seconds", "0"}, {"check", "--seconds", "6"}, {"check", "--seconds", "x"},
		{"check", "--format", "xml"}, {"host"}, {"host", "check", "--port", "1023"}, {"host", "check", "--port", "65536"},
		{"host", "check", "--route", "udp"}, {"host", "plan"}, {"host", "plan", "--target", "T99"},
		{"host", "plan", "--target", "T01", "--route", "socket"}, {"host", "plan", "--target", "T04", "--port", "80"},
		{"host", "plan", "--target", "T04", "--route", "socket", "--port", "4800"}, {"check", "--port", "4714"}, {"--version", "x"},
	} {
		code, out, errText := runCLI(t, nil, args...)
		if code != 2 || out != "" || errText == "" {
			t.Errorf("%v: exit %d stdout %q", args, code, out)
		}
	}
}

// AU-064: the shipped binary rejects every --test-* flag and ignores AIBOX_AUDIO_*.
func TestShippedBinaryHasNoSeams(t *testing.T) {
	if seamsEnabled {
		t.Skip("test build")
	}
	for _, flag := range [][]string{{"--test-root", "/tmp"}, {"--test-platform", "darwin"}, {"--test-anything"}, {"--test-root=/tmp"}} {
		code, _, _ := runCLI(t, nil, append([]string{"host", "check"}, flag...)...)
		if code != 2 {
			t.Errorf("%v: exit %d", flag, code)
		}
	}
	root := t.TempDir()
	os.WriteFile(filepath.Join(root, ".dockerenv"), nil, 0o644)
	base := []string{"PATH=/nonexistent"}
	seamed := append([]string{"AIBOX_AUDIO_TEST_ROOT=" + root, "AIBOX_AUDIO_ROOT=" + root, "AIBOX_AUDIO_TEST_TTY=1", "AIBOX_AUDIO_TEST_PLATFORM=darwin"}, base...)
	codeA, outA, _ := runCLI(t, base, "host", "check", "--format", "json")
	codeB, outB, _ := runCLI(t, seamed, "host", "check", "--format", "json")
	// The real root is read whatever the variables say (whether this machine is a container or not).
	if codeA != codeB || outA != outB {
		t.Errorf("the environment variables changed the run:\n%s\n%s", outA, outB)
	}
}

// AU-052, AU-056, AU-058: a missing server gives not_ready and exit 1, one JSON document on
// stdout without control sequences, nothing of the child's output.
func TestCheckWithoutServerIsNotReady(t *testing.T) {
	bin := fakeBin(t, map[string]string{
		"pactl": `echo "Connection failure: Connection refused" >&2; echo "SECRET-CHILD-OUTPUT"; exit 1`,
		"parec": "exit 0", "sox": "exit 0", "play": "exit 0",
	})
	env := []string{"PATH=" + bin + ":/usr/bin:/bin", "PULSE_SERVER=tcp:127.0.0.1:1", "AUDIODRIVER=pulseaudio"}
	code, out, errText := runCLI(t, env, "check", "--format", "json")
	if code != 1 {
		t.Fatalf("exit %d: %s", code, out)
	}
	if strings.Contains(out, "\x1b") || strings.Contains(out, "SECRET-CHILD-OUTPUT") || strings.Contains(errText, "SECRET-CHILD-OUTPUT") {
		t.Errorf("control sequence or child output: %q %q", out, errText)
	}
	var doc struct {
		Verdict   string
		Diagnosis struct{ Class, Cause string }
	}
	if err := json.Unmarshal([]byte(out), &doc); err != nil {
		t.Fatalf("stdout is not one document: %v\n%s", err, out)
	}
	// client-binaries fails on a host without the ALSA plugin, otherwise the server is unreachable.
	if doc.Verdict != "not_ready" || (doc.Diagnosis.Class != "client_missing" && doc.Diagnosis.Class != "host_service_unreachable") {
		t.Errorf("%+v", doc)
	}
	code, human, _ := runCLI(t, env, "check")
	if code != 1 || !strings.Contains(human, "verdict: not_ready") || strings.Contains(human, "\x1b") {
		t.Errorf("human form: %d %s", code, human)
	}
}

func TestCheckWithoutAnyEnvironmentIsClientProblem(t *testing.T) {
	code, out, _ := runCLI(t, []string{"PATH=" + t.TempDir()}, "check", "--format", "json")
	if code != 1 || !strings.Contains(out, `"class": "client_missing"`) {
		t.Fatalf("%d %s", code, out)
	}
}

// AU-080: the plan runs no child and equals the fixture.
func TestHostPlanPrintsTheFixture(t *testing.T) {
	want, err := os.ReadFile("../../docs/specs/audio-bridge/v1/fixtures/host-plan/T04-pulseaudio-tcp-4800.json")
	if err != nil {
		t.Fatal(err)
	}
	code, out, _ := runCLI(t, []string{"PATH="}, "host", "plan", "--target", "T04", "--port", "4800", "--format", "json")
	if code != 0 || out != string(want) {
		t.Fatalf("%d\n%s", code, out)
	}
	code, human, _ := runCLI(t, nil, "host", "plan", "--target", "T01")
	if code != 0 || !strings.Contains(human, "aibox never runs these steps") || !strings.Contains(human, "unverified until V1-22") {
		t.Errorf("%d %s", code, human)
	}
}
