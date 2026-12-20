//go:build sbtest

package main

// Tests of the corrections after the verification round 2 of V1-17.

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// hostileProgram starts a program with the given name in the pane (tmux runs an argument vector of several words without a shell).
func (f *fixture) hostileProgram(pane, name string) {
	f.t.Helper()
	sleep, err := exec.LookPath("sleep")
	if err != nil {
		f.t.Fatal(err)
	}
	exe := filepath.Join(f.dir, "proj", name)
	if err := os.Symlink(sleep, exe); err != nil {
		f.t.Fatal(err)
	}
	f.tmux("respawn-pane", "-k", "-t", pane, exe, "600")
	time.Sleep(300 * time.Millisecond)
}

func TestAForgedRowOfAProgramNameClosesNoPane(t *testing.T) { // SB-002, SB-058
	f := newFixture(t, 160, 50, true)
	win := f.window()
	f.tmux("split-window", "-d", "-h", "-t", win, "sleep 600")
	ps := f.winPanes(win)
	victim, host := ps[0].id, ps[1].id
	row := strings.Join([]string{victim, win, "160", "50", f.pid, "0", "bash", "sidebar", "", "", "", "", ""}, "\t")
	f.hostileProgram(host, "zz\n"+row+"\nq")
	for _, cmd := range []string{"close", "toggle", "fold", "close"} {
		f.sb(nil, cmd, "--window", win)
		ids := strings.Fields(f.tmux("list-panes", "-t", win, "-F", "#{pane_id}"))
		if !strings.Contains(" "+strings.Join(ids, " ")+" ", " "+victim+" ") {
			t.Fatalf("%s closed the pane %s of the user: %v", cmd, victim, ids)
		}
	}
}

func TestTheSidebarStaysBesideAPaneWithATabInItsProgramName(t *testing.T) { // SB-123
	f := newFixture(t, 160, 50, true)
	win := f.window()
	other := f.winPanes(win)[0].id
	f.sb(nil, "open", "--window", win)
	waitFor(t, "the sidebar", 3*time.Second, func() bool { return f.inWindow(win) != nil })
	f.hostileProgram(other, "a\tb")
	time.Sleep(2500 * time.Millisecond)
	if f.inWindow(win) == nil {
		t.Fatal("the sidebar ended although a pane of the user is left")
	}
}

func TestTwoCommandsAtOnceLeaveOneSidebar(t *testing.T) { // SB-050
	for i := 0; i < 6; i++ {
		f := newFixture(t, 160, 50, true)
		win := f.window()
		var cmds []*exec.Cmd
		for j := 0; j < 3; j++ {
			c := exec.Command(filepath.Join(binDir, "aibox-sidebar"), "open", "--auto", "--window", win)
			c.Env = append(append([]string{}, f.env...), "TMUX="+f.sock+","+f.pid+",0")
			c.Dir = filepath.Join(f.dir, "proj")
			if err := c.Start(); err != nil {
				t.Fatal(err)
			}
			cmds = append(cmds, c)
		}
		for _, c := range cmds {
			if err := c.Wait(); err != nil {
				t.Fatal(err)
			}
		}
		if n := strings.Count(f.tmux("list-panes", "-t", win, "-F", "#{@aibox_role}"), "sidebar"); n != 1 {
			t.Fatalf("%d sidebar panes in the window", n)
		}
	}
}

// paneIDs lists the panes of the server.
func (f *fixture) paneIDs() string {
	return strings.Join(strings.Fields(f.tmux("list-panes", "-a", "-F", "#{pane_id}")), " ")
}

func TestControlsActOnlyOnTheSidebarOfTheirWindow(t *testing.T) { // SB-051, SB-058: mutants N6 and N9
	f := newFixture(t, 160, 50, true)
	a := f.window()
	b := strings.TrimSpace(f.tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-t", "main", "sleep 600"))
	users := f.paneIDs()
	f.sb(nil, "open", "--window", a)
	waitFor(t, "the sidebar of the first window", 3*time.Second, func() bool { return f.inWindow(a) != nil })
	inA := f.inWindow(a).id
	// the sidebar of the first window is not taken for the one of the second: toggle opens there
	if _, e, code := f.sb(nil, "toggle", "--window", b); code != 0 {
		t.Fatalf("%d %s", code, e)
	}
	if f.inWindow(b) == nil || f.inWindow(a) == nil || f.inWindow(a).id != inA {
		t.Fatal("toggle in the second window must open a sidebar there and leave the first alone")
	}
	if _, e, code := f.sb(nil, "close", "--window", b); code != 0 {
		t.Fatalf("%d %s", code, e)
	}
	if f.inWindow(b) != nil || f.inWindow(a) == nil || f.inWindow(a).id != inA {
		t.Fatal("close in the second window must end the sidebar of that window only")
	}
	f.sb(nil, "close", "--window", a)
	if got := f.paneIDs(); got != users {
		t.Fatalf("panes of the user before %q, after %q", users, got)
	}
}

func TestTheKeyQEndsOnlyTheSidebar(t *testing.T) { // SB-058: mutant N7
	f := newFixture(t, 160, 50, true)
	win := f.window()
	users := f.paneIDs()
	f.sb(nil, "open", "--window", win) // the pane of the user stays the active one
	waitFor(t, "the sidebar to draw", 4*time.Second, func() bool {
		p := f.inWindow(win)
		return p != nil && strings.Contains(f.capture(p.id), "arnesses")
	})
	f.tmux("send-keys", "-t", f.inWindow(win).id, "q")
	waitFor(t, "the sidebar to end", 3*time.Second, func() bool { return f.inWindow(win) == nil })
	if got := f.paneIDs(); got != users {
		t.Fatalf("panes of the user before %q, after %q", users, got)
	}
}
