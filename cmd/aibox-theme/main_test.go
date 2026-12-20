package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"net"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/theme"
)

const specDir = "../../docs/specs/workspace-theme/v1/"

type call struct {
	argv  []string
	stdin string
}

type rig struct {
	t       *testing.T
	home    string
	markers string
	calls   []call
	reply   func(argv []string) (string, error)
	comm    map[string]string
}

func newRig(t *testing.T) *rig {
	t.Helper()
	base := t.TempDir()
	r := &rig{t: t, home: filepath.Join(base, "home"), markers: filepath.Join(base, "markers"), comm: map[string]string{}}
	for _, d := range []string{r.home, r.markers} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	return r
}

func (r *rig) run(args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	p := process{args: args, stdout: &out, stderr: &errb, markers: r.markers,
		env: func(k string) string {
			switch k {
			case "HOME":
				return r.home
			case "XDG_CONFIG_HOME":
				return filepath.Join(r.home, ".config")
			case "XDG_STATE_HOME":
				return filepath.Join(r.home, ".local", "state")
			}
			return ""
		},
		bin: func(n string) string { return "/fake/" + n },
		run: func(argv []string, stdin string) (string, error) {
			r.calls = append(r.calls, call{argv, stdin})
			if r.reply != nil {
				return r.reply(argv)
			}
			return "", nil
		},
		procName: func(pid string) string { return r.comm[pid] },
	}
	return run(p), out.String(), errb.String()
}

func (r *rig) marker(version string) {
	r.t.Helper()
	dir := filepath.Join(r.markers, "theme")
	_ = os.MkdirAll(dir, 0o755)
	if err := os.WriteFile(filepath.Join(dir, "feature.json"), []byte(`{"featureVersion":"`+version+`"}`), 0o644); err != nil {
		r.t.Fatal(err)
	}
}

// generation renders the theme part into generated/<id> and points current at it.
func (r *rig) generation(in theme.Inputs) map[string][]byte {
	r.t.Helper()
	res, err := theme.Render(in)
	if err != nil {
		r.t.Fatal(err)
	}
	gen := filepath.Join(r.home, ".config", "aibox", "generated")
	id := "3f9a1c7e5b20"
	for p, data := range res.Files {
		path := filepath.Join(gen, id, p)
		_ = os.MkdirAll(filepath.Dir(path), 0o755)
		if err := os.WriteFile(path, data, 0o644); err != nil {
			r.t.Fatal(err)
		}
	}
	if err := os.Symlink(id, filepath.Join(gen, "current")); err != nil {
		r.t.Fatal(err)
	}
	return res.Files
}

func loadJSON(t *testing.T, path string) map[string]any {
	t.Helper()
	data, err := os.ReadFile(specDir + path)
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatal(err)
	}
	return m
}

func statusOf(t *testing.T, r *rig) map[string]any {
	t.Helper()
	code, out, errs := r.run("status", "--format", "json")
	if code != 0 {
		t.Fatalf("%d %s", code, errs)
	}
	var m map[string]any
	if err := json.Unmarshal([]byte(out), &m); err != nil {
		t.Fatal(err)
	}
	return m
}

func sameStatus(t *testing.T, got, want map[string]any) {
	t.Helper()
	g, w := map[string]any{}, map[string]any{}
	for k, v := range got {
		g[k] = v
	}
	for k, v := range want {
		w[k] = v
	}
	delete(g, "selection")
	delete(w, "selection")
	g["featureVersion"] = w["featureVersion"]
	if !reflect.DeepEqual(g, w) {
		gj, _ := json.MarshalIndent(g, "", " ")
		wj, _ := json.MarshalIndent(w, "", " ")
		t.Fatalf("got\n%s\nwant\n%s", gj, wj)
	}
}

// listen starts a listener on the workspace socket, as a running tmux server holds it.
func (r *rig) listen() {
	r.t.Helper()
	_ = os.MkdirAll(filepath.Join(r.home, ".tmux"), 0o755)
	l, err := net.Listen("unix", filepath.Join(r.home, ".tmux", "aibox.sock"))
	if err != nil {
		r.t.Fatal(err)
	}
	r.t.Cleanup(func() { _ = l.Close() })
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			_ = c.Close()
		}
	}()
}

// A socket file that nothing listens on (a killed server) is no server (TH-071, owner decision of the V1-12 integration); a file
// that is no socket is none either; a listener makes the tmux surface live. Status starts no process in any of the three.
func TestStatusReadsTheSocketByConnecting(t *testing.T) {
	tmuxState := func(r *rig) string {
		return statusOf(t, r)["surfaces"].(map[string]any)["tmux"].(map[string]any)["state"].(string)
	}
	setup := func() *rig {
		r := newRig(t)
		r.marker("1.0.0")
		r.generation(theme.Inputs{Theme: "gruvbox", Signals: theme.Signals{}})
		_ = os.MkdirAll(filepath.Join(r.home, ".tmux"), 0o755)
		return r
	}
	t.Run("stale socket", func(t *testing.T) {
		r := setup()
		path := filepath.Join(r.home, ".tmux", "aibox.sock")
		l, err := net.Listen("unix", path)
		if err != nil {
			t.Fatal(err)
		}
		l.(*net.UnixListener).SetUnlinkOnClose(false)
		_ = l.Close() // the file stays, nobody accepts
		if fi, err := os.Lstat(path); err != nil || fi.Mode()&os.ModeSocket == 0 {
			t.Fatalf("the stale socket file is missing: %v", err)
		}
		if got := tmuxState(r); got != "next_session" {
			t.Fatalf("a stale socket reads as %q, want next_session", got)
		}
		if _, err := os.Lstat(path); err != nil {
			t.Fatalf("status removed the stale socket: %v", err)
		}
		if len(r.calls) != 0 {
			t.Fatalf("status started %v", r.calls)
		}
	})
	t.Run("a plain file", func(t *testing.T) {
		r := setup()
		_ = os.WriteFile(filepath.Join(r.home, ".tmux", "aibox.sock"), nil, 0o600)
		if got := tmuxState(r); got != "next_session" {
			t.Fatalf("a plain file reads as %q, want next_session", got)
		}
	})
	t.Run("no socket", func(t *testing.T) {
		if got := tmuxState(setup()); got != "next_session" {
			t.Fatalf("no socket reads as %q", got)
		}
	})
	t.Run("a listener", func(t *testing.T) {
		r := setup()
		r.listen()
		if got := tmuxState(r); got != "live" {
			t.Fatalf("a listener reads as %q, want live", got)
		}
	})
}

func TestStatusEqualsTheFixtures(t *testing.T) {
	signals := theme.Signals{}
	t.Run("live", func(t *testing.T) {
		r := newRig(t)
		r.marker("1.0.0")
		v := "deep"
		files := r.generation(theme.Inputs{Theme: "projectious", Mode: "dark", Variant: &v, Prompt: "powerline-pastel", Signals: signals})
		_ = os.MkdirAll(filepath.Join(r.home, ".tmux"), 0o755)
		r.listen()
		got := statusOf(t, r)
		want := loadJSON(t, "fixtures/status/live.json")
		sameStatus(t, got, want)
		var sel map[string]any
		_ = json.Unmarshal(files["theme/selection.json"], &sel)
		if !reflect.DeepEqual(got["selection"], sel) || sel["id"] != want["selection"].(map[string]any)["id"] {
			t.Fatalf("selection %v", got["selection"])
		}
	})
	t.Run("native-starship", func(t *testing.T) {
		r := newRig(t)
		r.marker("1.0.0")
		r.generation(theme.Inputs{Theme: "gruvbox", Signals: signals})
		_ = os.MkdirAll(filepath.Join(r.home, ".tmux"), 0o755)
		r.listen()
		_ = os.WriteFile(filepath.Join(r.home, ".config", "starship.toml"), []byte("x"), 0o644)
		sameStatus(t, statusOf(t, r), loadJSON(t, "fixtures/status/native-starship.json"))
	})
	t.Run("deselected", func(t *testing.T) {
		r := newRig(t)
		r.marker("1.0.0")
		sameStatus(t, statusOf(t, r), loadJSON(t, "fixtures/status/deselected.json"))
	})
	t.Run("marker-incompatible", func(t *testing.T) {
		r := newRig(t)
		r.marker("2.0.0")
		want := loadJSON(t, "fixtures/status/marker-incompatible.json")
		got := statusOf(t, r)
		want["featureVersion"] = "2.0.0"
		sameStatus(t, got, want)
	})
}

func TestStatusChangesNothingAndRunsNothing(t *testing.T) {
	r := newRig(t)
	r.marker("1.0.0")
	r.generation(theme.Inputs{Theme: "gruvbox"})
	if code, out, _ := r.run("status"); code != 0 || !strings.Contains(out, "installed: true") {
		t.Fatal(code, out)
	}
	if len(r.calls) != 0 {
		t.Fatalf("status started %v", r.calls)
	}
}

func TestVersionListShow(t *testing.T) {
	r := newRig(t)
	if code, out, _ := r.run("--version"); code != 0 || out != version+"\n" {
		t.Fatal(code, out)
	}
	code, out, _ := r.run("list", "--format", "json")
	var rows []map[string]any
	if code != 0 || json.Unmarshal([]byte(out), &rows) != nil || len(rows) != 82 {
		t.Fatalf("%d rows", len(rows))
	}
	if _, out, _ := r.run("list", "--family", "gruvbox"); strings.Count(out, "\n") < 2 {
		t.Fatal(out)
	}
	if code, _, _ := r.run("list", "--family", "synthwave-84"); code != 2 {
		t.Fatal("a family id that is not one is a usage error")
	}
	if code, _, errs := r.run("show", "tmux"); code != 1 || errs == "" {
		t.Fatal("no generation fails with exit 1", code)
	}
	r.marker("1.0.0")
	files := r.generation(theme.Inputs{Theme: "gruvbox"})
	for consumer, rel := range showFiles {
		code, out, _ := r.run("show", consumer)
		if code != 0 || out != string(files[rel]) {
			t.Errorf("%s: show differs from %s", consumer, rel)
		}
	}
	if code, _, _ := r.run("show", "vim"); code != 2 {
		t.Fatal("unknown consumer")
	}
	if code, _, _ := r.run("bogus"); code != 2 {
		t.Fatal("unknown command")
	}
}

func TestChooseCases(t *testing.T) {
	var d struct {
		Apply []struct {
			Current  *theme.Choice
			Action   string
			Target   string
			Expected *theme.Choice
			Error    *struct{ Code string }
		} `json:"apply"`
	}
	raw, _ := os.ReadFile(specDir + "fixtures/chooser/cases.json")
	if err := json.Unmarshal(raw, &d); err != nil {
		t.Fatal(err)
	}
	for _, c := range d.Apply {
		r := newRig(t)
		r.marker("1.0.0")
		if c.Current != nil {
			c.Current.SchemaVersion = "aibox.theme-choice/v1"
			if err := writeChoice(r.dirsFor(), *c.Current); err != nil {
				t.Fatal(err)
			}
		}
		args := []string{"choose", "--toggle-mode"}
		if c.Action == "theme" {
			args = []string{"choose", "--theme", c.Target}
		}
		code, _, _ := r.run(args...)
		if c.Error != nil {
			if code != 1 {
				t.Errorf("%v: exit %d", c, code)
			}
			continue
		}
		if code != 0 {
			t.Errorf("%v: exit %d", c, code)
			continue
		}
		data, err := os.ReadFile(r.dirsFor().choiceFile())
		if err != nil {
			t.Fatal(err)
		}
		var got theme.Choice
		_ = json.Unmarshal(data, &got)
		if got.Family != c.Expected.Family || got.Mode != c.Expected.Mode || !reflect.DeepEqual(got.Variant, c.Expected.Variant) {
			t.Errorf("%v: wrote %+v", c, got)
		}
		info, _ := os.Stat(r.dirsFor().choiceFile())
		dirInfo, _ := os.Stat(filepath.Dir(r.dirsFor().choiceFile()))
		if info.Mode().Perm() != 0o600 || dirInfo.Mode().Perm() != 0o700 {
			t.Errorf("modes %v %v", info.Mode().Perm(), dirInfo.Mode().Perm())
		}
		last := r.calls[len(r.calls)-2].argv
		if !reflect.DeepEqual(last, []string{"/fake/aibox", "refresh", "--scope", "tmux"}) {
			t.Errorf("refresh argv %v", last)
		}
	}
}

func (r *rig) dirsFor() dirs {
	return dirs{home: r.home, config: filepath.Join(r.home, ".config"), state: filepath.Join(r.home, ".local", "state")}
}

func TestChooseRefusals(t *testing.T) {
	r := newRig(t)
	if code, _, _ := r.run("choose", "--theme", "gruvbox-dark"); code != 1 || len(r.calls) != 0 {
		t.Fatal("without the Feature marker nothing runs")
	}
	r.marker("1.0.0")
	if code, _, _ := r.run("choose", "--theme", "synthwave84"); code != 1 {
		t.Fatal("a family id is not a variant id")
	}
	if _, err := os.Stat(r.dirsFor().choiceFile()); err == nil {
		t.Fatal("no choice file for a refused id")
	}
	if code, _, _ := r.run("choose"); code != 2 {
		t.Fatal("usage")
	}
	if code, _, _ := r.run("choose", "--clear", "--toggle-mode"); code != 2 {
		t.Fatal("usage")
	}
	// the configPath of the terminal marker is passed to refresh
	if err := os.MkdirAll(filepath.Join(r.markers, "terminal"), 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(r.markers, "terminal", "feature.json"), []byte(`{"configPath":"/workspaces/p/.devcontainer/devcontainer.json"}`), 0o644)
	if code, _, _ := r.run("choose", "--theme", "dracula", "--client", "/dev/pts/3"); code != 0 {
		t.Fatal(code)
	}
	var refreshArgv []string
	for _, c := range r.calls {
		if len(c.argv) > 1 && c.argv[1] == "refresh" {
			refreshArgv = c.argv
		}
	}
	if !strings.Contains(strings.Join(refreshArgv, " "), "--config /workspaces/p/.devcontainer/devcontainer.json") {
		t.Fatalf("%v", refreshArgv)
	}
	if code, _, _ := r.run("choose", "--clear"); code != 0 {
		t.Fatal(code)
	}
	if _, err := os.Stat(r.dirsFor().choiceFile()); err == nil {
		t.Fatal("--clear removes the file")
	}
}

func TestMenuTargetsTheClient(t *testing.T) {
	r := newRig(t)
	r.generation(theme.Inputs{Theme: "gruvbox"})
	if code, _, _ := r.run("menu", "--client", "/dev/pts/9"); code != 0 {
		t.Fatal(code)
	}
	c := r.calls[0]
	if !reflect.DeepEqual(c.argv[len(c.argv)-2:], []string{"source-file", "-"}) || !strings.HasPrefix(c.stdin, "display-menu -c /dev/pts/9 -T") ||
		!strings.Contains(c.stdin, "aibox-theme choose --client /dev/pts/9 --theme gruvbox-dark") {
		t.Fatalf("%v\n%s", c.argv, c.stdin)
	}
	if code, _, _ := r.run("menu", "--client", "bad name; rm"); code != 2 {
		t.Fatal("a client name with blanks is refused")
	}
}

func TestRestartToolsEligibility(t *testing.T) {
	r := newRig(t)
	r.comm["300"], r.comm["301"] = "yazi", "bash"
	r.reply = func(argv []string) (string, error) {
		if argv[3] == "list-panes" || argv[len(argv)-4] == "list-panes" {
			return strings.Join([]string{
				"%1\tfiles\tyazi\tbash -c wrapper\t100",
				"%2\tharness\tyazi\tyazi\t200",
				"%3\t\tbash\t/usr/bin/yazi --x\t300",
				"%4\t\tbash\tyazi\t301",
				"%5\t\tlnav\tlnav a.log\t302",
				"%6\t\tlazygit\tlazygit\t303",
			}, "\n") + "\n", nil
		}
		return "", nil
	}
	r.comm["302"] = "lnav"
	code, _, _ := r.run("restart-tools", "--confirm", "false")
	if code != 0 {
		t.Fatal(code)
	}
	var respawned []string
	for _, c := range r.calls {
		for i, a := range c.argv {
			if a == "respawn-pane" {
				respawned = append(respawned, c.argv[i+3])
				if strings.Contains(strings.Join(c.argv, " "), "send-keys") || len(c.argv) != i+4 {
					t.Fatalf("respawn takes no command: %v", c.argv)
				}
			}
			if a == "send-keys" {
				t.Fatal("send-keys")
			}
		}
	}
	if !reflect.DeepEqual(respawned, []string{"%1", "%3", "%5"}) {
		t.Fatalf("respawned %v", respawned)
	}
	// consent menu first, no respawn
	r.calls = nil
	if code, _, _ := r.run("restart-tools", "--client", "/dev/pts/1"); code != 0 {
		t.Fatal(code)
	}
	for _, c := range r.calls {
		if strings.Contains(strings.Join(c.argv, " "), "respawn-pane") {
			t.Fatal("respawn before consent")
		}
	}
}

// Minor 3 and 4 of the V1-12 verification (TH-091): the outcome goes to the client that pressed the key, `#` is doubled so
// that display-message expands no format of the text, and only the reason line of the CLI is shown.
func TestOutcomeIsShownOnTheClientWithoutFormatExpansion(t *testing.T) {
	r := newRig(t)
	r.marker("1.0.0")
	r.reply = func(argv []string) (string, error) {
		if len(argv) > 1 && argv[1] == "refresh" {
			return "", errors.New("2026-12-19T20:00:00Z INFO operation.started component=usecase\naibox: invalid_input: path /tmp/#(touch F) is bad\n2026 INFO operation.finished")
		}
		return "", nil
	}
	if code, _, _ := r.run("choose", "--theme", "dracula", "--client", "/dev/pts/3"); code != 1 {
		t.Fatalf("a failed refresh exits 1, got %d", code)
	}
	var shown []string
	for _, c := range r.calls {
		if len(c.argv) > 5 && c.argv[4] == "display-message" {
			shown = c.argv
		}
	}
	if shown == nil {
		t.Fatalf("no display-message: %v", r.calls)
	}
	if strings.Join(shown[4:7], " ") != "display-message -c /dev/pts/3" {
		t.Fatalf("the outcome does not go to the client: %v", shown)
	}
	text := shown[len(shown)-1]
	if strings.Contains(text, "#(") && !strings.Contains(text, "##(") || strings.Contains(strings.ReplaceAll(text, "##", ""), "#") {
		t.Fatalf("a format of the text would be expanded: %q", text)
	}
	if strings.Contains(text, "INFO") || !strings.Contains(text, "invalid_input") {
		t.Fatalf("the client sees the log lines instead of the reason: %q", text)
	}
	// a successful choice reports on the same client
	r2 := newRig(t)
	r2.marker("1.0.0")
	if code, _, _ := r2.run("choose", "--theme", "dracula", "--client", "/dev/pts/4"); code != 0 {
		t.Fatal(code)
	}
	ok := false
	for _, c := range r2.calls {
		if len(c.argv) > 6 && c.argv[4] == "display-message" && c.argv[5] == "-c" && c.argv[6] == "/dev/pts/4" {
			ok = true
		}
	}
	if !ok {
		t.Fatalf("the outcome of a successful choice does not go to the client: %v", r2.calls)
	}
}
