// Command aibox-sidebar is the helper of the opt-in Feature workspace/sidebar (harness-sidebar@v2, roadmap V1-17).
// It shows the harness panes of the current tmux session in a collapsible pane at the left of a window: their state,
// its age and source and, where a qualified local source provides them, the context use and the account allowances.
// It is observational: it sends nothing to another pane, opens no network connection, starts no program but tmux and
// reads no credential, transcript or provider file (SB-002, SB-009, SB-010).
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/sidebar"
	"github.com/projectious-work/aibox/internal/sidebar/seam"
)

// version is the featureVersion of the Feature workspace/sidebar.
const version = "1.0.0"

const usage = `usage: aibox-sidebar open [--auto] [--window ID]
       aibox-sidebar close [--window ID]
       aibox-sidebar toggle [--window ID]
       aibox-sidebar collapse [--window ID]
       aibox-sidebar expand [--window ID]
       aibox-sidebar fold [--window ID]
       aibox-sidebar once [--format text|json] [--width N] [--config PATH]
       aibox-sidebar ingest --source ID
       aibox-sidebar run --window ID --config PATH
       aibox-sidebar --version
`

// errCodes is errors.codes: exit status and next action of each code.
var errCodes = map[string]struct {
	exit int
	next string
}{
	"usage_error":              {2, "edit_input"},
	"invalid_input":            {3, "edit_input"},
	"sidebar_disabled":         {3, "edit_configuration"},
	"definition_invalid":       {3, "edit_configuration"},
	"terminal_too_narrow":      {3, "none"},
	"terminal_too_small":       {3, "none"},
	"not_in_tmux":              {3, "none"},
	"terminal_feature_missing": {4, "install_feature"},
	"tmux_unavailable":         {4, "install_feature"},
}

// process is the environment of one invocation; tests replace its members.
type process struct {
	args           []string
	env            func(string) string
	environ        func() []string
	stdin          io.Reader
	stdout, stderr io.Writer
	now            func() time.Time
	markers        string
	// tmuxEnv is the environment of tmux calls (nil: inherit).
	tmuxEnv []string
	cwd     func() (string, error)
}

func main() {
	p := process{args: os.Args[1:], env: os.Getenv, environ: os.Environ, stdin: os.Stdin, stdout: os.Stdout, stderr: os.Stderr,
		now: seam.Now, markers: seam.MarkerRoot(), cwd: os.Getwd}
	os.Exit(run(p))
}

func (p process) dirs() sidebar.Dirs { return sidebar.DirsFrom(p.env) }

// lookup reads a variable of the environment of the process and tells whether it is set.
func (p process) lookup(name string) (string, bool) {
	for _, kv := range p.environ() {
		if strings.HasPrefix(kv, name+"=") {
			return strings.TrimPrefix(kv, name+"="), true
		}
	}
	return "", false
}

func (p process) nowSeconds() int64 { return p.now().Unix() }

// logger opens the sidebar log.
func (p process) logger() *sidebar.Logger {
	return sidebar.OpenLog(p.dirs().LogFile(), p.now)
}

// ingestLogger opens the log of ingest with a short wait for its lock: ingest has 2 seconds in all (SB-040).
func (p process) ingestLogger() *sidebar.Logger {
	return sidebar.OpenLogWait(p.dirs().LogFile(), p.now, 500*time.Millisecond)
}

// tmux returns the client of the socket of TMUX, or of the default socket of the aibox server (TW-004).
func (p process) tmux() *sidebar.Tmux {
	sock := ""
	if p.env("TMUX") == "" {
		sock = p.dirs().Socket()
	}
	t := sidebar.NewTmux(sock)
	t.Env = p.tmuxEnv
	return t
}

// refusal is an error that ends a command with a code of errors.codes.
type refusal struct{ code, msg string }

func (r *refusal) Error() string { return r.code + ": " + r.msg }

func refuse(code, msg string) *refusal { return &refusal{code, msg} }

// fail prints the error of a refusal: a JSON object on standard error with jsonForm, else one line.
func fail(p process, r *refusal, jsonForm bool) int {
	info := errCodes[r.code]
	msg := cleanMessage(r.msg)
	if jsonForm {
		doc, _ := json.Marshal(map[string]any{"schemaVersion": sidebar.ErrorSchema, "code": r.code, "message": msg, "nextAction": info.next, "exit": info.exit})
		fmt.Fprintf(p.stderr, "%s\n", doc)
	} else {
		fmt.Fprintf(p.stderr, "aibox-sidebar: %s: %s\n", r.code, msg)
	}
	return info.exit
}

func cleanMessage(s string) string {
	var b strings.Builder
	for _, c := range s {
		if c >= 0x20 && c != 0x7f {
			b.WriteRune(c)
		}
	}
	out := b.String()
	if out == "" {
		out = "refused"
	}
	if len(out) > 200 {
		out = out[:200]
	}
	return out
}

func usageFail(p process, msg string, jsonForm bool) int {
	code := fail(p, refuse("usage_error", msg), jsonForm)
	if !jsonForm {
		fmt.Fprint(p.stderr, usage)
	}
	return code
}

func run(p process) int {
	args := p.args
	if len(args) == 0 {
		return usageFail(p, "a command is required", false)
	}
	cmd, rest := args[0], args[1:]
	if cmd == "--version" {
		if len(rest) != 0 {
			return usageFail(p, "--version takes no argument", false)
		}
		fmt.Fprintln(p.stdout, version)
		return 0
	}
	if cmd == "ingest" {
		// SB-040: the limit starts here, before any file, lock or standard input is touched, and covers every wait.
		deadline := time.AfterFunc(ingestTotal, func() { os.Exit(0) })
		defer deadline.Stop()
		if !p.dirs().Usable() {
			return 0 // SB-124: no record, no log, no file relative to the current directory; silent
		}
	} else if !p.dirs().Usable() {
		return fail(p, refuse("invalid_input", "HOME is not an absolute path (and XDG_STATE_HOME is not an absolute directory)"), false)
	}
	// SB-007, SB-111: the release binary reads no AIBOX_TEST_ name; every one of them is refused. ingest ignores it.
	if !seam.Enabled() {
		for _, kv := range p.environ() {
			if strings.HasPrefix(kv, "AIBOX_TEST_") {
				if cmd == "ingest" {
					l := p.ingestLogger()
					l.EmitOnce("sidebar.refused", map[string]string{"code": "usage_error"}, time.Minute)
					l.Close()
					return 0
				}
				return usageFail(p, "an AIBOX_TEST_ variable is set and this binary reads none", false)
			}
		}
	}
	switch cmd {
	case "ingest":
		return cmdIngest(p, rest)
	case "once":
		return cmdOnce(p, rest)
	case "open", "close", "toggle", "collapse", "expand", "fold":
		return cmdControl(p, cmd, rest)
	case "run":
		return cmdRun(p, rest)
	}
	return usageFail(p, "unknown command "+cmd, false)
}

var (
	windowRe = regexp.MustCompile(`^@[0-9]+$`)
	paneRe   = regexp.MustCompile(`^%[0-9]+$`)
)

// flags parses --name VALUE pairs and bare switches; an unknown option or a repeated one is an error.
func parseFlags(args []string, valued, switches []string) (map[string]string, error) {
	out := map[string]string{}
	isIn := func(l []string, s string) bool {
		for _, x := range l {
			if x == s {
				return true
			}
		}
		return false
	}
	for i := 0; i < len(args); i++ {
		a := args[i]
		switch {
		case isIn(switches, a):
			if _, dup := out[a]; dup {
				return nil, fmt.Errorf("%s given twice", a)
			}
			out[a] = "true"
		case isIn(valued, a):
			if i+1 >= len(args) || strings.HasPrefix(args[i+1], "--") {
				return nil, fmt.Errorf("%s needs a value", a)
			}
			if _, dup := out[a]; dup {
				return nil, fmt.Errorf("%s given twice", a)
			}
			out[a] = args[i+1]
			i++
		default:
			return nil, fmt.Errorf("unknown argument %s", a)
		}
	}
	return out, nil
}

// terminalMarker reports whether the Feature workspace/terminal is installed (SB-004).
func (p process) terminalMarker() bool {
	fi, err := os.Stat(filepath.Join(p.markers, "terminal", "feature.json"))
	return err == nil && fi.Mode().IsRegular()
}

// terminalConfigPath is the configPath member of the terminal marker ("" where absent).
func (p process) terminalConfigPath() string {
	data, err := os.ReadFile(filepath.Join(p.markers, "terminal", "feature.json"))
	if err != nil || len(data) > 1<<16 {
		return ""
	}
	var m struct {
		ConfigPath string `json:"configPath"`
	}
	if json.Unmarshal(data, &m) != nil || !filepath.IsAbs(m.ConfigPath) {
		return ""
	}
	return m.ConfigPath
}

// definitionPath resolves the definition as terminal-workspace TW-009 does (settings.definitionResolution).
func (p process) definitionPath(flag string) string {
	if flag != "" {
		return flag
	}
	if cp := p.terminalConfigPath(); cp != "" {
		return cp
	}
	cwd, err := p.cwd()
	if err != nil {
		return ""
	}
	for _, rel := range []string{".devcontainer/devcontainer.json", ".devcontainer.json"} {
		path := filepath.Join(cwd, rel)
		if fi, err := os.Stat(path); err == nil && fi.Mode().IsRegular() {
			return path
		}
	}
	return ""
}

// loadSettings reads the section of the definition (SB-060); the path is "" where there is no definition.
func (p process) loadSettings(path string) (sidebar.Settings, *refusal) {
	if path == "" {
		return sidebar.DefaultSettings(), nil
	}
	seam.Trace("open", map[string]any{"path": path})
	f, err := os.Open(path)
	if err != nil {
		if os.IsNotExist(err) {
			return sidebar.DefaultSettings(), nil
		}
		return sidebar.Settings{}, refuse("definition_invalid", "the definition cannot be read")
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, sidebar.MaxDefinitionBytes+1))
	if err != nil {
		return sidebar.Settings{}, refuse("definition_invalid", "the definition cannot be read")
	}
	def, ok := sidebar.ParseDefinition(data)
	if !ok {
		return sidebar.Settings{}, refuse("definition_invalid", "the definition does not parse (JSONC, at most 1 MiB)")
	}
	r := sidebar.ResolveSettings(def)
	if !r.OK {
		return sidebar.Settings{}, refuse("definition_invalid", "customizations.aibox.workspace.sidebar holds an unknown member, a value of another type or a width below 20")
	}
	return *r.Settings, nil
}

// tmuxRefusal maps a failed tmux call to a refusal.
func tmuxRefusal(err error) *refusal {
	if err == sidebar.ErrNotFound {
		return refuse("invalid_input", "tmux does not know the window")
	}
	return refuse("tmux_unavailable", "tmux is not reachable ("+err.Error()+")")
}

// ------------------------------------------------------------------------------------------------ once

func cmdOnce(p process, args []string) int {
	jsonForm := false
	for i := 0; i+1 < len(args); i++ {
		jsonForm = jsonForm || (args[i] == "--format" && args[i+1] == "json")
	}
	f, err := parseFlags(args, []string{"--format", "--width", "--config"}, nil)
	if err != nil {
		return usageFail(p, err.Error(), jsonForm)
	}
	format := f["--format"]
	if format == "" {
		format = "text"
	}
	if format != "text" && format != "json" {
		return usageFail(p, "--format takes text or json", jsonForm)
	}
	width := 40
	if w, ok := f["--width"]; ok {
		n, err := strconv.Atoi(w)
		if err != nil {
			// S-INVALID-INPUT (reading): a value that is no integer is a usage error; an integer out of range is invalid_input.
			return usageFail(p, "--width takes an integer from 4 to 1000", jsonForm)
		}
		if n < 4 || n > 1000 {
			return fail(p, refuse("invalid_input", "--width takes an integer from 4 to 1000"), jsonForm)
		}
		width = n
	}
	settings, rf := p.loadSettings(p.definitionPath(f["--config"]))
	if rf != nil {
		return fail(p, rf, jsonForm)
	}
	pins := sidebar.LoadPins(p.markers)
	tm := p.tmux()
	col := sidebar.Collector{Tmux: tm, Records: p.dirs().Records(), Pins: pins, Settings: settings}
	now := p.nowSeconds()
	res, cerr := col.Collect(now)
	snap := res.Snapshot
	if cerr != nil {
		snap = sidebar.BuildSnapshot(sidebar.SnapshotInput{Now: now, Pins: pins, Settings: settings})
		snap.Collection.OK = false
	}
	if format == "text" {
		for _, l := range sidebar.Render(snap, width, 1000, false, 0) {
			fmt.Fprintln(p.stdout, l)
		}
		return 0
	}
	setup := &sidebar.Setup{Enabled: settings.Enabled, TerminalFeature: p.terminalMarker(), Sources: []sidebar.SetupSource{
		{ID: sidebar.SourceClaude, Qualified: sidebar.SourceQualified(pins, sidebar.SourceClaude)}}}
	if cerr == nil {
		if out, err := tm.Run("list-keys", "-T", "prefix"); err == nil {
			s, e := keyBound(out, "S"), keyBound(out, "e")
			setup.SnippetIncluded, setup.KeysBound = &s, ptrBool(s && e)
		}
	}
	snap.Setup = setup
	enc := json.NewEncoder(p.stdout)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(snap); err != nil {
		return fail(p, refuse("tmux_unavailable", "the snapshot cannot be encoded"), true)
	}
	return 0
}

func ptrBool(b bool) *bool { return &b }

// keyBound reports whether the table prefix binds key to a command that holds aibox-sidebar (SB-076).
func keyBound(listing, key string) bool {
	for _, line := range strings.Split(listing, "\n") {
		f := strings.Fields(line)
		if len(f) < 5 || f[0] != "bind-key" {
			continue
		}
		table, i := "prefix", 1
		for i < len(f) && strings.HasPrefix(f[i], "-") {
			if f[i] == "-T" && i+1 < len(f) {
				table = f[i+1]
				i++
			}
			i++
		}
		if table == "prefix" && i < len(f) && f[i] == key && strings.Contains(strings.Join(f[i+1:], " "), "aibox-sidebar") {
			return true
		}
	}
	return false
}
