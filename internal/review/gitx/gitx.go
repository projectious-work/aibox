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
	"-c", "core.pager=cat", "-c", "core.quotepath=off", "-c", "protocol.ext.allow=never"}

// DiffFlags are tasks.gitInvocation.diffFlags that apply to every diff child, without the colour flag and --end-of-options.
var DiffFlags = []string{"--no-ext-diff", "--no-textconv", "-M"}

// PrFetchExtra is tasks.gitInvocation.prFetchExtra.
var PrFetchExtra = []string{"-c", "transfer.credentialsInUrl=die"}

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
	// Fetch is the git child of pr fetch.
	Fetch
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
	switch kind {
	case Fetch:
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

// Run starts the child and collects its output up to the limit; at the limit the child is terminated and Truncated is set.
func Run(parent context.Context, c Command) (Result, error) {
	timeout := c.Timeout
	if timeout == 0 {
		timeout = 120 * time.Second
	}
	ctx, cancel := context.WithTimeout(parent, timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, c.Path, c.Args...)
	cmd.Env = c.Env
	cmd.Dir = c.Dir
	cmd.Stdin = c.Stdin
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error {
		// the group may be gone already (the child finished while the reader hit the bound): that is not a failure of the run
		if err := syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL); err != nil && !errors.Is(err, syscall.ESRCH) {
			return err
		}
		return nil
	}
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
		cancel()
		_, _ = io.Copy(io.Discard, stdout)
	}
	werr := cmd.Wait()
	res.Stdout = buf.Bytes()
	res.Stderr = errb.String()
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
			// the child ended before the kill took effect and Wait reports the cancelled context: the output is cut at the bound, which is the result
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
