package main

import (
	"bytes"
	"encoding/json"
	"os"
	osexec "os/exec"
	"path/filepath"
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
	h := hookInput(strings.NewReader(`{"model":"opus","effort":"high","prompt_response":" ok? ","other":1}`))
	if h.model != "opus" || h.effort != "high" || h.response != " ok? " {
		t.Fatal(h)
	}
	if h := hookInput(strings.NewReader(`{"model":"m","effort":{"level":"x"},"background_tasks":"no"}`)); h.model != "m" || h.effort != "" || h.background {
		t.Fatal("a member of another type counts as absent on its own", h)
	}
	if h := hookInput(strings.NewReader("{not json")); h.model != "" {
		t.Fatal("malformed input must be ignored")
	}
	big := `{"model":"` + strings.Repeat("a", 2<<20) + `"}`
	if h := hookInput(strings.NewReader(big)); h.model != "" {
		t.Fatal("over 1 MiB must be ignored")
	}
}

func TestParseAcceptsSynopsis(t *testing.T) {
	c, ok := parse([]string{"question", "--harness", "claude", "--agent", "m", "--effort", "e", "--hook-input", "--task", "t", "--message", "x", "--infer-question"})
	if !ok || !c.hookInput || !c.infer || c.signal.Message != "x" {
		t.Fatalf("%+v", c)
	}
}

// TestHookInputReplay replays fixtures/attention/hook-input-cases.json against a real tmux server (TW-300, TW-301).
func TestHookInputReplay(t *testing.T) {
	tmuxBin, err := osexec.LookPath("tmux")
	if err != nil {
		t.Skip("tmux is not installed")
	}
	raw, err := os.ReadFile("../../docs/specs/terminal-workspace/v3/fixtures/attention/hook-input-cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		ID      string `json:"id"`
		Harness string `json:"harness"`
		Steps   []struct {
			State    string `json:"state"`
			Stdin    string `json:"stdin"`
			Expected struct {
				State      string `json:"state"`
				Background bool   `json:"background"`
				Stored     bool   `json:"stored"`
			} `json:"expected"`
		} `json:"steps"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil || len(cases) == 0 {
		t.Fatal(err)
	}
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			home, err := os.MkdirTemp("", "aibox-hook-")
			if err != nil {
				t.Fatal(err)
			}
			defer os.RemoveAll(home)
			sock := filepath.Join(home, ".tmux", "aibox.sock")
			os.MkdirAll(filepath.Dir(sock), 0o700)
			tm := func(args ...string) string {
				out, err := osexec.Command(tmuxBin, append([]string{"-u", "-S", sock}, args...)...).CombinedOutput()
				if err != nil {
					t.Fatalf("tmux %v: %v %s", args, err, out)
				}
				return strings.TrimSpace(string(out))
			}
			if out, err := osexec.Command(tmuxBin, "-u", "-S", sock, "-f", "/dev/null", "new-session", "-d", "-s", "demo", "sleep 600").CombinedOutput(); err != nil {
				t.Skipf("tmux cannot start here: %v %s", err, out)
			}
			defer osexec.Command(tmuxBin, "-S", sock, "kill-server").Run()
			pane := tm("display-message", "-p", "#{pane_id}")
			env := map[string]string{"HOME": home, "TMUX": sock + ",1,0", "TMUX_PANE": pane, "XDG_STATE_HOME": filepath.Join(home, "state")}
			for i, st := range c.Steps {
				before := tm("show-options", "-p", "-t", pane)
				code, msg := exec([]string{st.State, "--harness", c.Harness, "--hook-input"}, env, st.Stdin)
				if code != 0 {
					t.Fatalf("step %d: %d %s", i, code, msg)
				}
				state := tm("show-options", "-p", "-qv", "-t", pane, "@aibox_attention_state")
				bg := tm("show-options", "-p", "-qv", "-t", pane, "@aibox_attention_background") == "1"
				if state != st.Expected.State || bg != st.Expected.Background {
					t.Fatalf("step %d: state %q background %v, want %q %v", i, state, bg, st.Expected.State, st.Expected.Background)
				}
				if !st.Expected.Stored && tm("show-options", "-p", "-t", pane) != before {
					t.Fatalf("step %d: the pane options changed although nothing is stored", i)
				}
			}
		})
	}
}
