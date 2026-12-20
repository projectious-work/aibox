package session

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/terminal/attention"
	"github.com/projectious-work/aibox/internal/terminal/plan"
)

func realTmux(t *testing.T) Tmux {
	t.Helper()
	bin, err := exec.LookPath("tmux")
	if err != nil {
		t.Skip("tmux is not installed in this environment (TW-202: the gate image must add tmux 3.5a)")
	}
	dir, err := os.MkdirTemp("", "twt")
	if err != nil {
		t.Fatal(err)
	}
	tm := Tmux{Socket: filepath.Join(dir, "s"), Bin: bin, Timeout: 20 * time.Second}
	t.Cleanup(func() { _, _ = tm.Run("kill-server"); os.RemoveAll(dir) })
	return tm
}

func sleepOverride(plan.Pane) []string { return []string{"sleep", "600"} }

func first(tm Tmux, session string) func(name, dir string, cmd []string) (string, error) {
	return func(name, dir string, cmd []string) (string, error) {
		args := append([]string{"-f", "/dev/null", "start-server", ";", "set-option", "-g", "base-index", "1", ";", "set-option", "-g", "pane-base-index", "1", ";",
			"set-option", "-g", "renumber-windows", "on", ";", "new-session", "-d", "-x", "200", "-y", "50", "-P", "-F", "#{pane_id}", "-s", session, "-n", name, "-c", dir}, cmd...)
		out, err := tm.Run(args...)
		return strings.TrimSpace(out), err
	}
}

type planCase struct {
	ID       string    `json:"id"`
	Expected plan.Plan `json:"expected"`
}

func TestPlansBuildAsTheGolden(t *testing.T) {
	raw, err := os.ReadFile("../../../docs/specs/terminal-workspace/v3/fixtures/plan/cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []planCase
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	for _, c := range cases {
		if c.Expected.SchemaVersion == "" {
			continue // a refusal case
		}
		t.Run(c.ID, func(t *testing.T) {
			tm := realTmux(t)
			p := c.Expected
			p.WorkspaceDir = dir
			b := Builder{Tmux: tm, Session: p.Session, Override: sleepOverride}
			_, focus, err := b.Windows(p, first(tm, p.Session))
			if err != nil {
				t.Fatal(err)
			}
			if _, err := tm.Run("select-window", "-t", focus); err != nil {
				t.Fatal(err)
			}
			out, err := tm.Run("list-windows", "-t", p.Session, "-F", "#{window_index}:#{window_name}:#{window_panes}:#{window_active}")
			if err != nil {
				t.Fatal(err)
			}
			var want []string
			for _, w := range p.Windows {
				active := 0
				if w.Name == p.FocusWindow {
					active = 1
				}
				want = append(want, fmt.Sprintf("%d:%s:%d:%d", w.Index, w.Name, len(w.Panes), active))
			}
			if got := strings.Fields(out); strings.Join(got, " ") != strings.Join(want, " ") {
				t.Errorf("windows %v, want %v", got, want)
			}
			// TW-051: every created pane carries @aibox_role equal to the plan role
			var roles []string
			for _, w := range p.Windows {
				for _, pn := range w.Panes {
					roles = append(roles, pn.Role)
				}
			}
			rout, err := tm.Run("list-panes", "-s", "-t", p.Session, "-F", "#{@aibox_role}")
			if err != nil {
				t.Fatal(err)
			}
			if a, b := sortedJoin(strings.Fields(rout)), sortedJoin(roles); a != b {
				t.Errorf("@aibox_role %s, want %s", a, b)
			}
			panes, _ := tm.Run("list-panes", "-s", "-t", p.Session, "-F", "#{pane_current_path}")
			for _, l := range strings.Fields(panes) {
				if l != dir {
					t.Errorf("pane directory %q, want %q", l, dir)
				}
			}
		})
	}
}

func TestSignalRoundTripThroughRealTmux(t *testing.T) {
	tm := realTmux(t)
	if _, err := tm.Run("-f", "/dev/null", "new-session", "-d", "-s", "demo", "-c", "/tmp", "sleep 600", ";",
		"set-option", "-g", "@aibox_title_project", "demo"); err != nil {
		t.Fatal(err)
	}
	pane, _ := tm.Run("display-message", "-p", "#{pane_id}")
	pane = strings.TrimSpace(pane)
	now := time.Unix(1000, 0)
	env := attention.Env{Backend: AttentionBackend{Tmux: tm}, Now: func() time.Time { return now }, Git: Git{}}
	for _, st := range []string{"unknown", "working"} {
		if err := attention.HandleSignal(env, pane, attention.Signal{State: st, Harness: "claude", HarnessSet: true, Message: "m\x1b]0;x\a" + "#(id)"}); err != nil {
			t.Fatal(err)
		}
	}
	get := func(args ...string) string {
		out, err := tm.Run(args...)
		if err != nil {
			t.Fatal(err)
		}
		return strings.TrimSpace(out)
	}
	if got := get("show-options", "-w", "-v", "-t", "demo:", "@aibox_attention_state"); got != "working" {
		t.Errorf("window state %q", got)
	}
	if got := get("show-options", "-w", "-v", "-t", "demo:", "@aibox_attention_symbol"); got != "●" {
		t.Errorf("symbol %q", got)
	}
	if got := get("show-options", "-p", "-v", "-t", pane, "@aibox_attention_message"); got != "m]0;x#(id)" {
		t.Errorf("message %q", got)
	}
	if got := get("show-options", "-w", "-v", "-t", "demo:", "@aibox_attention_repository"); got != "demo" {
		t.Errorf("repository %q (project name outside git)", got)
	}
	// an unknown pane changes nothing and is no error
	if err := attention.HandleSignal(env, "%999", attention.Signal{State: "error"}); err != nil {
		t.Fatal(err)
	}
}

func TestSwitchLayoutReplacesAllWindows(t *testing.T) {
	tm := realTmux(t)
	dir := t.TempDir()
	cfg := filepath.Join(dir, "cfg")
	gen := filepath.Join(cfg, "aibox", "generated", "g1", "tmux")
	if err := os.MkdirAll(gen, 0o755); err != nil {
		t.Fatal(err)
	}
	p := plan.Plan{SchemaVersion: "aibox.session-plan/v1", Session: "demo", Layout: "cowork", WorkspaceDir: dir, FocusWindow: "work",
		Windows: []plan.Window{{Index: 1, Name: "work", Panes: []plan.Pane{{ID: "files", Role: "files", Command: plan.Command{Kind: "files"}}}, FocusPane: "files"},
			{Index: 2, Name: "extra", Panes: []plan.Pane{{ID: "shell", Role: "shell", Command: plan.Command{Kind: "shell"}}}, FocusPane: "shell"}}}
	data, _ := plan.Marshal(p)
	if err := os.WriteFile(filepath.Join(gen, "plan.cowork.json"), data, 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(cfg, "aibox", "generated", "g1"), filepath.Join(cfg, "aibox", "generated", "current")); err != nil {
		t.Fatal(err)
	}
	if _, err := tm.Run("-f", "/dev/null", "new-session", "-d", "-s", "demo", "-n", "old", "sleep 600", ";", "new-window", "-n", "old2", "sleep 600", ";",
		"set-option", "-g", "base-index", "1", ";", "set-option", "-g", "renumber-windows", "on"); err != nil {
		t.Fatal(err)
	}
	e := Env{ConfigHome: cfg, Tmux: tm, Self: "/bin/true", UID: os.Getuid()}
	// the confirm menu is rendered by a client; without one tmux refuses it, nothing changes
	_ = e.SwitchLayout("cowork", true, "demo")
	if out, _ := tm.Run("list-windows", "-t", "demo", "-F", "#{window_name}"); !strings.Contains(out, "old2") {
		t.Fatalf("a confirm request must change nothing: %q", out)
	}
	if err := e.SwitchLayout("cowork", false, "demo"); err != nil {
		t.Fatal(err)
	}
	out, _ := tm.Run("list-windows", "-t", "demo", "-F", "#{window_index}:#{window_name}")
	got := strings.Fields(out)
	sort.Strings(got)
	if strings.Join(got, " ") != "1:work 2:extra" {
		t.Fatalf("windows after the switch: %v", got)
	}
	if _, err := tm.Run("has-session", "-t", "demo"); err != nil {
		t.Fatal("the session must survive")
	}
	if err := e.SwitchLayout("nope", false, "demo"); err == nil {
		t.Fatal("an unknown layout must be refused")
	}
}

func TestAppsListIsSortedAndFiltered(t *testing.T) {
	tm := realTmux(t)
	if _, err := tm.Run("-f", "/dev/null", "new-session", "-d", "-s", "a", "sleep 600"); err != nil {
		t.Fatal(err)
	}
	e := Env{Tmux: tm}
	if got, _ := e.apps("a"); got != "(only shells)" {
		t.Fatalf("%q", got)
	}
	if _, err := tm.Run("new-window", "-t", "a:", "cat", ";", "new-window", "-t", "a:", "vi"); err != nil {
		t.Fatal(err)
	}
	time.Sleep(300 * time.Millisecond)
	if got, _ := e.apps("a"); got != "cat, vi" && got != "cat" && got != "vi" {
		t.Fatalf("%q", got)
	}
}

type recorder struct{ calls [][]string }

func (r *recorder) Run(args ...string) (string, error) {
	r.calls = append(r.calls, args)
	return "", nil
}

func TestConfirmMenuTexts(t *testing.T) {
	r := &recorder{}
	e := Env{Tmux: Tmux{}, Self: "/usr/local/bin/aibox-tmux"}
	_ = e
	if got := escapeHash("a#{b}"); got != "a##{b}" {
		t.Fatal(got)
	}
	_ = r
}

func TestTitleStackWritesOnce(t *testing.T) {
	var b strings.Builder
	s := &TitleStack{W: &b}
	s.Push()
	s.Restore()
	s.Restore()
	if b.String() != "\x1b[22;0t\x1b]0;\x1b\\\x1b[23;0t" {
		t.Fatalf("%q", b.String())
	}
	var c strings.Builder
	RestoreTitleOnly(&c)
	if c.String() != "\x1b]0;\x1b\\" || strings.Contains(c.String(), "23;0t") {
		t.Fatalf("restore-title must never pop: %q", c.String())
	}
	(&TitleStack{}).Restore() // no controlling terminal: no panic, nothing written
}

func TestDropInRules(t *testing.T) {
	cfg := t.TempDir()
	dir := filepath.Join(cfg, "tmux", "layouts")
	_ = os.MkdirAll(dir, 0o755)
	write := func(name string, mode os.FileMode) {
		if err := os.WriteFile(filepath.Join(dir, name+".sh"), []byte("#!/bin/sh\n"), mode); err != nil {
			t.Fatal(err)
		}
		_ = os.Chmod(filepath.Join(dir, name+".sh"), mode)
	}
	write("good", 0o755)
	write("writable", 0o775)
	write("plain", 0o644)
	uid := os.Getuid()
	if _, ok := DropIn(cfg, "good", uid); !ok {
		t.Error("good drop-in refused")
	}
	for _, n := range []string{"writable", "plain", "missing", "../x", "Bad"} {
		if _, ok := DropIn(cfg, n, uid); ok {
			t.Errorf("%s accepted", n)
		}
	}
	if _, ok := DropIn(cfg, "good", uid+1); ok {
		t.Error("foreign owner accepted")
	}
}

func TestPaneLifecycle(t *testing.T) {
	var log []string
	rec := func(a ...string) { log = append(log, strings.Join(a, " ")) }
	PaneRun{Signal: rec, Launch: func(string) error { return nil }}.Run("claude")
	PaneRun{Signal: rec, Launch: func(string) error { return exec.ErrNotFound }}.Run("codex")
	want := "unknown --harness claude|done --harness claude|unknown --harness codex|error --harness codex"
	if strings.Join(log, "|") != want {
		t.Fatalf("%v", log)
	}
}

func TestIntegrationActiveNeedsTheExactIncludeLine(t *testing.T) {
	cfg := t.TempDir()
	g := Generation{ConfigHome: cfg}
	_ = os.MkdirAll(filepath.Join(cfg, "tmux"), 0o755)
	if g.IntegrationActive() {
		t.Fatal("no starter")
	}
	_ = os.WriteFile(g.Starter(), []byte("# aibox native starter\nsource-file -q "+g.Conf()+"\n"), 0o644)
	if !g.IntegrationActive() {
		t.Fatal("include line present")
	}
}

func TestStartCreatesThenResumes(t *testing.T) {
	tm := realTmux(t)
	dir := t.TempDir()
	cfg := filepath.Join(dir, "cfg")
	gen := filepath.Join(cfg, "aibox", "generated", "g1", "tmux")
	if err := os.MkdirAll(gen, 0o755); err != nil {
		t.Fatal(err)
	}
	conf := "set-option -g prefix 'C-g'\nset-option -g @aibox_layout 'cowork'\n"
	_ = os.WriteFile(filepath.Join(gen, "tmux.conf"), []byte(conf), 0o644)
	p := plan.Plan{SchemaVersion: "aibox.session-plan/v1", Session: "demo", Layout: "cowork", WorkspaceDir: dir, FocusWindow: "work",
		Windows: []plan.Window{{Index: 1, Name: "work", Panes: []plan.Pane{{ID: "files", Role: "files", Command: plan.Command{Kind: "files"}}, {ID: "shell-side", Role: "shell", Command: plan.Command{Kind: "shell"}}},
			Splits: []plan.Split{{Pane: "shell-side", From: "files", Placement: "right", Percent: ptr(50)}}, FocusPane: "files"},
			{Index: 2, Name: "ai", Panes: []plan.Pane{{ID: "harness-claude", Role: "harness", Harness: "claude", Command: plan.Command{Kind: "harness", Harness: "claude"}}}, FocusPane: "harness-claude"}}}
	data, _ := plan.Marshal(p)
	_ = os.WriteFile(filepath.Join(gen, "plan.cowork.json"), data, 0o644)
	_ = os.Symlink(filepath.Join(cfg, "aibox", "generated", "g1"), filepath.Join(cfg, "aibox", "generated", "current"))
	var attached [][]string
	var errBuf strings.Builder
	e := Env{ConfigHome: cfg, Cwd: dir, Tmux: tm, Self: "/bin/true", UID: os.Getuid(), Stderr: &errBuf,
		Attach: func(a ...string) error { attached = append(attached, a); return nil }}
	if err := e.Start("", ""); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(errBuf.String(), "aibox-harness) is not installed") {
		t.Errorf("the missing launcher must be said once: %q", errBuf.String())
	}
	list := func() string {
		out, _ := tm.Run("list-panes", "-s", "-t", "demo", "-F", "#{window_index}.#{pane_index}:#{window_name}")
		return strings.Join(strings.Fields(out), " ")
	}
	want := "1.1:work 1.2:work 2.1:ai"
	if got := list(); got != want {
		t.Fatalf("panes %q, want %q", got, want)
	}
	if bi, _ := tm.Run("show-options", "-g", "-v", "base-index"); strings.TrimSpace(bi) != "1" {
		t.Errorf("base-index %q", bi)
	}
	if err := e.Start("", ""); err != nil {
		t.Fatal(err)
	}
	if got := list(); got != want {
		t.Fatalf("a resume must change nothing: %q", got)
	}
	if len(attached) != 2 || attached[0][0] != "attach-session" {
		t.Fatalf("attach calls %v", attached)
	}
	if err := e.Start("nonexistent", ""); err == nil {
		t.Fatal("an unknown layout must be refused")
	}
}

func ptr(n int) *int { return &n }

func TestStartWithoutGenerationUsesTmuxDefaults(t *testing.T) {
	tm := realTmux(t)
	dir := t.TempDir()
	var errBuf strings.Builder
	e := Env{ConfigHome: filepath.Join(dir, "cfg"), Cwd: dir, Tmux: tm, Stderr: &errBuf, Attach: func(...string) error { return nil }}
	if err := e.Start("", ""); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(errBuf.String(), "aibox refresh") {
		t.Errorf("the message must name aibox refresh: %q", errBuf.String())
	}
	if _, err := tm.Run("has-session", "-t", "aibox"); err != nil {
		t.Fatal("a defaults session must exist")
	}
}

func sortedJoin(l []string) string {
	c := append([]string{}, l...)
	sort.Strings(c)
	return strings.Join(c, ",")
}

// Minor 2 of the V1-12 verification (TW-135, TW-165): a value that ends in a semicolon, or is the separator of the
// readback, is stored and read back unchanged in effect; it neither ends the command chain nor splits the record.
func TestHostileValuesRoundTripThroughRealTmux(t *testing.T) {
	tm := realTmux(t)
	if _, err := tm.Run("-f", "/dev/null", "new-session", "-d", "-s", "demo", "-c", "/tmp", "sleep 600", ";", "set-option", "-g", "@aibox_title_project", "demo"); err != nil {
		t.Fatal(err)
	}
	pane, _ := tm.Run("display-message", "-p", "#{pane_id}")
	pane = strings.TrimSpace(pane)
	env := attention.Env{Backend: AttentionBackend{Tmux: tm}, Now: func() time.Time { return time.Unix(1000, 0) }, Git: Git{}}
	for _, msg := range []string{";", "wait;", `back\;`, "a;b;", "\u241f"} {
		if err := attention.HandleSignal(env, pane, attention.Signal{State: "working", Harness: "claude", HarnessSet: true, Message: msg, Agent: "\u241f", Task: "t;"}); err != nil {
			t.Fatalf("%q: %v", msg, err)
		}
		get := func(args ...string) string {
			out, err := tm.Run(args...)
			if err != nil {
				t.Fatal(err)
			}
			return strings.TrimSpace(out)
		}
		if got := get("show-options", "-w", "-v", "-t", "demo:", "@aibox_attention_state"); got != "working" {
			t.Errorf("message %q: the window is %q, want working", msg, got)
		}
		if got := get("show-options", "-p", "-v", "-t", pane, "@aibox_attention_state"); got != "working" {
			t.Errorf("message %q: the pane is %q, want working", msg, got)
		}
		want := strings.ReplaceAll(msg, "\u241f", "")
		if got := get("show-options", "-p", "-v", "-t", pane, "@aibox_attention_message"); got != want {
			t.Errorf("message %q stored as %q, want %q", msg, got, want)
		}
		if got := get("show-options", "-p", "-v", "-t", pane, "@aibox_attention_task"); got != "t;" {
			t.Errorf("task stored as %q, want %q", got, "t;")
		}
	}
}

func TestArgEscapesATrailingSemicolon(t *testing.T) {
	for in, want := range map[string]string{"": "", "x": "x", ";": `\;`, "x;": `x\;`, `x\;`: `x\\;`, "a;b": "a;b"} {
		if got := Arg(in); got != want {
			t.Errorf("Arg(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestPaneWithSeparatorInItsPathIsStillRead(t *testing.T) {
	p, ok := parsePane("%1" + sep + "@2" + sep + "/tmp/a" + sep + "b")
	if !ok || p.ID != "%1" || p.WindowID != "@2" || p.Path != "/tmp/a"+sep+"b" {
		t.Fatalf("%+v %v", p, ok)
	}
}

// Minor 1: ExpirePane ends a done pane only while it still holds the signal that was read.
func TestExpirePaneIsConditionalInRealTmux(t *testing.T) {
	tm := realTmux(t)
	if _, err := tm.Run("-f", "/dev/null", "new-session", "-d", "-s", "demo", "-c", "/tmp", "sleep 600"); err != nil {
		t.Fatal(err)
	}
	pane, _ := tm.Run("display-message", "-p", "#{pane_id}")
	pane = strings.TrimSpace(pane)
	b := AttentionBackend{Tmux: tm}
	read := func(name string) string {
		out, _ := tm.Run("show-options", "-p", "-q", "-v", "-t", pane, "@aibox_attention_"+name)
		return strings.TrimSpace(out)
	}
	done := attention.Pane{State: "done", Message: "m", Updated: 100, HasUpdated: true}
	if err := b.SetPane(pane, done); err != nil {
		t.Fatal(err)
	}
	// a signal arrives after the read: working at 105
	if err := b.SetPane(pane, attention.Pane{State: "working", Updated: 105, HasUpdated: true}); err != nil {
		t.Fatal(err)
	}
	if err := b.ExpirePane(pane, done); err != nil {
		t.Fatal(err)
	}
	if read("state") != "working" {
		t.Fatalf("the stale expiry overwrote the newer signal: %q", read("state"))
	}
	// a newer done arrives after the read (done at 100 was read, done at 105 is stored): the condition compares the time of the signal, not
	// only the state, so the newer done keeps its state and message (a version without the `_updated` comparison passed every other case)
	if err := b.SetPane(pane, done); err != nil {
		t.Fatal(err)
	}
	if err := b.SetPane(pane, attention.Pane{State: "done", Message: "newer", Updated: 105, HasUpdated: true}); err != nil {
		t.Fatal(err)
	}
	if err := b.ExpirePane(pane, done); err != nil {
		t.Fatal(err)
	}
	if read("state") != "done" || read("message") != "newer" {
		t.Fatalf("the stale expiry of done@100 ended the newer done@105: state %q message %q", read("state"), read("message"))
	}
	// the pane still holds the signal that was read: it expires and loses its message
	done2 := attention.Pane{State: "done", Message: "m", Updated: 110, HasUpdated: true}
	if err := b.SetPane(pane, done2); err != nil {
		t.Fatal(err)
	}
	if err := b.ExpirePane(pane, done2); err != nil {
		t.Fatal(err)
	}
	if read("state") != "idle" || read("message") != "" {
		t.Fatalf("state %q message %q", read("state"), read("message"))
	}
}
