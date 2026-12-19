package render

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// tmuxServer starts a private tmux server on its own socket in a 0700
// directory, the way TW-195 validates a candidate.
func tmuxServer(t *testing.T) func(args ...string) (string, error) {
	t.Helper()
	bin, err := exec.LookPath("tmux")
	if err != nil {
		t.Skip("tmux is not installed in this environment (TW-202: the gate image must have tmux 3.5a)")
	}
	dir, err := os.MkdirTemp("", "aibox-tmux-test-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	sock := filepath.Join(dir, "sock")
	run := func(args ...string) (string, error) {
		cmd := exec.Command(bin, append([]string{"-u", "-S", sock}, args...)...)
		cmd.Env = append(os.Environ(), "HOME="+dir)
		done := make(chan struct{})
		var out []byte
		var cerr error
		go func() { out, cerr = cmd.CombinedOutput(); close(done) }()
		select {
		case <-done:
		case <-time.After(5 * time.Second):
			_ = cmd.Process.Kill()
			<-done
		}
		return string(out), cerr
	}
	if out, err := run("-f", "/dev/null", "start-server", ";", "set-option", "-g", "exit-empty", "off"); err != nil {
		t.Fatalf("start-server: %v %s", err, out)
	}
	t.Cleanup(func() { _, _ = run("kill-server") })
	return run
}

func writeConf(t *testing.T, g Generation) string {
	t.Helper()
	dir := t.TempDir()
	path := filepath.Join(dir, "tmux.conf")
	if err := os.WriteFile(path, fileData(g, "tmux/tmux.conf"), 0o644); err != nil {
		t.Fatal(err)
	}
	return path
}

// TestRealTmuxAcceptsTheCandidate sources every kind of generated tmux.conf
// into a private server with @aibox_validating set (no plugin code runs) and
// compares the options that the real server holds with the golden (TW-195).
func TestRealTmuxAcceptsTheCandidate(t *testing.T) {
	run := tmuxServer(t)
	var cases []struct {
		ID        string         `json:"id"`
		Workspace map[string]any `json:"workspace"`
		Expected  map[string]string
	}
	load(t, "fixtures/render/option-cases.json", &cases)
	if _, err := run("set-option", "-g", "@aibox_validating", "1"); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		cfg := workspaceOf(t, c.Workspace)
		intent := Intent{Config: cfg, Project: "demo", Session: "demo", Layout: cfg.Layout(), FeatureVersion: "1.0.0"}
		g, err := Generate(mustIntent(t, c.Workspace, intent))
		if err != nil {
			t.Fatal(err)
		}
		if out, err := run("source-file", writeConf(t, g)); err != nil || strings.TrimSpace(out) != "" {
			t.Fatalf("%s: source-file: %v %q", c.ID, err, out)
		}
		for _, name := range []string{"prefix", "status", "set-titles-string", "status-left", "@aibox_title_state_working", "history-limit", "update-environment"} {
			want, ok := c.Expected[name]
			if !ok {
				continue
			}
			out, err := run("show-options", "-gv", name)
			if err != nil {
				t.Fatalf("%s: show-options %s: %v %s", c.ID, name, err, out)
			}
			if name == "update-environment" {
				out = strings.ReplaceAll(strings.TrimSuffix(out, "\n"), "\n", " ")
			}
			if strings.TrimSuffix(out, "\n") != want {
				t.Errorf("%s: %s = %q want %q", c.ID, name, out, want)
			}
		}
	}
}

func mustIntent(t *testing.T, ws map[string]any, _ Intent) Intent {
	t.Helper()
	def := map[string]any{"name": "demo", "customizations": map[string]any{"aibox": map[string]any{"workspace": ws}}}
	i, err := NewIntent(def, IntentOptions{ProjectRoot: "/workspace/demo", FeatureVersion: "1.0.0"})
	if err != nil {
		t.Fatal(err)
	}
	return i
}

// TestRealTmuxReloadResetsTheState loads generation A, then sends the reset
// computed from A and loads B: the options, hooks and keys of the server equal
// those of a server that loaded B only (TW-201).
func TestRealTmuxReloadResetsTheState(t *testing.T) {
	a := mustGenerate(t, nil)
	b := mustGenerate(t, map[string]any{"tmux": map[string]any{
		"title": map[string]any{"enabled": false}, "layout_switch": map[string]any{"enabled": false}, "prefix": "C-a"}})
	snapshot := func(run func(...string) (string, error)) string {
		opts, _ := run("show-options", "-g")
		hooks, _ := run("show-hooks", "-g")
		keys, _ := run("list-keys")
		return opts + "\n--hooks--\n" + hooks + "\n--keys--\n" + keys
	}
	prep := func(run func(...string) (string, error)) {
		if _, err := run("set-option", "-g", "@aibox_validating", "1"); err != nil {
			t.Fatal(err)
		}
	}
	reloaded := tmuxServer(t)
	prep(reloaded)
	if out, err := reloaded("source-file", writeConf(t, a)); err != nil {
		t.Fatalf("A: %v %s", err, out)
	}
	confB := writeConf(t, b)
	steps, err := ReloadSteps(fileData(a, "tmux/keymap.json"), fileData(a, "tmux/tmux.conf"), nil, confB)
	if err != nil {
		t.Fatal(err)
	}
	for _, s := range steps {
		if out, err := reloaded("source-file", writeLine(t, s)); err != nil && !ReloadStepTolerates(s, out) {
			t.Fatalf("step %q: %v %s", s, err, out)
		}
	}
	fresh := tmuxServer(t)
	prep(fresh)
	if out, err := fresh("source-file", confB); err != nil {
		t.Fatalf("B: %v %s", err, out)
	}
	// the server that went A to B shows what a server started from B shows
	// for every aibox-owned option and key
	got, want := snapshot(reloaded), snapshot(fresh)
	if filterOwned(got) != filterOwned(want) {
		t.Errorf("state after reload differs from a fresh server:\n--- reloaded\n%s\n--- fresh\n%s", filterOwned(got), filterOwned(want))
	}
}

func writeLine(t *testing.T, line string) string {
	p := filepath.Join(t.TempDir(), "step.conf")
	if err := os.WriteFile(p, []byte(line+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	return p
}

func filterOwned(s string) string {
	var out []string
	for _, l := range strings.Split(s, "\n") {
		if strings.Contains(l, "aibox") || strings.HasPrefix(l, "prefix ") || strings.HasPrefix(l, "status") || strings.HasPrefix(l, "set-titles") ||
			strings.HasPrefix(l, "pane-died") || strings.Contains(l, "-T prefix") || strings.HasPrefix(l, "--") {
			out = append(out, l)
		}
	}
	return strings.Join(out, "\n")
}

// TestRealTmuxKeepsHostileValuesLiteral writes a title format and a label that
// hold quotes, a dollar sign and a backslash; the real server must hold them
// unexpanded (TW-270, TW-165).
func TestRealTmuxKeepsHostileValuesLiteral(t *testing.T) {
	run := tmuxServer(t)
	_, _ = run("set-option", "-g", "@aibox_validating", "1")
	ws := map[string]any{"tmux": map[string]any{
		"title":  map[string]any{"format": `{project}'s $HOME \ "q" $(x) ` + "`y`"},
		"status": map[string]any{"labels": map[string]any{"cloud": `it's $HOME`}},
	}}
	g := mustGenerate(t, ws)
	if out, err := run("source-file", writeConf(t, g)); err != nil || out != "" {
		t.Fatalf("source-file: %v %q", err, out)
	}
	want := TitleExpression(`{project}'s $HOME \ "q" $(x) `+"`y`", "basename", 60)
	if out, _ := run("show-options", "-gv", "set-titles-string"); strings.TrimSuffix(out, "\n") != want {
		t.Errorf("title %q want %q", out, want)
	}
	if out, _ := run("show-options", "-gv", "@powerkit_plugin_cloud_icon"); strings.TrimSuffix(out, "\n") != `it's $HOME` {
		t.Errorf("label %q", out)
	}
}
