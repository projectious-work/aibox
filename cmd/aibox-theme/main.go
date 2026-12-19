// Command aibox-theme is the helper of the Feature workspace/theme (workspace-theme@v1 TH-070 to TH-093,
// TH-105). status, list and show only read; choose writes the choice file and runs `aibox refresh`; menu and
// restart-tools talk to the tmux server of the workspace. It honours only the environment inputs of
// executables.aibox-theme.inputsFromEnvironment and makes no network connection.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/theme"
)

// version is the featureVersion of the Feature workspace/theme (TH-104).
const version = "1.0.0"

const usage = `usage: aibox-theme status [--format json|text]
       aibox-theme list [--family ID] [--format json|text]
       aibox-theme show CONSUMER [--format text]
       aibox-theme choose (--theme VARIANT_ID | --toggle-mode | --clear)
       aibox-theme menu --client NAME
       aibox-theme restart-tools [--confirm true|false]
       aibox-theme --version
`

const maxRead = 1 << 20

type process struct {
	args           []string
	env            func(string) string
	stdout, stderr io.Writer
	// run runs a child (argv, optional stdin) and returns its standard output.
	run func(argv []string, stdin string) (string, error)
	// markers is the directory of the marker files (default markerRoot()); bin maps a program to its path (default binary).
	markers string
	bin     func(string) string
	// procName returns the process name of a pid ("" where unknown).
	procName func(pid string) string
}

func main() {
	p := process{args: os.Args[1:], env: os.Getenv, stdout: os.Stdout, stderr: os.Stderr, run: runChild, procName: readComm, markers: markerRoot(), bin: binary}
	os.Exit(run(p))
}

func runChild(argv []string, stdin string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 120*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	var out, errb bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errb
	if stdin != "" {
		cmd.Stdin = strings.NewReader(stdin)
	}
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(errb.String())
		if msg == "" {
			msg = err.Error()
		}
		return out.String(), errors.New(msg)
	}
	return out.String(), nil
}

func readComm(pid string) string {
	if !regexp.MustCompile(`^[0-9]+$`).MatchString(pid) {
		return ""
	}
	data, err := os.ReadFile("/proc/" + pid + "/comm")
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(data))
}

func usageError(p process, msg string) int {
	fmt.Fprintf(p.stderr, "aibox-theme: %s\n%s", msg, usage)
	return 2
}

func failure(p process, format string, a ...any) int {
	fmt.Fprintf(p.stderr, "aibox-theme: "+format+"\n", a...)
	return 1
}

// dirs resolves the three directories from HOME, XDG_CONFIG_HOME and XDG_STATE_HOME.
type dirs struct{ home, config, state string }

func (p process) dirs() dirs {
	d := dirs{home: p.env("HOME")}
	d.config = p.env("XDG_CONFIG_HOME")
	if d.config == "" {
		d.config = filepath.Join(d.home, ".config")
	}
	d.state = p.env("XDG_STATE_HOME")
	if d.state == "" {
		d.state = filepath.Join(d.home, ".local", "state")
	}
	return d
}

func (d dirs) current() string    { return filepath.Join(d.config, "aibox", "generated", "current") }
func (d dirs) choiceFile() string { return filepath.Join(d.state, "aibox", "theme-choice.json") }
func (d dirs) socket() string     { return filepath.Join(d.home, ".tmux", "aibox.sock") }
func readBounded(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, maxRead+1))
	if err != nil {
		return nil, err
	}
	if len(data) > maxRead {
		return nil, fmt.Errorf("%s is larger than 1 MiB", path)
	}
	return data, nil
}

func run(p process) int {
	args := p.args
	if len(args) == 0 {
		return usageError(p, "a command is required")
	}
	cmd, rest := args[0], args[1:]
	switch cmd {
	case "--version":
		if len(rest) != 0 {
			return usageError(p, "--version takes no argument")
		}
		fmt.Fprintln(p.stdout, version)
		return 0
	case "status":
		return cmdStatus(p, rest)
	case "list":
		return cmdList(p, rest)
	case "show":
		return cmdShow(p, rest)
	case "choose":
		return cmdChoose(p, rest)
	case "menu":
		return cmdMenu(p, rest)
	case "restart-tools":
		return cmdRestart(p, rest)
	}
	return usageError(p, "unknown command "+cmd)
}

// flags parses --name value pairs and bare flags of a command.
func parseFlags(rest []string, valued, bare []string) (map[string]string, []string, error) {
	out := map[string]string{}
	var positional []string
	has := func(l []string, s string) bool {
		for _, x := range l {
			if x == s {
				return true
			}
		}
		return false
	}
	for i := 0; i < len(rest); i++ {
		a := rest[i]
		switch {
		case has(bare, a):
			if _, dup := out[a]; dup {
				return nil, nil, fmt.Errorf("%s is given twice", a)
			}
			out[a] = "true"
		case has(valued, a):
			if i+1 >= len(rest) {
				return nil, nil, fmt.Errorf("%s needs a value", a)
			}
			if _, dup := out[a]; dup {
				return nil, nil, fmt.Errorf("%s is given twice", a)
			}
			out[a] = rest[i+1]
			i++
		case strings.HasPrefix(a, "-"):
			return nil, nil, fmt.Errorf("unknown option %s", a)
		default:
			positional = append(positional, a)
		}
	}
	return out, positional, nil
}

func formatOf(p process, f map[string]string, allowed ...string) (string, bool) {
	v, ok := f["--format"]
	if !ok {
		return allowed[0], true
	}
	for _, a := range allowed {
		if a == v {
			return v, true
		}
	}
	usageError(p, "the format is "+strings.Join(allowed, " or "))
	return "", false
}

// ---- markers -------------------------------------------------------------------------------------------

type themeMarker struct {
	state   string // absent, compatible, incompatible
	version *string
}

func (p process) themeMarker() themeMarker {
	data, err := readBounded(filepath.Join(p.markers, "theme", "feature.json"))
	if err != nil {
		return themeMarker{state: "absent"}
	}
	var m struct {
		FeatureVersion string `json:"featureVersion"`
	}
	if json.Unmarshal(data, &m) != nil || m.FeatureVersion == "" {
		return themeMarker{state: "absent"}
	}
	v := m.FeatureVersion
	st := "compatible"
	if strings.SplitN(v, ".", 2)[0] != fmt.Sprint(theme.CompatibleMajor) {
		st = "incompatible"
	}
	return themeMarker{state: st, version: &v}
}

// configPath is the member of the terminal marker; "" where it is absent (aibox then applies TW-009).
func (p process) configPath() string {
	data, err := readBounded(filepath.Join(p.markers, "terminal", "feature.json"))
	if err != nil {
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

// ---- status ----------------------------------------------------------------------------------------------

func nativeKinds(config string) map[string]string {
	existing := map[string]string{}
	for _, c := range []string{"tmux", "starship", "yazi", "lnav"} {
		rel, _ := theme.NativePath(c)
		path := filepath.Join(config, rel)
		li, err := os.Lstat(path)
		if err != nil {
			continue
		}
		kind := "other"
		link := li.Mode()&os.ModeSymlink != 0
		info := li
		if link {
			info, err = os.Stat(path)
			if err != nil {
				existing[rel] = "symlink-broken"
				continue
			}
		}
		switch {
		case info.IsDir():
			kind = "directory"
		case info.Mode().IsRegular():
			kind = "file"
		}
		if link {
			kind = "symlink-" + kind
		}
		existing[rel] = kind
	}
	return existing
}

func status(p process) map[string]any {
	d := p.dirs()
	m := p.themeMarker()
	var selection map[string]any
	var generation any
	if data, err := readBounded(filepath.Join(d.current(), "theme", "selection.json")); err == nil && m.state == "compatible" {
		if json.Unmarshal(data, &selection) == nil {
			if target, err := os.Readlink(d.current()); err == nil {
				if id := filepath.Base(target); regexp.MustCompile(`^[0-9a-f]{12}$`).MatchString(id) {
					generation = id
				}
			}
		} else {
			selection = nil
		}
	}
	serverUp := serverListens(d.socket())
	existing := nativeKinds(d.config)
	live := theme.ComputeLiveness(theme.LiveState{FeatureSelected: m.state != "absent", MarkerState: m.state, TmuxServer: serverUp,
		NativeOverrides: nativeNames(existing)})
	if m.state == "compatible" && selection == nil {
		live = theme.ComputeLiveness(theme.LiveState{FeatureSelected: false, MarkerState: "compatible"})
	}
	over := theme.ComputeOverrides(existing)
	surfaces := map[string]any{}
	for _, s := range theme.Surfaces {
		o := over[s]
		st := live.Surfaces[s]["state"]
		if st == "" {
			st = "unavailable" // no marker: liveness names no surface; the status stays valid against its schema
		}
		row := map[string]any{"state": st, "source": o.Source, "rule": o.Rule, "path": o.Path, "symlink": o.Symlink}
		if o.Reason != "" {
			row["reason"] = o.Reason
		}
		if st == "unavailable" || st == "rebuild" {
			// the generated source applies to a surface that is not rendered
			row["source"], row["rule"], row["symlink"] = "generated", nil, false
			delete(row, "reason")
		}
		surfaces[s] = row
	}
	var fv any
	if m.version != nil {
		fv = *m.version
	}
	out := map[string]any{"schemaVersion": "aibox.theme-status/v1", "installed": m.state != "absent", "featureVersion": fv, "generation": generation,
		"selection": nil, "rebuildRequired": live.RebuildRequired, "sessionRestartRequired": false, "surfaces": surfaces}
	if selection != nil {
		out["selection"] = selection
	}
	if m.state == "compatible" && selection != nil && choiceIgnored(d) {
		out["choiceIgnored"] = true
	}
	return out
}

// serverListens reports whether a process accepts connections on the Unix socket of the workspace tmux server. The file alone proves
// nothing (a killed server leaves it behind): the socket is connected and closed at once, no byte is sent and no process is
// started (TH-071; a local socket is not a network connection).
func serverListens(path string) bool {
	if fi, err := os.Lstat(path); err != nil || fi.Mode()&os.ModeSocket == 0 {
		return false
	}
	c, err := net.DialTimeout("unix", path, time.Second)
	if err != nil {
		return false
	}
	_ = c.Close()
	return true
}

func nativeNames(existing map[string]string) []string {
	var names []string
	for _, c := range []string{"starship", "yazi"} {
		rel, kind := theme.NativePath(c)
		if k := existing[rel]; k == kind || k == "symlink-"+kind {
			names = append(names, c)
		}
	}
	return names
}

// choiceIgnored reports a choice file that exists but does not validate (it is never deleted).
func choiceIgnored(d dirs) bool {
	data, err := readBounded(d.choiceFile())
	if err != nil {
		return false
	}
	_, ok := decodeChoice(data)
	return !ok
}

func decodeChoice(data []byte) (theme.Choice, bool) {
	var c theme.Choice
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if dec.Decode(&c) != nil || !theme.ValidChoice(c) {
		return theme.Choice{}, false
	}
	return c, true
}

func cmdStatus(p process, rest []string) int {
	f, pos, err := parseFlags(rest, []string{"--format"}, nil)
	if err != nil || len(pos) != 0 {
		return usageError(p, "status takes --format json|text")
	}
	format, ok := formatOf(p, f, "text", "json")
	if !ok {
		return 2
	}
	st := status(p)
	ignored, _ := st["choiceIgnored"].(bool)
	delete(st, "choiceIgnored") // not a member of schemas/theme-status.schema.json (spec defect SD-TH-1): the text form reports it
	if format == "json" {
		data, _ := json.MarshalIndent(st, "", "  ")
		fmt.Fprintln(p.stdout, string(data))
		return 0
	}
	fmt.Fprintf(p.stdout, "installed: %v\nfeatureVersion: %v\ngeneration: %v\n", st["installed"], orNone(st["featureVersion"]), orNone(st["generation"]))
	if sel, ok := st["selection"].(map[string]any); ok {
		fmt.Fprintf(p.stdout, "theme: %v (%v, %v mode from %v)\nprompt: %v\nemphasis: %v\n", sel["id"], sel["family"], sel["effectiveMode"], sel["modeSource"], sel["prompt"], sel["emphasis"])
	} else {
		fmt.Fprintln(p.stdout, "theme: none")
	}
	fmt.Fprintf(p.stdout, "rebuildRequired: %v\n", st["rebuildRequired"])
	if ignored {
		fmt.Fprintln(p.stdout, "choice file: invalid (choice_invalid), ignored and kept (it does not validate)")
	}
	surfaces := st["surfaces"].(map[string]any)
	for _, s := range theme.Surfaces {
		row := surfaces[s].(map[string]any)
		fmt.Fprintf(p.stdout, "%-9s %s (%s)\n", s, row["state"], row["source"])
	}
	return 0
}

func orNone(v any) any {
	if v == nil {
		return "none"
	}
	return v
}

// ---- list ---------------------------------------------------------------------------------------------------

func cmdList(p process, rest []string) int {
	f, pos, err := parseFlags(rest, []string{"--format", "--family"}, nil)
	if err != nil || len(pos) != 0 {
		return usageError(p, "list takes --family ID and --format json|text")
	}
	format, ok := formatOf(p, f, "text", "json")
	if !ok {
		return 2
	}
	family := f["--family"]
	if _, has := f["--family"]; has {
		if _, ok := theme.FamilyByID(family); !ok {
			return usageError(p, "unknown theme family "+family)
		}
	}
	var rows []map[string]any
	for _, v := range theme.Variants() {
		if family != "" && v.Family != family {
			continue
		}
		rows = append(rows, map[string]any{"id": v.ID, "family": v.Family, "mode": v.Mode, "variant": v.Variant})
	}
	if format == "json" {
		data, _ := json.MarshalIndent(rows, "", "  ")
		fmt.Fprintln(p.stdout, string(data))
		return 0
	}
	for _, r := range rows {
		fmt.Fprintf(p.stdout, "%s\t%s\t%s\n", r["id"], r["family"], r["mode"])
	}
	return 0
}

// ---- show ----------------------------------------------------------------------------------------------------

var showFiles = map[string]string{
	"tmux": "tmux/palette.conf", "starship": "theme/starship.toml", "shell": "theme/env.sh",
	"yazi": "yazi/theme.toml", "lnav": "theme/lnav/configs/aibox/theme.json",
}

func cmdShow(p process, rest []string) int {
	f, pos, err := parseFlags(rest, []string{"--format"}, nil)
	if err != nil || len(pos) != 1 {
		return usageError(p, "show takes one CONSUMER: tmux, starship, shell, yazi or lnav")
	}
	if v, ok := f["--format"]; ok && v != "text" {
		return usageError(p, "the format is text")
	}
	rel, ok := showFiles[pos[0]]
	if !ok {
		return usageError(p, "unknown consumer "+pos[0])
	}
	data, err := readBounded(filepath.Join(p.dirs().current(), filepath.FromSlash(rel)))
	if err != nil {
		return failure(p, "no generated %s file of the theme part in the current generation; run `aibox refresh`", pos[0])
	}
	_, _ = p.stdout.Write(data)
	return 0
}

// ---- choose --------------------------------------------------------------------------------------------------

var clientName = regexp.MustCompile(`^[A-Za-z0-9/._:@%+=-]{1,128}$`)

// tmuxArgs is the argv of a tmux command on the socket of the workspace.
func (p process) tmuxArgs(args ...string) []string {
	return append([]string{p.bin("tmux"), "-u", "-S", p.dirs().socket()}, args...)
}

// tell shows a message on the client that pressed the key (TH-091). display-message expands formats, so `#` is doubled:
// a path or a line of output that holds `#(...)` is shown, never run.
func (p process) tell(client, message string) {
	args := []string{"display-message"}
	if client != "" {
		args = append(args, "-c", client)
	}
	_, _ = p.run(p.tmuxArgs(append(args, strings.ReplaceAll(message, "#", "##"))...), "")
}

// reasonOf is the text of an error of the aibox child that the client sees: the line that starts with `aibox: ` (the reason
// the CLI prints), not the log lines in front of it. Where there is none, a fixed text says only that the refresh failed.
func reasonOf(err error) string {
	for _, line := range strings.Split(err.Error(), "\n") {
		if reason, ok := strings.CutPrefix(strings.TrimSpace(line), "aibox: "); ok && reason != "" {
			if len(reason) > 200 {
				reason = reason[:200]
			}
			return reason
		}
	}
	return "see the log"
}

func writeChoice(d dirs, c theme.Choice) error {
	dir := filepath.Dir(d.choiceFile())
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	// overrides.choiceFile: the directory is 0700, also where an earlier writer (or a umask) made it wider.
	if fi, err := os.Lstat(dir); err == nil && fi.IsDir() && fi.Mode().Perm()&0o077 != 0 {
		if err := os.Chmod(dir, 0o700); err != nil {
			return err
		}
	}
	if li, err := os.Lstat(d.choiceFile()); err == nil && li.Mode()&os.ModeSymlink != 0 {
		return errors.New("the choice file is a symbolic link")
	}
	data, _ := json.Marshal(c)
	tmp, err := os.CreateTemp(dir, ".theme-choice-*")
	if err != nil {
		return err
	}
	name := tmp.Name()
	defer os.Remove(name)
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(append(data, '\n')); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(name, d.choiceFile())
}

func (p process) refresh() error {
	argv := []string{p.bin("aibox"), "refresh", "--scope", "tmux"}
	if cp := p.configPath(); cp != "" {
		argv = append(argv, "--config", cp)
	}
	_, err := p.run(argv, "")
	return err
}

func cmdChoose(p process, rest []string) int {
	f, pos, err := parseFlags(rest, []string{"--theme", "--client"}, []string{"--toggle-mode", "--clear"})
	if err != nil || len(pos) != 0 {
		return usageError(p, "choose takes --theme VARIANT_ID, --toggle-mode or --clear")
	}
	n := 0
	for _, k := range []string{"--theme", "--toggle-mode", "--clear"} {
		if _, ok := f[k]; ok {
			n++
		}
	}
	if n != 1 {
		return usageError(p, "choose takes exactly one of --theme, --toggle-mode and --clear")
	}
	client := f["--client"]
	if _, ok := f["--client"]; ok && !clientName.MatchString(client) {
		return usageError(p, "the client name is not valid")
	}
	if p.themeMarker().state != "compatible" {
		return failure(p, "the Feature workspace/theme is not installed or not compatible (rebuild the workspace)")
	}
	d := p.dirs()
	var outcome string
	switch {
	case f["--clear"] != "":
		if err := os.Remove(d.choiceFile()); err != nil && !os.IsNotExist(err) {
			return failure(p, "%v", err)
		}
		outcome = "choice cleared"
	default:
		var c theme.Choice
		if id, ok := f["--theme"]; ok {
			c, err = theme.ChoiceTheme(id)
		} else {
			var cur *theme.Choice
			if data, rerr := readBounded(d.choiceFile()); rerr == nil {
				if cc, ok := decodeChoice(data); ok {
					cur = &cc
				}
			}
			if cur == nil {
				cur = p.currentSelectionChoice(d)
			}
			c, err = theme.ChoiceToggle(cur)
		}
		if err != nil {
			p.tell(client, "aibox-theme: "+err.Error())
			return failure(p, "invalid_input: %v", err)
		}
		if err := writeChoice(d, c); err != nil {
			return failure(p, "%v", err)
		}
		id, _ := theme.ChoiceID(c)
		outcome = "theme " + id
	}
	if err := p.refresh(); err != nil {
		p.tell(client, "aibox-theme: refresh failed: "+reasonOf(err))
		return failure(p, "refresh failed: %v", err)
	}
	p.tell(client, "aibox-theme: "+outcome)
	fmt.Fprintln(p.stdout, outcome)
	return 0
}

// currentSelectionChoice derives the choice from the selection of the current generation (the toggle of a settings-based theme).
func (p process) currentSelectionChoice(d dirs) *theme.Choice {
	data, err := readBounded(filepath.Join(d.current(), "theme", "selection.json"))
	if err != nil {
		return nil
	}
	var s struct {
		Family        string  `json:"family"`
		EffectiveMode string  `json:"effectiveMode"`
		Variant       *string `json:"variant"`
	}
	if json.Unmarshal(data, &s) != nil || s.Family == "" {
		return nil
	}
	return &theme.Choice{SchemaVersion: "aibox.theme-choice/v1", Family: s.Family, Mode: s.EffectiveMode}
}

// ---- menu -------------------------------------------------------------------------------------------------------

func cmdMenu(p process, rest []string) int {
	f, pos, err := parseFlags(rest, []string{"--client"}, nil)
	client, has := f["--client"]
	if err != nil || len(pos) != 0 || !has || !clientName.MatchString(client) {
		return usageError(p, "menu takes --client NAME")
	}
	data, err := readBounded(filepath.Join(p.dirs().current(), "theme", "chooser.tmux"))
	if err != nil {
		return failure(p, "no theme/chooser.tmux in the current generation; run `aibox refresh`")
	}
	text := string(data)
	if !strings.Contains(text, "display-menu") {
		return 0 // the chooser is disabled: the file holds only a comment (Q9)
	}
	q := client // validated: no quote, blank or shell character
	text = strings.Replace(text, "display-menu ", "display-menu -c "+q+" ", 1)
	text = strings.ReplaceAll(text, "aibox-theme choose ", "aibox-theme choose --client "+q+" ")
	text = strings.ReplaceAll(text, "aibox-theme restart-tools ", "aibox-theme restart-tools --client "+q+" ")
	if _, err := p.run(p.tmuxArgs("source-file", "-"), text); err != nil {
		return failure(p, "the menu failed: %v", err)
	}
	return 0
}

// ---- restart-tools --------------------------------------------------------------------------------------------------

type pane struct{ id, role, current, startCmd, pid string }

var paneID = regexp.MustCompile(`^%[0-9]+$`)

func eligible(p process, pn pane) (string, bool) {
	if pn.role == "harness" || !paneID.MatchString(pn.id) {
		return "", false
	}
	if pn.role == "files" && pn.current == "yazi" {
		return "yazi", true
	}
	fields := strings.Fields(pn.startCmd)
	if len(fields) == 0 {
		return "", false
	}
	base := filepath.Base(strings.Trim(fields[0], `"'`))
	if (base == "yazi" || base == "lnav") && p.procName(pn.pid) == base {
		return base, true
	}
	return "", false
}

func cmdRestart(p process, rest []string) int {
	f, pos, err := parseFlags(rest, []string{"--confirm", "--client"}, nil)
	if err != nil || len(pos) != 0 {
		return usageError(p, "restart-tools takes --confirm true|false")
	}
	confirm := true
	switch f["--confirm"] {
	case "", "true":
	case "false":
		confirm = false
	default:
		return usageError(p, "--confirm takes true or false")
	}
	client := f["--client"]
	if _, ok := f["--client"]; ok && !clientName.MatchString(client) {
		return usageError(p, "the client name is not valid")
	}
	out, err := p.run(p.tmuxArgs("list-panes", "-a", "-F", "#{pane_id}\t#{@aibox_role}\t#{pane_current_command}\t#{pane_start_command}\t#{pane_pid}"), "")
	if err != nil {
		return failure(p, "no tmux server of the workspace: %v", err)
	}
	own := p.env("TMUX_PANE")
	var targets []string
	var names []string
	for _, line := range strings.Split(strings.TrimRight(out, "\n"), "\n") {
		cols := strings.Split(line, "\t")
		if len(cols) != 5 {
			continue
		}
		pn := pane{cols[0], cols[1], cols[2], cols[3], cols[4]}
		if pn.id == own && own != "" {
			continue
		}
		if name, ok := eligible(p, pn); ok {
			targets = append(targets, pn.id)
			names = append(names, name)
		}
	}
	sort.Strings(targets)
	if len(targets) == 0 {
		p.tell(client, "aibox-theme: no open Yazi or lnav to restart")
		fmt.Fprintln(p.stdout, "no open Yazi or lnav to restart")
		return 0
	}
	if confirm {
		args := []string{"display-menu"}
		if client != "" {
			args = append(args, "-c", client)
		}
		again := "run-shell -b 'aibox-theme restart-tools --confirm false"
		if client != "" {
			again += " --client " + client
		}
		again += "'"
		args = append(args, "-T", "Restart "+strings.Join(names, ", ")+"?", "Yes", "y", again, "No", "n", "")
		if _, err := p.run(p.tmuxArgs(args...), ""); err != nil {
			return failure(p, "the consent menu failed: %v", err)
		}
		return 0
	}
	n := 0
	for _, id := range targets {
		if _, err := p.run(p.tmuxArgs("respawn-pane", "-k", "-t", id), ""); err != nil {
			p.tell(client, "aibox-theme: could not restart "+id)
			return failure(p, "respawn-pane %s: %v", id, err)
		}
		n++
	}
	p.tell(client, fmt.Sprintf("aibox-theme: restarted %d pane(s)", n))
	fmt.Fprintf(p.stdout, "restarted %d pane(s)\n", n)
	return 0
}
