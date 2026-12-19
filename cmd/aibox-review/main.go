// Command aibox-review is the container-local helper of the Feature workspace/review (workspace-review@v2, roadmap
// V1-18): local diff and status, the read-only fetch of a pull request, the web fallback that prints a URL, the optional
// gh-dash launch behind a typed acknowledgement, the generated git, lazygit and gh-dash configuration, the classifier of
// tool invocations and the report of doctor. It runs as the container user, calls no runtime socket, the host or an MCP
// endpoint, starts children by argv only and honours only the environment inputs of
// executables.aibox-review.inputsFromEnvironment. It adds no write capability: it never pushes, comments, reviews or
// merges, and prints no credential value.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
	"github.com/projectious-work/aibox/internal/review/reviewlog"
)

// version is the featureVersion of the Feature workspace/review (a source constant, RV-009).
const version = "1.0.0"

const usage = `usage: aibox-review diff [--staged] [--range A B | --merge-base A B] [--side-by-side] [--stat] [--max-bytes N] [--format text|json] [-- PATH...]
       aibox-review status [--format text|json]
       aibox-review pr fetch NUMBER [--remote NAME]
       aibox-review web (--repo | --branch NAME | --pr NUMBER | --compare BASE HEAD | --commit SHA) [--remote NAME] [--format text|json]
       aibox-review dash [-- ARGS...]
       aibox-review lazygit [-- ARGS...]
       aibox-review render [--if-stale] [--format text|json]
       aibox-review classify --tool NAME [--format text|json] -- ARGV...
       aibox-review doctor [--format text|json]
       aibox-review --version
`

// The fixed locations of the Feature (delivery.feature.installs) and the toolSearchPath.
const (
	deltaPath    = "/usr/local/bin/delta"
	ghDashPath   = "/usr/local/lib/aibox/review/gh-dash"
	markerPath   = "/usr/local/share/aibox/review/feature.json"
	pinsPath     = "/usr/local/share/aibox/review/pins.json"
	systemConfig = "/etc/gitconfig"
)

var toolSearchPath = []string{"/usr/local/bin", "/usr/bin", "/bin"}

type process struct {
	args           []string
	getenv         func(string) string
	environ        func() []string
	stdin          io.Reader
	stdout, stderr io.Writer
	isTTY          func(fd int) bool
	cwd            string
	pid            int
	now            func() time.Time
	seams          seams
	// logs holds the logger of the process, opened at the first event so that the sequence rises within one run.
	logs *logCache
	// openTTY opens the terminal device for the acknowledgement of gh-dash.
	openTTY func() (io.ReadWriteCloser, error)
	// sig holds the signal handling of RV-127; nil in the tests that call run directly.
	sig *sigState
}

func main() {
	cwd, _ := os.Getwd()
	p := process{args: os.Args[1:], getenv: os.Getenv, environ: os.Environ, stdin: os.Stdin, stdout: os.Stdout, stderr: os.Stderr,
		isTTY: func(fd int) bool { return isTerminal(uintptr(fd)) }, cwd: cwd, pid: os.Getpid(), now: time.Now,
		openTTY: func() (io.ReadWriteCloser, error) { return os.OpenFile("/dev/tty", os.O_RDWR, 0) }}
	p.seams = newSeams(p.getenv)
	p.logs = &logCache{}
	p.sig = startSignals()
	code := run(p)
	p.closeLog()
	p.sig.stop()
	if sg := p.sig.received(); sg != 0 {
		code = 128 + int(sg) // RV-127
	}
	os.Exit(code)
}

// ---- paths -----------------------------------------------------------------

func (p process) sys(path string) string { return p.seams.root() + path }

func (p process) home() string { return p.getenv("HOME") }

func (p process) configHome() string {
	if v := p.getenv("XDG_CONFIG_HOME"); v != "" {
		return v
	}
	return filepath.Join(p.home(), ".config")
}

func (p process) stateHome() string { return p.getenv("XDG_STATE_HOME") }

// toolPath is the toolSearchPath (RV-007: tools are found nowhere else); the test build replaces each directory by its
// counterpart below its root, so that a tool of the machine is never found by accident (RV-123).
func (p process) toolPath() []string {
	var out []string
	r := p.seams.root()
	for _, d := range toolSearchPath {
		out = append(out, r+d)
	}
	return out
}

// reviewDir is $HOME/.config/aibox/review, whatever XDG_CONFIG_HOME says (RV-082).
func (p process) reviewDir() string { return filepath.Join(p.home(), ".config", "aibox", "review") }

func (p process) currentFile(name string) string {
	return filepath.Join(p.reviewDir(), "current", name)
}

func (p process) selectionPath() string {
	return filepath.Join(p.configHome(), "aibox", "generated", "current", "theme", "selection.json")
}

// nativePaths are theme.nativeOverrides (stat only).
func (p process) nativePaths() map[string]string {
	return map[string]string{
		"gitconfig": filepath.Join(p.home(), ".config", "git", "config"),
		"lazygit":   filepath.Join(p.configHome(), "lazygit", "config.yml"),
		"gh-dash":   filepath.Join(p.configHome(), "gh-dash", "config.yml"),
	}
}

func (p process) deltaPresent() bool { return gitx.IsExecutable(p.sys(deltaPath)) }

// ---- output ----------------------------------------------------------------

type format int

const (
	text format = iota
	jsonFormat
)

func parseFormat(v string) (format, bool) {
	switch v {
	case "text":
		return text, true
	case "json":
		return jsonFormat, true
	}
	return text, false
}

func (p process) printJSON(v any) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
	_, _ = p.stdout.Write(buf.Bytes())
}

// fail prints the error as the contract says (RV-022): the object on stdout in the JSON form, the message on stderr
// otherwise, and returns the exit code.
func (p process) fail(f format, err error) int {
	e, ok := err.(*review.Error)
	if !ok {
		// RV-022: any other failure is the error internal_error, an object on stdout in the JSON form too
		e = review.NewError("internal_error", err.Error())
	}
	if f == jsonFormat {
		p.printJSON(e.Object())
	} else {
		fmt.Fprintf(p.stderr, "aibox-review: %s\n", e.Message)
	}
	return e.Exit
}

// gitFailure keeps the errors that carry a code and names a plain failure of a git child.
func gitFailure(what string, err error) error {
	if _, ok := err.(*review.Error); ok {
		return err
	}
	return fmt.Errorf("%s failed: %v", what, err)
}

func usageErr(format string, a ...any) *review.Error {
	return review.NewError("usage_error", fmt.Sprintf(format, a...))
}

func (p process) notice(code, detail string) {
	fmt.Fprintf(p.stderr, "notice: %s: %s\n", code, review.StripControl(review.RedactURLs(detail)))
}

type logCache struct{ l *reviewlog.Logger }

func (p process) emit(name string, fields map[string]string) {
	if p.logs == nil {
		l := reviewlog.Open(p.stateHome(), p.home(), p.pid, p.now)
		l.Emit(name, fields)
		l.Close()
		return
	}
	if p.logs.l == nil {
		p.logs.l = reviewlog.Open(p.stateHome(), p.home(), p.pid, p.now)
	}
	p.logs.l.Emit(name, fields)
}

// closeLog releases the lock descriptor of the log.
func (p process) closeLog() {
	if p.logs != nil && p.logs.l != nil {
		p.logs.l.Close()
	}
}

// ---- dispatch --------------------------------------------------------------

func run(p process) int {
	args := p.args
	if len(args) == 0 {
		fmt.Fprint(p.stderr, "aibox-review: a command is required\n"+usage)
		return 2
	}
	rest := args[1:]
	switch args[0] {
	case "--version":
		if len(rest) != 0 {
			return p.fail(text, usageErr("--version takes no argument"))
		}
		fmt.Fprintf(p.stdout, "aibox-review %s\n", version)
		return 0
	case "-h", "--help", "help":
		fmt.Fprint(p.stdout, usage)
		return 0
	}
	// m3: below $HOME the commands read the git configuration of the user and write the generated files and the log; an unset,
	// empty or relative HOME would put them into the work tree
	if args[0] != "classify" && !filepath.IsAbs(p.home()) {
		return p.fail(formatOfArgs(rest), review.NewError("invalid_input", "HOME is not set to an absolute path; aibox-review creates no file relative to the work tree"))
	}
	switch args[0] {
	case "diff":
		return cmdDiff(p, rest)
	case "status":
		return cmdStatus(p, rest)
	case "pr":
		return cmdPR(p, rest)
	case "web":
		return cmdWeb(p, rest)
	case "dash":
		return cmdDash(p, rest)
	case "lazygit":
		return cmdLazygit(p, rest)
	case "render":
		return cmdRender(p, rest)
	case "classify":
		return cmdClassify(p, rest)
	case "doctor":
		return cmdDoctor(p, rest)
	}
	f := text
	for i, a := range rest {
		if a == "--format" && i+1 < len(rest) && rest[i+1] == "json" {
			f = jsonFormat
		}
	}
	return p.fail(f, usageErr("unknown command %q", args[0]))
}

// flagSet is a small parser for one command: bare flags, flags with values and flags with two values.
type flagSet struct {
	bare, one, two map[string]bool
}

type parsed struct {
	bare  map[string]bool
	one   map[string]string
	two   map[string][2]string
	order []string // the flags in the order given
	after []string // everything after --
	hasDD bool
	pos   []string // positional arguments before --
	fmt   format
}

// parse reads the arguments; an unknown flag, a missing value or a repeated --format is a usage_error. The flags that name
// a git directory, a work tree, a pager, a configuration file or an external command are refused as such (RV-007).
func (fs flagSet) parse(args []string) (*parsed, error) {
	out := &parsed{bare: map[string]bool{}, one: map[string]string{}, two: map[string][2]string{}}
	for i := 0; i < len(args); i++ {
		a := args[i]
		if a == "--" {
			out.hasDD = true
			out.after = args[i+1:]
			break
		}
		if !strings.HasPrefix(a, "-") || a == "-" {
			out.pos = append(out.pos, a)
			continue
		}
		name, value, hasEq := strings.Cut(a, "=")
		switch {
		case fs.bare[a]:
			out.bare[a] = true
			out.order = append(out.order, a)
		case fs.one[name]:
			if !hasEq {
				if i+1 >= len(args) {
					return nil, usageErr("%s needs a value", name)
				}
				i++
				value = args[i]
			}
			if _, dup := out.one[name]; dup && name == "--format" {
				return nil, usageErr("--format is given twice")
			}
			out.one[name] = value
			out.order = append(out.order, name)
		case fs.two[a]:
			if i+2 >= len(args) {
				return nil, usageErr("%s needs two values", a)
			}
			out.two[a] = [2]string{args[i+1], args[i+2]}
			out.order = append(out.order, a)
			i += 2
		default:
			return nil, usageErr("unknown option %q", truncate(name))
		}
	}
	if v, ok := out.one["--format"]; ok {
		f, good := parseFormat(v)
		if !good {
			return nil, usageErr("--format is text or json")
		}
		out.fmt = f
	}
	return out, nil
}

func truncate(s string) string {
	if len(s) > 60 {
		return s[:60]
	}
	return s
}

// ---- helpers shared by the commands -----------------------------------------

func (p process) ctx() (context.Context, context.CancelFunc) {
	return context.WithTimeout(p.sig.context(), 10*time.Minute)
}

// repo returns the repository of the current directory (tool_missing where git is absent, not_a_repository outside one).
func (p process) repo(ctx context.Context, kind gitx.Kind) (gitx.Repo, error) {
	git, ok := gitx.Lookup("git", p.toolPath())
	if !ok {
		return gitx.Repo{}, review.NewError("tool_missing", "git is not installed in the toolSearchPath")
	}
	r := gitx.Repo{Git: git, Env: gitx.Environment(p.getenv, kind, p.toolPath()), Dir: p.cwd}
	if !r.IsRepo(ctx) {
		return r, review.NewError("not_a_repository", "the current directory is not inside a git repository")
	}
	return r, nil
}

// filterNotice prints repository_filter_driver where local or worktree scope defines a filter driver (RV-024).
func (p process) filterNotice(ctx context.Context, r gitx.Repo) error {
	entries, err := r.Config(ctx)
	if err != nil {
		if mustReport(err) {
			return err
		}
		return nil
	}
	d := review.ReportRepositoryConfig(entries).FilterDrivers
	sd, err := r.SubmoduleFilterDrivers(ctx)
	if err != nil {
		return err
	}
	d = append(d, sd...)
	if len(d) > 0 {
		p.notice("repository_filter_driver", "the repository configuration defines the filter drivers "+strings.Join(d, ", ")+"; git runs them when it compares a work-tree file (a driver marked @submodule: where it inspects the work tree of a submodule)")
	}
	return nil
}

// object is a JSON object whose members keep the order of the contract (interfaces.json members lists); a Go map would sort
// them by name.
type object []member

type member struct {
	key   string
	value any
}

func (o object) MarshalJSON() ([]byte, error) {
	var b bytes.Buffer
	b.WriteByte('{')
	for i, m := range o {
		if i > 0 {
			b.WriteByte(',')
		}
		k, err := json.Marshal(m.key)
		if err != nil {
			return nil, err
		}
		v, err := json.Marshal(m.value)
		if err != nil {
			return nil, err
		}
		b.Write(k)
		b.WriteByte(':')
		b.Write(v)
	}
	b.WriteByte('}')
	return b.Bytes(), nil
}

// pinMember is a marker member that holds a version string; any other JSON value (the contract names the members, not their
// type) reads as the empty string, so a marker with another type never discards its other members.
type pinMember string

func (m *pinMember) UnmarshalJSON(b []byte) error {
	var s string
	if json.Unmarshal(b, &s) == nil {
		*m = pinMember(s)
	}
	return nil
}
