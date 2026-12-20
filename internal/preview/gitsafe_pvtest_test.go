//go:build pvtest

package preview

import (
	"bytes"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// fakeGit puts a `git` that runs body on the renderer PATH of the test build and returns a repository directory
// that the helper accepts.
func fakeGit(t *testing.T, body string) (dir string) {
	t.Helper()
	bin := t.TempDir()
	if err := os.WriteFile(filepath.Join(bin, "git"), []byte("#!/bin/sh\n"+body), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PV_TEST_PATH", bin+":/usr/bin:/bin")
	dir = t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, ".git"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, ".git", "config"), []byte("[core]\n\tbare = false\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	return dir
}

// X3: the helper ends a git that does not end (gitSafety.bounds) and stops its process group.
func TestGitStatusEndsAGitThatDoesNotEnd(t *testing.T) {
	pidfile := filepath.Join(t.TempDir(), "pid")
	dir := fakeGit(t, "echo $$ > "+pidfile+"\nexec sleep 30\n")
	old := gitTimeout
	gitTimeout = 300 * time.Millisecond
	t.Cleanup(func() { gitTimeout = old })
	done := make(chan int, 1)
	go func() {
		var so, se bytes.Buffer
		r := NewRunner("")
		done <- r.GitStatus([]string{"--short", dir}, &so, &se)
	}()
	select {
	case code := <-done:
		if code != 1 {
			t.Fatalf("exit %d, want 1", code)
		}
	case <-time.After(8 * time.Second):
		t.Fatal("the helper waited for a git that does not end: there is no time limit")
	}
	b, _ := os.ReadFile(pidfile)
	pid, _ := strconv.Atoi(strings.TrimSpace(string(b)))
	time.Sleep(100 * time.Millisecond)
	if pid > 0 && syscall.Kill(pid, 0) == nil {
		_ = syscall.Kill(pid, syscall.SIGKILL)
		t.Fatalf("the git child %d is still running after the limit", pid)
	}
}

// X4: what git prints passes the sanitizer (class data; sgr with --color): no escape, bell or C1 byte reaches the terminal.
func TestGitStatusOutputIsSanitized(t *testing.T) {
	dir := fakeGit(t, "printf ' M a\\033]0;title\\007b\\033[31mred\\033[0m\\302\\233x\\n'\n")
	run := func(args ...string) string {
		var so, se bytes.Buffer
		r := NewRunner("")
		if code := r.GitStatus(append(args, dir), &so, &se); code != 0 {
			t.Fatalf("exit %d %s", code, se.String())
		}
		return so.String()
	}
	out := run("--short")
	for _, bad := range []string{"\x1b", "\x07", "\u009b"} {
		if strings.Contains(out, bad) {
			t.Fatalf("a control byte %q reached the output: %q", bad, out)
		}
	}
	col := run("--short", "--color")
	if !strings.Contains(col, "\x1b[31m") || strings.Contains(col, "\x1b]0;") || strings.Contains(col, "\x07") || strings.Contains(col, "\u009b") {
		t.Fatalf("with --color only SGR may pass: %q", col)
	}
}

// The output of git is bounded (gitSafety.bounds): more than 4 MiB ends the child and the helper exits 1.
func TestGitStatusBoundsTheOutput(t *testing.T) {
	dir := fakeGit(t, "while :; do printf 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\\n'; done\n")
	done := make(chan int, 1)
	var so bytes.Buffer
	go func() {
		var se bytes.Buffer
		done <- NewRunner("").GitStatus([]string{"--short", dir}, &so, &se)
	}()
	select {
	case code := <-done:
		if code != 1 || so.Len() != 0 {
			t.Fatalf("exit %d, %d bytes of output", code, so.Len())
		}
	case <-time.After(15 * time.Second):
		t.Fatal("unbounded output")
	}
}
