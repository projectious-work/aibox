//go:build sbtest

package main

// Tests of the corrections after the verification round 1 of V1-17 (harness-sidebar@v2): each one fails on the helper of
// harness-sidebar@v1. The limits are the contract's; a wait is judged by the median of three runs, so that one slow run on a
// loaded host does not decide.

import (
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
	"testing"
	"time"
)

// run starts the helper with exactly the given environment and returns what it printed, its exit status and its duration.
func (f *fixture) run(env []string, stdin io.Reader, dir string, args ...string) (string, int, time.Duration) {
	f.t.Helper()
	cmd := exec.Command(filepath.Join(binDir, "aibox-sidebar"), args...)
	cmd.Env, cmd.Dir, cmd.Stdin = env, dir, stdin
	start := time.Now()
	out, err := cmd.CombinedOutput()
	code := 0
	if ee, ok := err.(*exec.ExitError); ok {
		code = ee.ExitCode()
	} else if err != nil {
		f.t.Fatal(err)
	}
	return string(out), code, time.Since(start)
}

func (f *fixture) ingestEnv() []string {
	return append(append([]string{}, f.env...), "TMUX="+f.sock+","+f.pid+",0", "TMUX_PANE=%0")
}

// inWindow returns the sidebar pane of one window (sidebarPane lists the whole session).
func (f *fixture) inWindow(win string) *paneInfo {
	out := f.tmux("list-panes", "-t", win, "-F", "#{pane_id}\t#{@aibox_role}")
	for _, l := range strings.Split(strings.TrimSpace(out), "\n") {
		if x := strings.Split(l, "\t"); len(x) == 2 && x[1] == "sidebar" {
			return &paneInfo{id: x[0], role: "sidebar"}
		}
	}
	return nil
}

// winPanes lists the panes of one window (fixture.panes lists the whole session).
func (f *fixture) winPanes(win string) []paneInfo {
	var out []paneInfo
	ids := strings.Fields(f.tmux("list-panes", "-t", win, "-F", "#{pane_id}"))
	for _, p := range f.panes(win) {
		for _, id := range ids {
			if p.id == id {
				out = append(out, p)
			}
		}
	}
	return out
}

func median(d []time.Duration) time.Duration {
	sort.Slice(d, func(i, j int) bool { return d[i] < d[j] })
	return d[len(d)/2]
}

const goodPayload = `{"version":"2.1.5","context_window":{"context_window_size":200000,"current_usage":{"input_tokens":10,"cache_creation_input_tokens":5,"cache_read_input_tokens":0}}}`

// holdLock takes the lock of the log, as another process that writes the log does.
func holdLock(t *testing.T, f *fixture) {
	t.Helper()
	logDir := filepath.Join(f.home, ".local", "state", "aibox", "logs")
	os.MkdirAll(logDir, 0o700)
	fd, err := syscall.Open(filepath.Join(logDir, "sidebar.log.lock"), syscall.O_CREAT|syscall.O_RDWR, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	if err := syscall.Flock(fd, syscall.LOCK_EX); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { syscall.Close(fd) })
}

func TestIngestDeadlineCoversEveryWait(t *testing.T) { // M1, SB-040, mutant V09
	f := newFixture(t, 160, 50, true)
	holdLock(t, f)
	var open []time.Duration
	for i := 0; i < 3; i++ { // the lock is held and standard input never ends
		pr, pw, _ := os.Pipe()
		_, code, d := f.run(f.ingestEnv(), pr, f.dir, "ingest", "--source", "claude-statusline")
		pw.Close()
		if code != 0 {
			t.Fatalf("exit %d", code)
		}
		open = append(open, d)
	}
	if m := median(open); m > 2300*time.Millisecond {
		t.Fatalf("ingest with a held log lock and an open standard input took %v (limit 2 s): %v", m, open)
	}
	// a complete document is stored although the lock of the log is held, and quickly: the log is opened only where it is written
	var full []time.Duration
	for i := 0; i < 3; i++ {
		os.RemoveAll(filepath.Join(f.home, ".local", "state", "aibox", "sidebar"))
		_, code, d := f.run(f.ingestEnv(), strings.NewReader(goodPayload), f.dir, "ingest", "--source", "claude-statusline")
		if code != 0 {
			t.Fatalf("exit %d", code)
		}
		if _, err := os.Stat(filepath.Join(f.home, ".local", "state", "aibox", "sidebar", "session-0.json")); err != nil {
			t.Fatalf("the record was not written with the log locked: %v", err)
		}
		full = append(full, d)
	}
	if m := median(full); m > 1500*time.Millisecond {
		t.Fatalf("a complete document took %v with the log locked: %v", m, full)
	}
	// a refused document needs the log: it waits for the lock a short time only (500 ms), not for the whole limit (mutant V09: 6 s)
	var refused []time.Duration
	for i := 0; i < 3; i++ {
		_, code, d := f.run(f.ingestEnv(), strings.NewReader("not json"), f.dir, "ingest", "--source", "claude-statusline")
		if code != 0 {
			t.Fatalf("exit %d", code)
		}
		refused = append(refused, d)
	}
	if m := median(refused); m > 1500*time.Millisecond {
		t.Fatalf("a refused document with the log locked took %v: %v", m, refused)
	}
	// the refusal path is inside the limit too
	pr, pw, _ := os.Pipe()
	defer pw.Close()
	if _, code, d := f.run(f.ingestEnv(), pr, f.dir, "ingest", "--source", "nope"); code != 0 || d > 2300*time.Millisecond {
		t.Fatalf("refusal: exit %d after %v", code, d)
	}
}

func TestIngestDoesNotHangOnAPipeInPlaceOfTheLog(t *testing.T) { // M1: no unbounded open on the path
	f := newFixture(t, 160, 50, true)
	logDir := filepath.Join(f.home, ".local", "state", "aibox", "logs")
	os.MkdirAll(logDir, 0o700)
	for _, name := range []string{"sidebar.log", "sidebar.log.lock"} {
		os.Remove(filepath.Join(logDir, name))
		if err := syscall.Mkfifo(filepath.Join(logDir, name), 0o600); err != nil {
			t.Fatal(err)
		}
		_, code, d := f.run(f.ingestEnv(), strings.NewReader("not json"), f.dir, "ingest", "--source", "claude-statusline")
		if code != 0 || d > 2300*time.Millisecond {
			t.Fatalf("%s as a pipe: exit %d after %v", name, code, d)
		}
		os.Remove(filepath.Join(logDir, name))
	}
}

func TestNothingIsCreatedWithoutAnAbsoluteHome(t *testing.T) { // SB-124, m6
	f := newFixture(t, 160, 50, true)
	cwd := filepath.Join(f.dir, "cwd")
	os.MkdirAll(cwd, 0o755)
	for _, env := range [][]string{
		{"PATH=" + os.Getenv("PATH"), "AIBOX_TEST_SB_MARKER_ROOT=" + f.markers},
		{"PATH=" + os.Getenv("PATH"), "HOME=", "AIBOX_TEST_SB_MARKER_ROOT=" + f.markers},
		{"PATH=" + os.Getenv("PATH"), "HOME=rel", "XDG_STATE_HOME=state", "AIBOX_TEST_SB_MARKER_ROOT=" + f.markers},
	} {
		out, code, _ := f.run(append(env, "TMUX="+f.sock+","+f.pid+",0"), strings.NewReader(goodPayload), cwd, "ingest", "--source", "claude-statusline")
		if code != 0 || out != "" {
			t.Fatalf("ingest %v: exit %d output %q", env, code, out)
		}
		for _, args := range [][]string{{"once", "--format", "json"}, {"open"}, {"close"}, {"toggle"}, {"fold"}, {"run", "--window", "@0", "--config", "/x"}} {
			out, code, _ := f.run(append(env, "TMUX="+f.sock+","+f.pid+",0"), nil, cwd, args...)
			if code != 3 || !strings.Contains(out, "invalid_input") || !strings.Contains(out, "HOME") {
				t.Fatalf("%v with %v: exit %d %q", args, env, code, out)
			}
		}
		if _, code, _ := f.run(env, nil, cwd, "--version"); code != 0 {
			t.Fatal("--version must work")
		}
		if left, _ := os.ReadDir(cwd); len(left) != 0 {
			t.Fatalf("files were created in the current directory: %v", left)
		}
	}
}

func TestSidebarEndsWithTheLastOtherPane(t *testing.T) { // SB-123, m4
	f := newFixture(t, 160, 50, true)
	f.tmux("new-window", "-d", "-t", "main", "sleep 600") // keeps the server alive
	win := f.window()
	f.tmux("split-window", "-d", "-h", "-t", win, "sleep 600")
	f.sb(nil, "open", "--window", win)
	waitFor(t, "the sidebar", 3*time.Second, func() bool { return f.sidebarPane(win) != nil })
	var other string
	for _, p := range f.winPanes(win) {
		if p.role != "sidebar" {
			other = p.id
			break
		}
	}
	f.tmux("kill-pane", "-t", other)
	time.Sleep(2500 * time.Millisecond)
	if f.sidebarPane(win) == nil {
		t.Fatal("the sidebar ended while another pane was left")
	}
	for _, p := range f.winPanes(win) {
		if p.role != "sidebar" {
			f.tmux("kill-pane", "-t", p.id)
		}
	}
	waitFor(t, "the sidebar to end with the last other pane (and its window)", 4*time.Second, func() bool {
		return !strings.Contains(f.tmux("list-windows", "-t", "main", "-F", "#{window_id}"), win)
	})
	if n := f.sidebarProcesses(); n != 0 {
		t.Fatalf("%d sidebar processes left", n)
	}
}

func TestSidebarEndsWithTheLastPaneAlsoWithRemainOnExit(t *testing.T) { // SB-123: kill-pane, not the exit of the process
	f := newFixture(t, 160, 50, true)
	f.tmux("new-window", "-d", "-t", "main", "sleep 600")
	f.tmux("set-option", "-g", "remain-on-exit", "on")
	win := f.window()
	f.sb(nil, "open", "--window", win)
	waitFor(t, "the sidebar", 3*time.Second, func() bool { return f.sidebarPane(win) != nil })
	var other string
	for _, p := range f.winPanes(win) {
		if p.role != "sidebar" {
			other = p.id
		}
	}
	f.tmux("respawn-pane", "-k", "-t", other, "sleep 1") // the process ends: a dead pane stays and counts as a pane
	waitFor(t, "a dead pane", 3*time.Second, func() bool { return strings.Contains(f.tmux("list-panes", "-t", win, "-F", "#{pane_dead}"), "1") })
	time.Sleep(2500 * time.Millisecond)
	if f.sidebarPane(win) == nil {
		t.Fatal("the sidebar ended while a dead pane of the user was left")
	}
	f.tmux("kill-pane", "-t", other)
	waitFor(t, "the sidebar to end", 4*time.Second, func() bool {
		return !strings.Contains(f.tmux("list-windows", "-t", "main", "-F", "#{window_id}"), win)
	})
}

func TestEnterChangesTheWindow(t *testing.T) { // mutant V13
	f := newFixture(t, 160, 50, true)
	a := f.window()
	f.tmux("new-window", "-d", "-t", "main")
	b := strings.TrimSpace(f.tmux("list-windows", "-t", "main", "-F", "#{window_id}")[len(a)+1:])
	pa, pb := f.winPanes(a)[0], f.winPanes(b)[0]
	f.signal(pa.id, "claude", "working", 1)
	f.signal(pb.id, "codex", "working", 1)
	f.tmux("select-window", "-t", a)
	f.sb(nil, "open", "--window", a)
	var sp *paneInfo
	waitFor(t, "rows", 4*time.Second, func() bool { sp = f.sidebarPane(a); return sp != nil && strings.Contains(f.capture(sp.id), "codex") })
	f.tmux("send-keys", "-t", sp.id, "j", "Enter")
	waitFor(t, "the window of the selected pane", 3*time.Second, func() bool {
		return strings.TrimSpace(f.tmux("display-message", "-p", "-t", "main", "#{window_id}")) == b
	})
}

func TestOpenAutoTargetsTheWindowOfTheFirstHarnessPane(t *testing.T) { // mutant V14, SB-050
	f := newFixture(t, 160, 50, true)
	a := f.window()
	f.tmux("new-window", "-d", "-t", "main")
	b := strings.TrimSpace(f.tmux("list-windows", "-t", "main", "-F", "#{window_id}")[len(a)+1:])
	f.signal(f.winPanes(b)[0].id, "claude", "working", 1)
	f.tmux("select-window", "-t", a)
	if _, e, code := f.sb(nil, "open", "--auto", "--window", a); code != 0 {
		t.Fatalf("%d %s", code, e)
	}
	waitFor(t, "the sidebar in the window of the harness pane", 3*time.Second, func() bool { return f.inWindow(b) != nil })
	if f.inWindow(a) != nil {
		t.Fatal("a sidebar was opened in the window that --window named")
	}
}

func TestPaneCommandQuotesThePathOfTheDefinition(t *testing.T) { // mutant V10
	f := newFixture(t, 160, 50, true)
	win := f.window()
	odd := filepath.Join(f.dir, "my proj; it's \"odd\"", ".devcontainer")
	os.MkdirAll(odd, 0o755)
	def := filepath.Join(odd, "devcontainer.json")
	os.WriteFile(def, []byte(`{"customizations":{"aibox":{"workspace":{"sidebar":{"enabled":true}}}}}`), 0o644)
	os.WriteFile(filepath.Join(f.markers, "terminal", "feature.json"), []byte(`{"configPath":"`+strings.NewReplacer(`\`, `\\`, `"`, `\"`).Replace(def)+`"}`), 0o644)
	if _, e, code := f.sb(nil, "open", "--window", win); code != 0 {
		t.Fatalf("%d %s", code, e)
	}
	waitFor(t, "the sidebar to draw", 4*time.Second, func() bool {
		p := f.sidebarPane(win)
		return p != nil && strings.Contains(f.capture(p.id), "Harnesses")
	})
	if !strings.Contains(f.tmux("list-panes", "-t", win, "-F", "#{pane_start_command}"), "'") {
		t.Fatal("the path is not quoted in the pane command")
	}
}

func TestEveryDragOfThePaneIsCorrected(t *testing.T) { // m1, SB-059
	f := newFixture(t, 160, 50, true)
	win := f.window()
	f.sb(nil, "open", "--window", win)
	waitFor(t, "the width", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 30 })
	for i := 0; i < 3; i++ {
		f.tmux("resize-pane", "-t", f.sidebarPane(win).id, "-x", "45")
		waitFor(t, "the correction", 4*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 30 })
	}
}

func TestFoldSetsTheOptionBeforeItResizes(t *testing.T) { // m2
	f := newFixture(t, 160, 50, true)
	win := f.window()
	f.sb(nil, "open", "--window", win)
	waitFor(t, "the pane", 3*time.Second, func() bool { return f.sidebarPane(win) != nil })
	_, from := tmuxCalls(t, f.trace, 1<<62)
	f.sb(nil, "fold", "--window", win)
	cmds, _ := tmuxCalls(t, f.trace, from)
	set, resize := -1, -1
	for i, c := range cmds {
		if c == "set-option" && set < 0 {
			set = i
		}
		if c == "resize-pane" && resize < 0 {
			resize = i
		}
	}
	if set < 0 || resize < 0 || set > resize {
		t.Fatalf("order of the calls: %v", cmds)
	}
}

func TestARecordsDirectoryThatIsALinkIsRefused(t *testing.T) { // m7
	f := newFixture(t, 160, 50, true)
	target := filepath.Join(f.dir, "elsewhere")
	os.MkdirAll(target, 0o755)
	state := filepath.Join(f.home, ".local", "state", "aibox")
	os.MkdirAll(state, 0o700)
	if err := os.Symlink(target, filepath.Join(state, "sidebar")); err != nil {
		t.Fatal(err)
	}
	if _, code, _ := f.run(f.ingestEnv(), strings.NewReader(goodPayload), f.dir, "ingest", "--source", "claude-statusline"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if fi, _ := os.Stat(target); fi.Mode().Perm() != 0o755 {
		t.Fatalf("the mode of the target of the link changed to %v", fi.Mode().Perm())
	}
	if left, _ := os.ReadDir(target); len(left) != 0 {
		t.Fatalf("a record was written through the link: %v", left)
	}
}

func TestAMissingDefinitionIsNamed(t *testing.T) { // m9
	f := newFixture(t, 160, 50, true)
	win := f.window()
	os.WriteFile(filepath.Join(f.markers, "terminal", "feature.json"), []byte(`{}`), 0o644)
	sub := filepath.Join(f.dir, "proj", "src")
	os.MkdirAll(sub, 0o755)
	cmd := exec.Command(filepath.Join(binDir, "aibox-sidebar"), "open", "--window", win)
	cmd.Env = append(append([]string{}, f.env...), "TMUX="+f.sock+","+f.pid+",0")
	cmd.Dir = sub
	out, _ := cmd.CombinedOutput()
	if !strings.Contains(string(out), "sidebar_disabled") || !strings.Contains(string(out), "no definition") || strings.Contains(string(out), "is not true") {
		t.Fatalf("message: %q", out)
	}
}
