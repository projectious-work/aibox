//go:build sbtest

package main

// Black-box tests of the built helper against a real tmux on a private socket (journeys J-SB-12 to J-SB-17 of
// harness-sidebar@v2). They build the helper with the tag sbtest, which is the tag of this file, and need tmux.

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"
)

var (
	buildOnce sync.Once
	binDir    string
	buildErr  error
)

func binary(t *testing.T) string {
	t.Helper()
	buildOnce.Do(func() {
		binDir, buildErr = os.MkdirTemp("", "aibox-sidebar-bin")
		if buildErr != nil {
			return
		}
		out, err := exec.Command("go", "build", "-tags", "sbtest", "-o", filepath.Join(binDir, "aibox-sidebar"), ".").CombinedOutput()
		if err != nil {
			buildErr = fmt.Errorf("%v: %s", err, out)
		}
	})
	if buildErr != nil {
		t.Fatal(buildErr)
	}
	return binDir
}

type fixture struct {
	t                               *testing.T
	dir, sock, home, markers, trace string
	env                             []string
	pid                             string
}

func tmuxPath(t *testing.T) string {
	p, err := exec.LookPath("tmux")
	if err != nil {
		t.Skip("tmux is not installed")
	}
	return p
}

func newFixture(t *testing.T, w, h int, enabled bool) *fixture {
	t.Helper()
	tmuxPath(t)
	bin := binary(t)
	dir, err := os.MkdirTemp("", "sb")
	if err != nil {
		t.Fatal(err)
	}
	f := &fixture{t: t, dir: dir, sock: filepath.Join(dir, "t.sock"), home: filepath.Join(dir, "home"), markers: filepath.Join(dir, "m"), trace: filepath.Join(dir, "trace.jsonl")}
	for _, d := range []string{f.home, filepath.Join(f.markers, "terminal"), filepath.Join(f.markers, "sidebar"), filepath.Join(f.markers, "1.0.0", "sidebar"), filepath.Join(dir, "proj", ".devcontainer")} {
		os.MkdirAll(d, 0o755)
	}
	def := filepath.Join(dir, "proj", ".devcontainer", "devcontainer.json")
	os.WriteFile(filepath.Join(f.markers, "terminal", "feature.json"), []byte(`{"configPath":"`+def+`"}`), 0o644)
	os.WriteFile(filepath.Join(f.markers, "sidebar", "feature.json"), []byte(`{"featureVersion":"1.0.0","assetRoot":"/x/","items":[]}`), 0o644)
	os.WriteFile(filepath.Join(f.markers, "1.0.0", "sidebar", "pins.json"), []byte(`{"schemaVersion":"aibox.sidebar-pins/v1","sources":[{"name":"claude-statusline","kind":"provider-source","harness":"claude","verifiedVersion":"2.1","metrics":{"context":"verified","fiveHour":"verified","weekly":"verified"},"check":"x"}]}`), 0o644)
	body := `{"customizations":{"aibox":{"workspace":{"sidebar":{"enabled":` + strconv.FormatBool(enabled) + `}}}}}`
	os.WriteFile(def, []byte(body), 0o644)
	f.env = []string{"HOME=" + f.home, "XDG_STATE_HOME=" + filepath.Join(f.home, ".local", "state"), "AIBOX_TEST_SB_MARKER_ROOT=" + f.markers,
		"AIBOX_TEST_SB_TRACE=" + f.trace, "PATH=" + bin + ":" + os.Getenv("PATH"), "TERM=xterm", "LC_ALL=C", "TMUX_TMPDIR=" + dir}
	cmd := exec.Command("tmux", "-S", f.sock, "-f", "/dev/null", "new-session", "-d", "-x", strconv.Itoa(w), "-y", strconv.Itoa(h), "-s", "main")
	cmd.Env = f.env
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("tmux: %v %s", err, out)
	}
	f.pid = strings.TrimSpace(f.tmux("display-message", "-p", "#{pid}"))
	t.Cleanup(func() {
		exec.Command("tmux", "-S", f.sock, "kill-server").Run()
		os.RemoveAll(dir)
	})
	return f
}

func (f *fixture) tmux(args ...string) string {
	f.t.Helper()
	cmd := exec.Command("tmux", append([]string{"-u", "-S", f.sock}, args...)...)
	cmd.Env = f.env
	out, err := cmd.CombinedOutput()
	if err != nil {
		f.t.Fatalf("tmux %v: %v %s", args, err, out)
	}
	return string(out)
}

func (f *fixture) window() string {
	return strings.TrimSpace(f.tmux("display-message", "-p", "-t", "main", "#{window_id}"))
}

// sb runs the helper as a process of the tmux server of the fixture (TMUX set) with extra environment.
func (f *fixture) sb(extra []string, args ...string) (string, string, int) {
	cmd := exec.Command(filepath.Join(binDir, "aibox-sidebar"), args...)
	cmd.Env = append(append([]string{}, f.env...), "TMUX="+f.sock+","+f.pid+",0")
	cmd.Env = append(cmd.Env, extra...)
	cmd.Dir = filepath.Join(f.dir, "proj")
	var o, e strings.Builder
	cmd.Stdout, cmd.Stderr = &o, &e
	err := cmd.Run()
	code := 0
	if ee, ok := err.(*exec.ExitError); ok {
		code = ee.ExitCode()
	} else if err != nil {
		f.t.Fatal(err)
	}
	return o.String(), e.String(), code
}

type paneInfo struct {
	id, role, cmd   string
	left, top, w, h int
	active          bool
}

func (f *fixture) panes(target string) []paneInfo {
	out := f.tmux("list-panes", "-s", "-t", target, "-F", "#{pane_id}\t#{@aibox_role}\t#{pane_current_command}\t#{pane_left}\t#{pane_top}\t#{pane_width}\t#{pane_height}\t#{pane_active}")
	var ps []paneInfo
	for _, l := range strings.Split(strings.TrimSpace(out), "\n") {
		x := strings.Split(l, "\t")
		n := func(s string) int { v, _ := strconv.Atoi(s); return v }
		ps = append(ps, paneInfo{x[0], x[1], x[2], n(x[3]), n(x[4]), n(x[5]), n(x[6]), x[7] == "1"})
	}
	return ps
}

func (f *fixture) sidebarPane(target string) *paneInfo {
	for _, p := range f.panes(target) {
		if p.role == "sidebar" {
			q := p
			return &q
		}
	}
	return nil
}

func waitFor(t *testing.T, what string, d time.Duration, ok func() bool) {
	t.Helper()
	end := time.Now().Add(d)
	for time.Now().Before(end) {
		if ok() {
			return
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for %s", what)
}

func (f *fixture) capture(pane string) string { return f.tmux("capture-pane", "-p", "-t", pane) }

func (f *fixture) signal(pane, harness, state string, age int, extra ...string) {
	f.tmux("set-option", "-p", "-t", pane, "@aibox_attention_harness", harness)
	f.tmux("set-option", "-p", "-t", pane, "@aibox_attention_state", state)
	f.tmux("set-option", "-p", "-t", pane, "@aibox_attention_updated", strconv.FormatInt(time.Now().Unix()-int64(age), 10))
	if len(extra) > 0 {
		f.tmux("set-option", "-p", "-t", pane, "@aibox_attention_message", extra[0])
	}
}

// sidebarProcesses counts the sidebar panes of this fixture only: the processes of the whole host are visible (--pid=host) and other tests, jobs and
// users run their own sidebars. A pane process carries TMUX=<socket of its server> in its environment.
func (f *fixture) sidebarProcesses() int {
	n := 0
	entries, _ := os.ReadDir("/proc")
	for _, e := range entries {
		if data, err := os.ReadFile(filepath.Join("/proc", e.Name(), "cmdline")); err == nil && strings.Contains(string(data), "aibox-sidebar\x00run") {
			if env, err := os.ReadFile(filepath.Join("/proc", e.Name(), "environ")); err == nil && strings.Contains(string(env), "TMUX="+f.sock+",") {
				n++
			}
		}
	}
	return n
}

func TestOpenFoldToggleCloseLeaveNothing(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	f.tmux("split-window", "-h", "-t", "main")
	win := f.window()
	before := f.panes(win)
	_, _, code := f.sb([]string{"NO_COLOR=1"}, "open", "--window", win)
	if code != 0 {
		t.Fatalf("open: %d", code)
	}
	var sp *paneInfo
	waitFor(t, "the sidebar pane", 3*time.Second, func() bool { sp = f.sidebarPane(win); return sp != nil && sp.cmd == "aibox-sidebar" })
	if sp.left != 0 || sp.h != 50 || sp.w != 30 || sp.active {
		t.Fatalf("pane geometry or focus wrong: %+v", sp)
	}
	for _, p := range f.panes(win) {
		if p.role != "sidebar" && p.left <= sp.left {
			t.Fatalf("another pane is not right of the sidebar: %+v", p)
		}
	}
	// NO_COLOR of the shell that ran open reaches the pane process (SB-050, SB-082).
	pid := strings.TrimSpace(f.tmux("display-message", "-p", "-t", sp.id, "#{pane_pid}"))
	if env, _ := os.ReadFile("/proc/" + pid + "/environ"); !strings.Contains(string(env), "NO_COLOR=1") {
		t.Fatalf("NO_COLOR is not in the environment of the pane process")
	}
	if _, _, c := f.sb(nil, "open", "--window", win); c != 0 || len(f.panes(win)) != len(before)+1 {
		t.Fatalf("a second open must change nothing")
	}
	f.sb(nil, "fold", "--window", win)
	waitFor(t, "the strip", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 4 })
	f.sb(nil, "fold", "--window", win)
	waitFor(t, "the width", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 30 })
	if _, _, c := f.sb(nil, "close", "--window", win); c != 0 {
		t.Fatal("close failed")
	}
	waitFor(t, "no sidebar pane", 3*time.Second, func() bool { return f.sidebarPane(win) == nil })
	after := f.panes(win)
	if len(after) != len(before) {
		t.Fatalf("panes: %v -> %v", before, after)
	}
	for i := range before {
		if before[i].id != after[i].id || before[i].cmd != after[i].cmd {
			t.Fatalf("a pane changed: %v -> %v", before[i], after[i])
		}
	}
	if _, _, c := f.sb(nil, "close", "--window", win); c != 0 {
		t.Fatal("a second close must succeed")
	}
	for i := 0; i < 2; i++ {
		f.sb(nil, "toggle", "--window", win)
		waitFor(t, "toggle open", 3*time.Second, func() bool { return f.sidebarPane(win) != nil })
		f.sb(nil, "toggle", "--window", win)
		waitFor(t, "toggle close", 3*time.Second, func() bool { return f.sidebarPane(win) == nil })
	}
	waitFor(t, "no process left", 3*time.Second, func() bool { return f.sidebarProcesses() == 0 })
	if got := strings.TrimSpace(f.tmux("show-options", "-v", "-t", "main", stateOption)); got != "hidden" {
		t.Fatalf("session option %q", got)
	}
	if len(strings.Split(strings.TrimSpace(f.tmux("list-windows", "-t", "main")), "\n")) != 1 {
		t.Fatal("a window was created")
	}
}

func TestLayoutsAtEverySize(t *testing.T) {
	for _, c := range []struct {
		w, h int
		code string // refusal code, "" where the pane opens
		pane int    // expected width of the pane
	}{
		{200, 50, "", 30}, {100, 40, "", 30}, {80, 40, "", 30}, {79, 40, "", 4}, {60, 30, "", 4}, {40, 20, "", 4},
		{39, 20, "terminal_too_narrow", 0}, {80, 8, "", 30}, {80, 7, "terminal_too_small", 0},
	} {
		t.Run(fmt.Sprintf("%dx%d", c.w, c.h), func(t *testing.T) {
			f := newFixture(t, c.w, c.h, true)
			win := f.window()
			_, errOut, code := f.sb(nil, "open", "--window", win)
			if c.code != "" {
				if code != 3 || !strings.Contains(errOut, c.code) || f.sidebarPane(win) != nil {
					t.Fatalf("code %d %q", code, errOut)
				}
				return
			}
			if code != 0 {
				t.Fatalf("open: %d %s", code, errOut)
			}
			waitFor(t, "the pane", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == c.pane })
			for _, p := range f.panes(win) {
				if p.role != "sidebar" && c.w == 80 && p.w < 36 {
					t.Fatalf("another pane is only %d columns wide", p.w)
				}
			}
		})
	}
}

func TestResizeCollapsesAndExpands(t *testing.T) {
	f := newFixture(t, 200, 50, true)
	win := f.window()
	f.sb(nil, "open", "--window", win)
	waitFor(t, "expanded", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 30 })
	f.tmux("resize-window", "-t", win, "-x", "70", "-y", "30")
	waitFor(t, "auto collapse", 6*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 4 })
	f.tmux("resize-window", "-t", win, "-x", "120", "-y", "30")
	waitFor(t, "expand again", 6*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 30 })
}

func TestDisabledAndEnvironmentRefusals(t *testing.T) {
	f := newFixture(t, 160, 50, false)
	win := f.window()
	for _, cmd := range []string{"open", "toggle", "expand", "collapse", "fold"} {
		_, e, code := f.sb(nil, cmd, "--window", win)
		if code != 3 || !strings.Contains(e, "sidebar_disabled") {
			t.Errorf("%s: %d %q", cmd, code, e)
		}
	}
	if _, _, code := f.sb(nil, "open", "--auto", "--window", win); code != 0 || f.sidebarPane(win) != nil {
		t.Fatal("open --auto must do nothing")
	}
	_, e, code := f.sb(nil, "once", "--format", "xml")
	var doc map[string]any
	if code != 2 || json.Unmarshal([]byte(e), &doc) == nil && doc["code"] != "usage_error" {
		t.Fatalf("xml: %d %q", code, e)
	}
	_, e, code = f.sb(nil, "once", "--format", "json", "--bogus")
	if code != 2 || !strings.Contains(e, `"code":"usage_error"`) {
		t.Fatalf("bogus: %d %q", code, e)
	}
	os.Remove(filepath.Join(f.markers, "terminal", "feature.json"))
	if _, e, code := f.sb(nil, "open", "--window", win); code != 4 || !strings.Contains(e, "terminal_feature_missing") {
		t.Fatalf("no terminal: %d %q", code, e)
	}
	if o, _, code := f.sb(nil, "once", "--format", "json"); code != 0 || !strings.Contains(o, `"terminalFeature":false`) {
		t.Fatalf("once without the marker: %d %q", code, o)
	}
	if _, _, code := f.sb(nil, "--version"); code != 0 {
		t.Fatal("--version")
	}
}

func TestLiveStateSessionScopingAndLocale(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	win := f.window()
	f.tmux("split-window", "-h", "-t", "main")
	f.tmux("split-window", "-v", "-t", "main")
	ps := f.panes(win)
	f.tmux("new-session", "-d", "-s", "other", "-x", "160", "-y", "50")
	other := strings.TrimSpace(f.tmux("display-message", "-p", "-t", "other", "#{pane_id}"))
	f.signal(other, "claude", "working", 1)
	f.signal(ps[0].id, "claude", "working", 1)
	f.signal(ps[1].id, "claude", "question", 5, "approve h\u00e9llo w\u00f6rld?")
	f.signal(ps[2].id, "codex", "done", 5)
	f.sb(nil, "open", "--window", win)
	var sp *paneInfo
	waitFor(t, "the pane", 3*time.Second, func() bool { sp = f.sidebarPane(win); return sp != nil })
	waitFor(t, "rows", 4*time.Second, func() bool {
		c := f.capture(sp.id)
		return strings.Contains(c, "claude 2") && strings.Contains(c, "codex")
	})
	screen := f.capture(sp.id)
	if !strings.Contains(screen, "waiting for you") {
		t.Fatalf("the sidebar shows another set of rows:\n%s", screen)
	}
	for _, loc := range [][]string{{"LC_ALL=C"}, {"LC_ALL=", "LANG="}, {"LC_ALL=en_US.UTF-8"}} {
		out, _, code := f.sb(append([]string{"TMUX_PANE=" + ps[0].id}, loc...), "once", "--format", "json")
		var snap struct {
			Harnesses []struct{ PaneID, Harness, Label, State, Message string } `json:"harnesses"`
		}
		if code != 0 || json.Unmarshal([]byte(out), &snap) != nil || len(snap.Harnesses) != 3 {
			t.Fatalf("%v: %d %q", loc, code, out)
		}
		var msg string
		for _, h := range snap.Harnesses {
			if h.State == "waiting_for_user" {
				msg = h.Message
			}
			if h.PaneID == other {
				t.Fatalf("a pane of the other session is listed")
			}
		}
		if msg != "approve h\u00e9llo w\u00f6rld?" {
			t.Fatalf("%v: message %q", loc, msg)
		}
	}
	// a pane that is working with a shell in the foreground stays working; a done pane with a shell is stopped
	out, _, _ := f.sb([]string{"TMUX_PANE=" + ps[0].id}, "once", "--format", "json")
	if !strings.Contains(out, `"state":"working"`) || !strings.Contains(out, `"state":"stopped"`) {
		t.Fatalf("states: %s", out)
	}
	// a pane that is killed disappears
	f.tmux("kill-pane", "-t", ps[2].id)
	waitFor(t, "the killed pane to go", 4*time.Second, func() bool { return !strings.Contains(f.capture(sp.id), "codex") })
	// the other session has its own sidebar only on request
	otherWin := strings.TrimSpace(f.tmux("display-message", "-p", "-t", "other", "#{window_id}"))
	f.sb(nil, "toggle", "--window", otherWin)
	waitFor(t, "second sidebar", 3*time.Second, func() bool { return f.sidebarPane(otherWin) != nil })
	if f.sidebarPane(win) == nil {
		t.Fatal("the first sidebar was closed by a toggle of the other window")
	}
	if strings.Contains(f.capture(f.sidebarPane(otherWin).id), "claude 2") {
		t.Fatalf("the other sidebar lists the panes of another session:\n%s", f.capture(f.sidebarPane(otherWin).id))
	}
}

func TestKeysInThePane(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	win := f.window()
	f.tmux("split-window", "-h", "-t", "main")
	ps := f.panes(win)
	f.signal(ps[0].id, "claude", "working", 1)
	f.signal(ps[1].id, "codex", "working", 1)
	f.sb(nil, "open", "--window", win)
	var sp *paneInfo
	waitFor(t, "rows", 4*time.Second, func() bool {
		sp = f.sidebarPane(win)
		return sp != nil && strings.Contains(f.capture(sp.id), "codex")
	})
	f.tmux("select-pane", "-t", ps[0].id)
	f.tmux("send-keys", "-t", sp.id, "j")
	waitFor(t, "the marker on the second row", 3*time.Second, func() bool { return strings.Contains(f.capture(sp.id), ">* codex") })
	f.tmux("send-keys", "-t", sp.id, "Enter")
	waitFor(t, "focus on the harness pane", 3*time.Second, func() bool { return strings.TrimSpace(f.tmux("display-message", "-p", "#{pane_id}")) == ps[1].id })
	f.tmux("send-keys", "-t", sp.id, "x", "z", "Space")
	f.tmux("send-keys", "-t", sp.id, "?")
	waitFor(t, "the key list", 3*time.Second, func() bool { return strings.Contains(f.capture(sp.id), "this list") })
	f.tmux("send-keys", "-t", sp.id, "c")
	waitFor(t, "fold by key", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 4 })
	f.tmux("send-keys", "-t", sp.id, "q")
	waitFor(t, "close by key", 3*time.Second, func() bool { return f.sidebarPane(win) == nil })
	if got := strings.TrimSpace(f.tmux("show-options", "-v", "-t", "main", stateOption)); got != "hidden" {
		t.Fatalf("option %q", got)
	}
	// nothing was typed into another pane
	for _, p := range f.panes(win) {
		if c := f.capture(p.id); strings.Contains(c, "xz") || strings.Contains(c, "Space") {
			t.Fatalf("keys reached another pane: %q", c)
		}
	}
}

// tmuxCalls returns the commands of the trace after the given offset.
func tmuxCalls(t *testing.T, path string, from int64) (cmds []string, size int64) {
	data, _ := os.ReadFile(path)
	size = int64(len(data))
	if from > size {
		from = size
	}
	for _, l := range strings.Split(strings.TrimSpace(string(data[from:])), "\n") {
		var e struct{ Kind, Command string }
		if json.Unmarshal([]byte(l), &e) == nil && e.Kind == "tmux" {
			cmds = append(cmds, e.Command)
		}
	}
	return
}

func TestCadenceHiddenAndStorm(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	win := f.window()
	for i := 0; i < 5; i++ {
		f.tmux("split-window", "-h", "-t", "main")
		f.tmux("select-layout", "-t", "main", "tiled")
	}
	for i, p := range f.panes(win) {
		f.signal(p.id, "claude", "working", i)
	}
	f.sb(nil, "open", "--window", win)
	waitFor(t, "the pane", 3*time.Second, func() bool { return f.sidebarPane(win) != nil })
	time.Sleep(1500 * time.Millisecond)
	_, from := tmuxCalls(t, f.trace, 1<<62)
	// a storm of 100 signals and 100 ingests per second for 4 seconds
	stop := make(chan struct{})
	var wg sync.WaitGroup
	payload := `{"version":"2.1.5","context_window":{"context_window_size":200000,"current_usage":{"input_tokens":10,"cache_creation_input_tokens":5,"cache_read_input_tokens":0}}}`
	for w := 0; w < 4; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				select {
				case <-stop:
					return
				default:
				}
				cmd := exec.Command(filepath.Join(binDir, "aibox-sidebar"), "ingest", "--source", "claude-statusline")
				cmd.Env = append(append([]string{}, f.env...), "TMUX="+f.sock+","+f.pid+",0", "TMUX_PANE=%0")
				cmd.Stdin = strings.NewReader(payload)
				start := time.Now()
				if out, err := cmd.CombinedOutput(); err != nil || len(out) != 0 || time.Since(start) > 2*time.Second {
					t.Errorf("ingest: %v %q", err, out)
				}
				time.Sleep(30 * time.Millisecond)
			}
		}()
	}
	start := time.Now()
	for time.Since(start) < 4*time.Second {
		f.tmux("set-option", "-p", "-t", "%0", "@aibox_attention_state", "working")
		time.Sleep(10 * time.Millisecond)
	}
	close(stop)
	wg.Wait()
	cmds, size := tmuxCalls(t, f.trace, from)
	lists := 0
	for _, c := range cmds {
		if c == "list-panes" {
			lists++
		} else if c != "show-options" && c != "display-message" {
			t.Errorf("unexpected tmux call during the storm: %s", c)
		}
	}
	if lists > 6 || lists < 3 {
		t.Fatalf("%d list-panes calls in 4 seconds", lists)
	}
	// hidden: after close no tmux call and no record read for 2.5 seconds
	f.sb(nil, "close", "--window", win)
	waitFor(t, "closed", 3*time.Second, func() bool { return f.sidebarPane(win) == nil })
	time.Sleep(300 * time.Millisecond)
	_, mark := tmuxCalls(t, f.trace, size)
	time.Sleep(2500 * time.Millisecond)
	if _, end := tmuxCalls(t, f.trace, 0); end != mark {
		t.Fatalf("the trace grew while the sidebar was hidden")
	}
}

func TestHangingTmuxAndStoppedSidebar(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	win := f.window()
	hang := filepath.Join(f.dir, "hang")
	os.WriteFile(hang, []byte("#!/bin/sh\nexec sleep 30\n"), 0o755)
	start := time.Now()
	out, _, code := f.sb([]string{"AIBOX_TEST_SB_TMUX=" + hang}, "once", "--format", "json")
	if code != 0 || time.Since(start) > 4*time.Second || !strings.Contains(out, `"ok":false`) || !strings.Contains(out, `"snippetIncluded":null`) || !strings.Contains(out, `"harnesses":[]`) {
		t.Fatalf("hanging tmux: %d %v %s", code, time.Since(start), out)
	}
	// a stopped sidebar does not block another pane
	f.sb(nil, "open", "--window", win)
	var sp *paneInfo
	waitFor(t, "the pane", 3*time.Second, func() bool { sp = f.sidebarPane(win); return sp != nil && sp.cmd == "aibox-sidebar" })
	if n := f.sidebarProcesses(); n != 1 {
		t.Fatalf("the count of this fixture's sidebar processes is %d, want 1 (the count would be vacuous)", n)
	}
	pid := strings.TrimSpace(f.tmux("display-message", "-p", "-t", sp.id, "#{pane_pid}"))
	p, _ := strconv.Atoi(pid)
	proc, _ := os.FindProcess(p)
	proc.Signal(sigstop)
	defer proc.Signal(sigcont)
	other := f.panes(win)[len(f.panes(win))-1].id
	f.tmux("send-keys", "-t", other, "echo alive-$((6*7))", "Enter")
	waitFor(t, "an answer from another pane", 3*time.Second, func() bool { return strings.Contains(f.capture(other), "alive-42") })
	proc.Signal(sigcont)
	f.sb(nil, "close", "--window", win)
	waitFor(t, "exit", 2*time.Second, func() bool { return f.sidebarProcesses() == 0 })
}

func TestIngestFilesAndSecrets(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	canary := "sk-ant-CANARY-0f9a8b7c6d5e4f3a2b1c"
	provider := filepath.Join(f.home, ".claude", "settings.json")
	os.MkdirAll(filepath.Dir(provider), 0o755)
	os.WriteFile(provider, []byte(canary), 0o600)
	payload := `{"version":"2.1.5","apiKey":"` + canary + `","session_id":"s1","transcript_path":"/x/t.jsonl","cwd":"/work","context_window":{"context_window_size":200000,"current_usage":{"input_tokens":10,"cache_creation_input_tokens":5,"cache_read_input_tokens":0}}}`
	run := func(in string) {
		cmd := exec.Command(filepath.Join(binDir, "aibox-sidebar"), "ingest", "--source", "claude-statusline")
		cmd.Env = append(append([]string{}, f.env...), "TMUX="+f.sock+","+f.pid+",0", "TMUX_PANE=%0", "ANTHROPIC_API_KEY="+canary)
		cmd.Stdin = strings.NewReader(in)
		if out, err := cmd.CombinedOutput(); err != nil || len(out) != 0 {
			t.Fatalf("ingest: %v %q", err, out)
		}
	}
	run(payload)
	run("not json")
	dir := filepath.Join(f.home, ".local", "state", "aibox", "sidebar")
	rec, err := os.ReadFile(filepath.Join(dir, "session-0.json"))
	if err != nil || !strings.Contains(string(rec), `"usedTokens":15`) {
		t.Fatalf("record: %v %s", err, rec)
	}
	fi, _ := os.Stat(dir)
	if fi.Mode().Perm() != 0o700 {
		t.Fatalf("directory mode %v", fi.Mode().Perm())
	}
	var all strings.Builder
	filepath.Walk(f.home, func(p string, i os.FileInfo, _ error) error {
		if i != nil && i.Mode().IsRegular() && p != provider {
			b, _ := os.ReadFile(p)
			all.Write(b)
		}
		return nil
	})
	for _, bad := range []string{canary, "transcript_path", "session_id", "/work"} {
		if strings.Contains(all.String(), bad) {
			t.Fatalf("%q reached a file", bad)
		}
	}
	if b, _ := os.ReadFile(provider); string(b) != canary {
		t.Fatal("the provider file changed")
	}
	if !strings.Contains(all.String(), `"reason":"invalid_json"`) {
		t.Fatalf("no source_failed event: %s", all.String())
	}
	// an input that never ends ends within 2 seconds
	cmd := exec.Command(filepath.Join(binDir, "aibox-sidebar"), "ingest", "--source", "claude-statusline")
	cmd.Env = append(f.env, "TMUX="+f.sock+","+f.pid+",0")
	pr, pw, _ := os.Pipe()
	cmd.Stdin = pr
	defer pw.Close()
	start := time.Now()
	if err := cmd.Run(); err != nil || time.Since(start) > 2*time.Second {
		t.Fatalf("endless input: %v %v", err, time.Since(start))
	}
}

func TestSnippetKeysAndAttachHook(t *testing.T) {
	f := newFixture(t, 160, 50, true)
	win := f.window()
	snippet, _ := filepath.Abs("../../docs/specs/harness-sidebar/v2/fixtures/snippet/sidebar.tmux.conf")
	before := f.tmux("list-keys", "-T", "prefix")
	f.tmux("source-file", "-q", snippet)
	after := f.tmux("list-keys", "-T", "prefix")
	added := 0
	for _, l := range strings.Split(after, "\n") {
		if l != "" && !strings.Contains(before, l) {
			added++
			if !strings.Contains(l, "aibox-sidebar") || !(strings.Contains(l, " S ") || strings.Contains(l, " e ")) {
				t.Errorf("unexpected binding: %s", l)
			}
		}
	}
	if added != 2 {
		t.Fatalf("the snippet changed %d bindings", added)
	}
	out, _, _ := f.sb([]string{"TMUX_PANE=%0"}, "once", "--format", "json")
	if !strings.Contains(out, `"snippetIncluded":true`) || !strings.Contains(out, `"keysBound":true`) {
		t.Fatalf("once does not see the keys: %s", out)
	}
	// the command of the key runs the helper with the window of the key
	f.tmux("run-shell", "-t", "main", "aibox-sidebar toggle --window '#{window_id}'")
	waitFor(t, "open by key command", 3*time.Second, func() bool { return f.sidebarPane(win) != nil })
	f.tmux("run-shell", "-t", "main", "aibox-sidebar fold --window '#{window_id}'")
	waitFor(t, "fold by key command", 3*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 4 })
	f.tmux("run-shell", "-t", "main", "aibox-sidebar toggle --window '#{window_id}'")
	waitFor(t, "close by key command", 3*time.Second, func() bool { return f.sidebarPane(win) == nil })
	// the hook opens the sidebar at the first attach, in the state of the option, and not again at the second client
	f.tmux("set-option", "-t", "main", stateOption, "collapsed")
	attach := func() *exec.Cmd {
		cmd := exec.Command("tmux", "-u", "-S", f.sock, "-C", "attach", "-t", "main")
		cmd.Env = f.env
		pr, pw, _ := os.Pipe()
		cmd.Stdin = pr
		t.Cleanup(func() { pw.Close() })
		if err := cmd.Start(); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { cmd.Process.Kill(); cmd.Wait() })
		return cmd
	}
	attach()
	waitFor(t, "open on attach", 4*time.Second, func() bool { p := f.sidebarPane(win); return p != nil && p.w == 4 })
	attach()
	time.Sleep(800 * time.Millisecond)
	n := 0
	for _, p := range f.panes(win) {
		if p.role == "sidebar" {
			n++
		}
	}
	if n != 1 {
		t.Fatalf("%d sidebar panes after the second client", n)
	}
	// hidden stays hidden on attach
	f.sb(nil, "close", "--window", win)
	waitFor(t, "closed", 3*time.Second, func() bool { return f.sidebarPane(win) == nil })
	attach()
	time.Sleep(800 * time.Millisecond)
	if f.sidebarPane(win) != nil {
		t.Fatal("the hook opened a hidden sidebar")
	}
}
