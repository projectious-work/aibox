package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/sidebar/seam"
)

func testProcess(t *testing.T, args []string, environ []string, stdin string) (process, *bytes.Buffer, *bytes.Buffer) {
	t.Helper()
	var out, errb bytes.Buffer
	home := t.TempDir()
	env := map[string]string{"HOME": home}
	for _, kv := range environ {
		k, v, _ := strings.Cut(kv, "=")
		env[k] = v
	}
	return process{args: args, env: func(k string) string { return env[k] }, environ: func() []string { return environ },
		stdin: strings.NewReader(stdin), stdout: &out, stderr: &errb, now: func() time.Time { return time.Unix(1796000000, 0) },
		markers: t.TempDir(), cwd: func() (string, error) { return t.TempDir(), nil }}, &out, &errb
}

func TestReleaseBinaryRefusesTestNames(t *testing.T) {
	if seam.Enabled() {
		t.Skip("an sbtest build reads its seams")
	}
	p, _, errb := testProcess(t, []string{"once"}, []string{"AIBOX_TEST_SB_NOW=1"}, "")
	if code := run(p); code != 2 || !strings.Contains(errb.String(), "usage_error") {
		t.Fatalf("once: %d %q", code, errb.String())
	}
	p, out, errb := testProcess(t, []string{"ingest", "--source", "claude-statusline"}, []string{"AIBOX_TEST_ANYTHING=1"}, `{"version":"2.1.5"}`)
	if code := run(p); code != 0 || out.Len() != 0 || errb.Len() != 0 {
		t.Fatalf("ingest: %d %q %q", code, out, errb)
	}
	logs, _ := os.ReadFile(filepath.Join(p.env("HOME"), ".local", "state", "aibox", "logs", "sidebar.log"))
	if !strings.Contains(string(logs), `"sidebar.refused"`) || !strings.Contains(string(logs), `"usage_error"`) {
		t.Fatalf("log: %s", logs)
	}
}

func TestUsageAndVersion(t *testing.T) {
	for _, args := range [][]string{{}, {"bogus"}, {"open", "--bogus"}, {"open", "--window"}, {"close", "--auto"}, {"ingest"}, {"--version", "x"}} {
		p, out, _ := testProcess(t, args, nil, "")
		code := run(p)
		if len(args) == 1 && args[0] == "ingest" {
			if code != 0 || out.Len() != 0 {
				t.Errorf("ingest without options must exit 0 silently: %d", code)
			}
			continue
		}
		if code != 2 {
			t.Errorf("%v: exit %d", args, code)
		}
	}
	p, out, _ := testProcess(t, []string{"--version"}, nil, "")
	if run(p) != 0 || strings.TrimSpace(out.String()) != version {
		t.Fatalf("--version: %q", out)
	}
	p, _, errb := testProcess(t, []string{"open", "--window", "bad"}, nil, "")
	if code := run(p); code != 3 || !strings.Contains(errb.String(), "invalid_input") {
		t.Fatalf("window: %d %s", code, errb)
	}
}

func TestErrorObject(t *testing.T) {
	p, _, errb := testProcess(t, []string{"once", "--format", "json", "--bogus"}, nil, "")
	if code := run(p); code != 2 {
		t.Fatal(code)
	}
	var doc map[string]any
	if err := json.Unmarshal(errb.Bytes(), &doc); err != nil {
		t.Fatalf("%v: %q", err, errb)
	}
	want := map[string]any{"schemaVersion": "aibox.sidebar-error/v1", "code": "usage_error", "nextAction": "edit_input", "exit": float64(2)}
	for k, v := range want {
		if doc[k] != v {
			t.Errorf("%s = %v", k, doc[k])
		}
	}
	if m, _ := doc["message"].(string); m == "" || len(m) > 200 || len(doc) != 5 {
		t.Errorf("message %q, members %d", m, len(doc))
	}
}

func TestParseKeys(t *testing.T) {
	cases := map[string][]string{
		"jk":                {"Down", "Up"},
		"\x1b[A\x1b[B":      {"Up", "Down"},
		"\x1bOB":            {"Down"},
		"\r":                {"Enter"},
		"c?qr":              {"c", "?", "q", "r"},
		"xyz \x03\x1b[3~dx": nil,
		"\x1b[1;5Aj":        {"Up", "Down"},
	}
	for in, want := range cases {
		if got := parseKeys([]byte(in)); !reflect.DeepEqual(got, want) {
			t.Errorf("%q: %v, want %v", in, got, want)
		}
	}
}

func TestNoForbiddenDependenciesOrPrograms(t *testing.T) {
	out, err := exec.Command("go", "list", "-deps", ".").CombinedOutput()
	if err != nil {
		t.Skipf("go list: %v", err)
	}
	deps := strings.Fields(string(out))
	for _, bad := range []string{"net", "net/http", "net/rpc", "net/smtp", "net/textproto", "crypto/tls", "plugin"} {
		for _, d := range deps {
			if d == bad {
				t.Errorf("forbidden dependency %s", bad)
			}
		}
	}
	// no source of the command or of its internal packages names a command that SB-002 forbids, or starts another program
	forbidden := []string{"send-keys", "paste-buffer", "run-shell", "pipe-pane", "new-window", "kill-window", "kill-session", "kill-server",
		"respawn-pane", "respawn-window", "swap-pane", "move-pane", "join-pane", "break-pane", "capture-pane", "set-hook", "bind-key",
		"unbind-key", "source-file", "attach-session", "switch-client"}
	for _, dir := range []string{".", "../../internal/sidebar"} {
		files, _ := filepath.Glob(filepath.Join(dir, "*.go"))
		for _, f := range files {
			if strings.HasSuffix(f, "_test.go") {
				continue
			}
			data, _ := os.ReadFile(f)
			for _, bad := range forbidden {
				if strings.Contains(string(data), `Run("`+bad+`"`) {
					t.Errorf("%s names the forbidden tmux command %s", f, bad)
				}
			}
			if strings.Contains(string(data), "exec.Command(") && !strings.HasSuffix(f, "tmux.go") && !strings.HasSuffix(f, "seam_off.go") {
				t.Errorf("%s starts a program", f)
			}
		}
	}
}
