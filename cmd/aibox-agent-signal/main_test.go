package main

import (
	"bytes"
	"strings"
	"testing"
)

func exec(args []string, env map[string]string, stdin string) (int, string) {
	var errOut bytes.Buffer
	code := run(process{args: args, env: func(k string) string { return env[k] }, stdin: strings.NewReader(stdin), stdout: &bytes.Buffer{}, stderr: &errOut})
	return code, errOut.String()
}

func TestUsageErrors(t *testing.T) {
	for _, args := range [][]string{
		nil, {"bogus"}, {"working", "--state", "x"}, {"working", "--pane", "%1"}, {"working", "--harness"},
		{"working", "--name", "x"}, {"refresh"}, {"refresh", "--window"}, {"watch-codex-question", "--pane", "%1"},
		{"working", "--reasoning-effort", "high"}, {"working", "--transcript", "x"},
	} {
		code, msg := exec(args, map[string]string{}, "")
		if code != 2 || !strings.HasPrefix(msg, "usage:") {
			t.Errorf("%v: code %d msg %q", args, code, msg)
		}
	}
}

func TestNoTmuxIsSilentSuccess(t *testing.T) {
	for _, args := range [][]string{{"working", "--harness", "claude"}, {"refresh", "--window", "@1"}, {"clear"}} {
		code, msg := exec(args, map[string]string{"HOME": "/h"}, "")
		if code != 0 || msg != "" {
			t.Errorf("%v: %d %q", args, code, msg)
		}
	}
}

func TestHookInputIsBoundedAndTolerant(t *testing.T) {
	m, e, r := hookInput(strings.NewReader(`{"model":"opus","effort":"high","prompt_response":" ok? ","other":1}`))
	if m != "opus" || e != "high" || r != " ok? " {
		t.Fatal(m, e, r)
	}
	if m, _, _ := hookInput(strings.NewReader("{not json")); m != "" {
		t.Fatal("malformed input must be ignored")
	}
	big := `{"model":"` + strings.Repeat("a", 2<<20) + `"}`
	if m, _, _ := hookInput(strings.NewReader(big)); m != "" {
		t.Fatal("over 1 MiB must be ignored")
	}
}

func TestParseAcceptsSynopsis(t *testing.T) {
	c, ok := parse([]string{"question", "--harness", "claude", "--agent", "m", "--effort", "e", "--hook-input", "--task", "t", "--message", "x", "--infer-question"})
	if !ok || !c.hookInput || !c.infer || c.signal.Message != "x" {
		t.Fatalf("%+v", c)
	}
}
