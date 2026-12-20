// Package gitx runs the git, delta, less and tmux children of aibox-review (workspace-review@v2 tasks.gitInvocation):
// by argv only and never through a shell, with the argument prefix and the environment allowlist of the contract, with
// bounded output and a time limit. It reads no variable of the process: the caller passes a lookup function.
package gitx

import (
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// ArgvPrefix is tasks.gitInvocation.argvPrefix without the leading git.
var ArgvPrefix = []string{"--no-pager", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external=",
	"-c", "core.pager=cat", "-c", "core.quotepath=off", "-c", "protocol.ext.allow=never", "-c", "core.splitIndex=false"}

// DiffFlags are tasks.gitInvocation.diffFlags that apply to every diff child, without the colour flag and --end-of-options.
// --submodule=short keeps git from starting an inner diff in a submodule that carries no --no-ext-diff (B2).
// --ignore-submodules=dirty keeps git from opening the work tree of any submodule, so that no program of a submodule runs (M4).
var DiffFlags = []string{"--no-ext-diff", "--no-textconv", "--submodule=short", "--ignore-submodules=dirty", "-M"}

// StatusFlags is tasks.gitInvocation.statusFlags.
var StatusFlags = []string{"--ignore-submodules=dirty"}

// PrFetchExtra is tasks.gitInvocation.prFetchExtra for the named remote: the -c pairs that keep the fetch to one ref and no
// program (transfer.credentialsInUrl, the bundle URI keys, the commit-graph, prune and followRemoteHEAD settings).
func PrFetchExtra(remote string) []string {
	return []string{"-c", "transfer.credentialsInUrl=die", "-c", "transfer.bundleURI=false", "-c", "fetch.bundleURI=",
		"-c", "fetch.writeCommitGraph=false", "-c", "fetch.prune=false", "-c", "fetch.pruneTags=false",
		"-c", "remote." + remote + ".followRemoteHEAD=never",
		// tasks.gitInvocation.prFetchIdentity: no text of the repository reaches a reflog line (B2)
		"-c", "user.name=aibox-review", "-c", "user.email=aibox-review@localhost",
		"-c", "committer.name=aibox-review", "-c", "committer.email=aibox-review@localhost"}
}

// PrFetchFlags are the flags of tasks.prFetch.argv between fetch and the remote: one ref, no maintenance, no prune.
var PrFetchFlags = []string{"--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--no-auto-maintenance",
	"--no-write-commit-graph", "--no-prune", "--no-prune-tags", "--refmap="}

// firstGroup are the variables of tasks.gitInvocation.environment.variables that are passed unchanged where set.
var firstGroup = []string{"HOME", "XDG_CONFIG_HOME", "LANG", "LC_ALL", "TERM", "NO_COLOR"}

// fetchGroup are the variables of tasks.gitInvocation.environment.prFetchOnly that are passed unchanged where set.
var fetchGroup = []string{"SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "GH_HOST",
	"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO"}

// Kind selects the allowlist that applies to a child.
type Kind int

// The kinds of child of aibox-review.
const (
	// Git is a git child of diff, status and the doctor probes.
	Git Kind = iota
	// Fetch is a git child of pr fetch that precedes the fetch (reads of the repository).
	Fetch
	// FetchRun is the git fetch of pr fetch itself, the one git child that may contact the remote (no GIT_NO_LAZY_FETCH).
	FetchRun
	// Pager is a delta or less child.
	Pager
	// Tmux is the child that reads the host list.
	Tmux
)

// Environment is RV-025: exactly the variables that apply to the child and no other. toolPath is the toolSearchPath.
func Environment(getenv func(string) string, kind Kind, toolPath []string) []string {
	env := []string{"PATH=" + strings.Join(toolPath, ":")}
	for _, k := range firstGroup {
		if v := getenv(k); v != "" {
			env = append(env, k+"="+v)
		}
	}
	env = append(env, "GIT_TERMINAL_PROMPT=0", "GIT_OPTIONAL_LOCKS=0")
	if kind == Git || kind == Fetch || kind == FetchRun {
		env = append(env, "GIT_NO_REPLACE_OBJECTS=1") // m6: a replace ref of the repository changes no diff
	}
	if kind == Git || kind == Fetch {
		env = append(env, "GIT_NO_LAZY_FETCH=1") // B1: no connection for a missing object of a partial clone
	}
	switch kind {
	case Fetch, FetchRun:
		for _, k := range fetchGroup {
			if v := getenv(k); v != "" {
				env = append(env, k+"="+v)
			}
		}
	case Pager:
		if v := getenv("COLORTERM"); v != "" {
			env = append(env, "COLORTERM="+v)
		}
	}
	return env
}

// Lookup finds a tool only in the toolSearchPath (RV-007) and returns the path of a regular executable file.
func Lookup(name string, toolPath []string) (string, bool) {
	for _, dir := range toolPath {
		p := filepath.Join(dir, name)
		if IsExecutable(p) {
			return p, true
		}
	}
	return "", false
}

// IsExecutable reports whether p is a regular executable file (a link to one counts).
func IsExecutable(p string) bool {
	fi, err := os.Stat(p)
	return err == nil && fi.Mode().IsRegular() && fi.Mode().Perm()&0o111 != 0
}

// Result is the outcome of one child.
type Result struct {
	Stdout    []byte
	Stderr    string
	Truncated bool
	ExitCode  int
}

// Command describes one child.
type Command struct {
	Path    string
	Args    []string
	Env     []string
	Dir     string
	Stdin   io.Reader
	Limit   int64 // stop reading standard output at this many bytes (0: no bound beyond MaxOutput)
	Timeout time.Duration
}

// MaxOutput bounds the output that is held in memory for the commands that are not streamed.
const MaxOutput = 256 << 20

// GraceTerm is the time between SIGTERM and SIGKILL of a group that ends because the caller was signalled (RV-127).
var GraceTerm = 2 * time.Second

// Run starts the child in its own process group and collects its output up to the limit; at the limit the child is
// terminated and Truncated is set. Where the parent context is cancelled (aibox-review received SIGINT, SIGTERM or SIGHUP)
// the group gets SIGTERM, and SIGKILL after GraceTerm; at the limit and at the time limit it gets SIGKILL. Whatever runs in
// the group when the child has ended is killed, so that no child outlives the run (RV-127).
func Run(parent context.Context, c Command) (Result, error) {
	timeout := c.Timeout
	if timeout == 0 {
		timeout = 120 * time.Second
	}
	ctx, cancel := context.WithTimeout(parent, timeout)
	defer cancel()
	cmd := exec.Command(c.Path, c.Args...)
	cmd.Env = c.Env
	cmd.Dir = c.Dir
	cmd.Stdin = c.Stdin
	// Setsid, not Setpgid: the child has no controlling terminal, so that ssh and any program that opens /dev/tty fails at once
	// instead of being stopped by the terminal (M2); the session is also a process group of its own that killGroup ends.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	cmd.WaitDelay = 3 * time.Second
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return Result{}, err
	}
	var errb limited
	errb.max = 64 << 10
	cmd.Stderr = &errb
	if err := cmd.Start(); err != nil {
		return Result{}, err
	}
	pgid := cmd.Process.Pid
	killGroup := func(sig syscall.Signal) { _ = syscall.Kill(-pgid, sig) } // ESRCH: the group is gone, which is the goal
	done := make(chan struct{})
	watched := make(chan struct{})
	go func() {
		defer close(watched)
		select {
		case <-done:
		case <-ctx.Done():
			if parent.Err() != nil {
				killGroup(syscall.SIGTERM)
				select {
				case <-done:
				case <-time.After(GraceTerm):
				}
			}
			killGroup(syscall.SIGKILL)
		}
	}()
	limit := c.Limit
	if limit <= 0 || limit > MaxOutput {
		limit = MaxOutput
	}
	var buf bytes.Buffer
	n, _ := io.Copy(&buf, io.LimitReader(stdout, limit+1))
	res := Result{}
	if n > limit {
		res.Truncated = true
		buf.Truncate(int(limit))
		killGroup(syscall.SIGKILL)
		_, _ = io.Copy(io.Discard, stdout)
	}
	werr := cmd.Wait()
	close(done)
	<-watched
	killGroup(syscall.SIGKILL) // nothing that the child started outlives the run
	res.Stdout = buf.Bytes()
	res.Stderr = errb.String()
	if parent.Err() != nil {
		return res, parent.Err() // the caller was signalled: the result is not a result
	}
	if werr != nil {
		var ee *exec.ExitError
		if errors.As(werr, &ee) {
			res.ExitCode = ee.ExitCode()
			if res.Truncated {
				return res, nil
			}
			return res, werr
		}
		if res.Truncated {
			return res, nil
		}
		return res, werr
	}
	return res, nil
}

type limited struct {
	buf bytes.Buffer
	max int
}

func (l *limited) Write(p []byte) (int, error) {
	if room := l.max - l.buf.Len(); room > 0 {
		if len(p) > room {
			l.buf.Write(p[:room])
		} else {
			l.buf.Write(p)
		}
	}
	return len(p), nil
}

func (l *limited) String() string { return l.buf.String() }

// GitArgs builds the argv of a git child: the prefix of the contract, optional extra -c pairs, then the subcommand.
func GitArgs(extra []string, sub ...string) []string {
	out := append([]string{}, ArgvPrefix...)
	out = append(out, extra...)
	return append(out, sub...)
}
