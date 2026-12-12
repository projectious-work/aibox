// Command aibox-status prints the status segments of the terminal workspace
// (terminal-workspace@v1 TW-112 to TW-119). The collectors read procfs, the
// cgroup file system and the log files directly and run no external program;
// only the row builder `list` and the provider cache talk to tmux.
package main

import (
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/terminal/featureversion"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"github.com/projectious-work/aibox/internal/terminal/session"
	"github.com/projectious-work/aibox/internal/terminal/status"
)

const usage = `usage: aibox-status --once
       aibox-status --plugin-json NAME
       aibox-status list left|right SEGMENT[,SEGMENT...]
`

type process struct {
	args   []string
	env    func(string) string
	cwd    string
	stdout io.Writer
	stderr io.Writer
	// tmux is nil in tests that need no server.
	tmux *session.Tmux
	// client is the HTTP client of provider polls (the test fake).
	client *http.Client
}

func main() {
	home := os.Getenv("HOME")
	cwd, _ := os.Getwd()
	tm := session.Tmux{Socket: session.Socket(home)}
	os.Exit(run(process{args: os.Args[1:], env: os.Getenv, cwd: cwd, stdout: os.Stdout, stderr: os.Stderr, tmux: &tm}))
}

func fail(p process) int {
	fmt.Fprint(p.stderr, usage)
	return 2
}

// tmuxOptions reads user options of the server; without a server every option is empty.
func (p process) options() status.Options {
	return func(name string) string {
		if p.tmux == nil || !strings.HasPrefix(name, "@") {
			return ""
		}
		out, err := p.tmux.Run("show-options", "-g", "-q", "-v", name)
		if err != nil {
			return ""
		}
		return strings.TrimRight(out, "\n")
	}
}

type tmuxStore struct{ tm *session.Tmux }

func (s tmuxStore) Get(provider string) (string, int64, bool) {
	if s.tm == nil {
		return "", 0, false
	}
	out, err := s.tm.Run("show-options", "-g", "-q", "-v", "@aibox_status_cache_"+provider)
	if err != nil {
		return "", 0, false
	}
	at, state, ok := strings.Cut(strings.TrimSpace(out), "|")
	n, err := strconv.ParseInt(at, 10, 64)
	if !ok || err != nil {
		return "", 0, false
	}
	return state, n, true
}

func (s tmuxStore) Put(provider, state string, at int64) {
	if s.tm != nil {
		_, _ = s.tm.Run("set-option", "-g", "@aibox_status_cache_"+provider, strconv.FormatInt(at, 10)+"|"+state)
	}
}

type memStore map[string]string

func (m memStore) Get(p string) (string, int64, bool) { return "", 0, false }
func (m memStore) Put(string, string, int64)          {}

func run(p process) int {
	home := p.env("HOME")
	stateHome := p.env("XDG_STATE_HOME")
	if stateHome == "" {
		stateHome = filepath.Join(home, ".local", "state")
	}
	l := status.Lister{
		Reader:  status.Reader{ProcRoot: seam.ProcRoot(), CgroupRoot: seam.CgroupRoot(), LogDir: filepath.Join(stateHome, "aibox", "logs"), Cwd: p.cwd, Now: seam.Now},
		Options: p.options(),
	}
	var store status.Store = memStore{}
	if p.tmux != nil {
		store = tmuxStore{tm: p.tmux}
	}
	l.Poller = status.Poller{Store: store, Now: seam.Now, Client: p.client}
	if len(p.args) == 1 && p.args[0] == "--version" {
		fmt.Fprintln(p.stdout, featureversion.Version)
		return 0
	}
	args := p.args
	switch {
	case len(args) == 1 && args[0] == "--once":
		fmt.Fprintln(p.stdout, l.Once())
	case len(args) == 2 && args[0] == "--plugin-json":
		name := args[1]
		if obj, ok := l.Reader.Collect(name); ok {
			_, _ = p.stdout.Write(obj.Encode())
		} else if id, ok := strings.CutPrefix(name, "modelstatus_"); ok {
			obj, ok := l.ProviderPluginOf(id)
			if !ok {
				return fail(p)
			}
			_, _ = p.stdout.Write(obj.Encode())
		} else {
			return fail(p)
		}
	case len(args) == 3 && args[0] == "list" && (args[1] == "left" || args[1] == "right"):
		var names []string
		for _, n := range strings.Split(args[2], ",") {
			if n != "" {
				names = append(names, n)
			}
		}
		fmt.Fprint(p.stdout, l.Row(args[1], names))
	default:
		return fail(p)
	}
	return 0
}
