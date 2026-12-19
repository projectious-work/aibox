package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/review/reviewtest"
)

// env is one test process: a private HOME below a temporary directory, the buffers of the three streams and the arguments.
type env struct {
	t      *testing.T
	root   string
	home   string
	vars   map[string]string
	cwd    string
	tty    map[int]bool
	stdin  string
	out    bytes.Buffer
	errb   bytes.Buffer
	tmux   string
	answer string
}

func newEnv(t *testing.T) *env {
	t.Helper()
	root := t.TempDir()
	home := filepath.Join(root, "home")
	if err := os.MkdirAll(home, 0o755); err != nil {
		t.Fatal(err)
	}
	e := &env{t: t, root: root, home: home, cwd: root, tty: map[int]bool{}, vars: map[string]string{
		"HOME": home, "XDG_CONFIG_HOME": filepath.Join(home, ".config"), "XDG_STATE_HOME": filepath.Join(home, ".local", "state"),
		"LANG": "C", "TERM": "xterm", "PATH": "/usr/bin:/bin"}}
	e.vars["AIBOX_TEST_RV_ROOT"] = filepath.Join(root, "sys")
	// The test build finds tools only below its root (RV-007, RV-123): git of the machine is linked into the root.
	if git, err := exec.LookPath("git"); err == nil {
		if err := os.MkdirAll(filepath.Join(root, "sys", "usr", "bin"), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(git, filepath.Join(root, "sys", "usr", "bin", "git")); err != nil {
			t.Fatal(err)
		}
	}
	return e
}

func (e *env) process(args ...string) process {
	e.out.Reset()
	e.errb.Reset()
	get := func(k string) string { return e.vars[k] }
	p := process{args: args, getenv: get, stdin: strings.NewReader(e.stdin), stdout: &e.out, stderr: &e.errb, cwd: e.cwd, pid: 4242,
		now:   func() time.Time { return time.Date(2026, 12, 19, 10, 0, 0, 0, time.UTC) },
		isTTY: func(fd int) bool { return e.tty[fd] }}
	p.environ = func() []string {
		var out []string
		for k, v := range e.vars {
			out = append(out, k+"="+v)
		}
		return out
	}
	p.seams = newSeams(get)
	p.logs = &logCache{}
	return p
}

func (e *env) run(args ...string) int {
	p := e.process(args...)
	code := run(p)
	p.closeLog()
	return code
}

func (e *env) repo(name, marker string) string {
	dir := filepath.Join(e.root, "repos", name)
	reviewtest.BuildRepo(e.t, dir, reviewtest.Repos(e.t)[name], marker)
	e.cwd = dir
	return dir
}

func (e *env) json() map[string]any {
	e.t.Helper()
	var m map[string]any
	if err := json.Unmarshal(e.out.Bytes(), &m); err != nil {
		e.t.Fatalf("stdout is not JSON: %v\n%s", err, e.out.String())
	}
	return m
}

// sys writes an executable file below the test root of system paths (/usr/local/bin/delta and the like).
func (e *env) sys(path, content string) string {
	full := filepath.Join(e.root, "sys", path)
	if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
		e.t.Fatal(err)
	}
	if err := os.WriteFile(full, []byte(content), 0o755); err != nil {
		e.t.Fatal(err)
	}
	return full
}

func (e *env) writeFile(path, content string) {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		e.t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
		e.t.Fatal(err)
	}
}
