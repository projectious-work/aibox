package refresh

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// TestRealTmuxReloadKeepsPanes runs the use case against a real tmux server
// (J-TW-15); it is skipped where tmux is absent (TW-202 requires the gate
// image to have it).
func TestRealTmuxReloadKeepsPanes(t *testing.T) {
	path, err := exec.LookPath("tmux")
	if err != nil {
		t.Skip("tmux is not installed")
	}
	// The generated tmux.conf runs the vendored plugins from the asset root of
	// the Feature version; stub plugins make a live reload possible.
	const version = "9.9.9-test"
	assets := filepath.Join("/usr/local/share/aibox", version, "terminal")
	for _, plugin := range []string{"tmux-powerkit/tmux-powerkit.tmux", "vim-tmux-navigator/vim-tmux-navigator.tmux", "tmux-sensible/sensible.tmux", "tmux-yank/yank.tmux"} {
		file := filepath.Join(assets, "tmux", "plugins", plugin)
		if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
			t.Skipf("cannot create the stub plugins: %v", err)
		}
		if err := os.WriteFile(file, []byte("#!/bin/sh\nexit 0\n"), 0o755); err != nil {
			t.Skipf("cannot create the stub plugins: %v", err)
		}
	}
	t.Cleanup(func() { os.RemoveAll(filepath.Join("/usr/local/share/aibox", version)) })
	e := newEnv(t)
	e.writeMarker(version)
	sock := filepath.Join(e.home, ".tmux", "aibox.sock")
	os.MkdirAll(filepath.Dir(sock), 0o700)
	e.svc = NewService(Deps{Home: e.home, ConfigHome: filepath.Join(e.home, ".config"), StateHome: filepath.Join(e.home, ".local", "state"),
		Marker: e.marker, FeatureVersion: version, Tmux: path, Socket: sock, Now: e.svc.d.Now})
	tm := func(args ...string) string {
		out, err := exec.Command(path, append([]string{"-S", sock}, args...)...).CombinedOutput()
		if err != nil {
			t.Fatalf("tmux %v: %v %s", args, err, out)
		}
		return strings.TrimSpace(string(out))
	}
	if out, err := exec.Command(path, "-S", sock, "-f", "/dev/null", "new-session", "-d", "-s", "demo", "sleep 600").CombinedOutput(); err != nil {
		t.Skipf("tmux cannot start here: %v %s", err, out)
	}
	t.Cleanup(func() { exec.Command(path, "-S", sock, "kill-server").Run() })
	panes := tm("list-panes", "-a", "-F", "#{pane_id}:#{pane_pid}")

	first := e.refresh("refresh-1")
	if first.Outcome != contract.Succeeded || strings.Contains(warnings(first), "reload_skipped_no_server") {
		t.Fatalf("%+v %+v", first, first.Error)
	}
	if got := tm("show-options", "-gv", "prefix"); got != "C-g" {
		t.Fatalf("prefix %q", got)
	}
	e.writeDefinition(`{"name":"demo","image":"x","customizations":{"aibox":{"workspace":{"tmux":{"prefix":"C-a"}}}}}`)
	second := e.refresh("refresh-2")
	if second.Outcome != contract.Succeeded {
		t.Fatalf("%+v", second)
	}
	if got := tm("show-options", "-gv", "prefix"); got != "C-a" {
		t.Fatalf("prefix after the reload %q", got)
	}
	if got := tm("list-panes", "-a", "-F", "#{pane_id}:#{pane_pid}"); got != panes {
		t.Fatalf("a pane was killed or created: %q != %q", got, panes)
	}
	// A third change keeps working and moves the pointer again.
	e.writeDefinition(`{"name":"demo","image":"x","customizations":{"aibox":{"workspace":{"tmux":{"prefix":"C-b"}}}}}`)
	before := e.current()
	third := e.svc.Refresh(context.Background(), e.resolved, Request{RequestID: "refresh-3", Initiator: "cli", ProjectRoot: e.project, Scope: "tmux"}, noEvents{})
	if third.Outcome != contract.Succeeded || e.current() == before {
		t.Fatalf("%+v", third)
	}
	if got := tm("show-options", "-gv", "prefix"); got != "C-b" {
		t.Fatalf("prefix %q", got)
	}
}

// TestRealTmuxOutputIsUTF8UnderCLocale: a tmux client without -u replaces every
// non-ASCII character of its output by "_" in a non-UTF-8 locale; the service
// passes -u, so a session name with one reads back intact.
func TestRealTmuxOutputIsUTF8UnderCLocale(t *testing.T) {
	path, err := exec.LookPath("tmux")
	if err != nil {
		t.Skip("tmux is not installed")
	}
	t.Setenv("LC_ALL", "C")
	t.Setenv("LANG", "C")
	t.Setenv("LC_CTYPE", "C")
	e := newEnv(t)
	sock := filepath.Join(e.home, "u.sock")
	if out, err := exec.Command(path, "-u", "-S", sock, "-f", "/dev/null", "new-session", "-d", "-s", "caf\u00e9", "sleep 60").CombinedOutput(); err != nil {
		t.Skipf("tmux cannot start here: %v %s", err, out)
	}
	t.Cleanup(func() { exec.Command(path, "-S", sock, "kill-server").Run() })
	s := NewService(Deps{Home: e.home, Tmux: path, Socket: sock, Runner: ExecRunner{}})
	got := s.probe(context.Background())
	if !got.running || len(got.sessions) != 1 || got.sessions[0] != "caf\u00e9" {
		t.Fatalf("probe under LC_ALL=C: %+v", got)
	}
}
