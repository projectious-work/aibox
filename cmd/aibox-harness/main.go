// Command aibox-harness is the container-local helper of harness-state@v2: it
// prints the harness plan, starts one harness in a pane with a fallback shell,
// and merges managed MCP and hook entries into project-scope native files.
// It opens no network connection, installs nothing, authenticates nothing and
// is not an operation of operation-core@v1.
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/harnesslaunch"
	"github.com/projectious-work/aibox/internal/harnessmerge"
	"github.com/projectious-work/aibox/internal/harnessstate"
)

// version is the version option of the workspace/runtime Feature. It is a
// source constant, not a linker flag, so that two builds stay byte-identical
// (ownedFeatures[workspace/runtime].tool.build.version).
const version = "1.0.0"

// binDir is harnesses.binDir.
const binDir = harnessstate.BinDir

const (
	exitOK       = 0
	exitInvalid  = 2
	exitRefused  = 3
	exitInternal = 70
)

const usage = `usage:
  aibox-harness --version
  aibox-harness plan [--project DIR] [--probe] [--format json|human]
  aibox-harness launch [ID] [--project DIR] [--dry-run] [--format json|human]
  aibox-harness merge --source FILE [--source FILE ...] [--project DIR] [--harness ID ...]
                      [--kind mcp|hooks|all] [--dry-run] [--format json|human]
`

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

type options struct {
	project   string
	probe     bool
	dryRun    bool
	format    string
	sources   []string
	harnesses []string
	kind      string
	id        string
	hasID     bool
	seams     seams
}

func parse(command string, args []string) (*options, error) {
	parsed := &options{format: "human", kind: "all"}
	for index := 0; index < len(args); index++ {
		argument := args[index]
		name, inline, hasInline := strings.Cut(argument, "=")
		if !strings.HasPrefix(argument, "-") {
			if command == "launch" && !parsed.hasID {
				parsed.id, parsed.hasID = argument, true
				continue
			}
			return nil, fmt.Errorf("unexpected argument")
		}
		next := func() (string, bool) {
			if hasInline {
				return inline, true
			}
			if index+1 >= len(args) {
				return "", false
			}
			index++
			return args[index], true
		}
		value := func() (string, error) {
			text, ok := next()
			if !ok {
				return "", fmt.Errorf("%s needs a value", name)
			}
			return text, nil
		}
		var err error
		switch {
		case name == "--project":
			parsed.project, err = value()
		case name == "--format":
			if parsed.format, err = value(); err == nil && parsed.format != "json" && parsed.format != "human" {
				err = fmt.Errorf("--format is json or human")
			}
		case name == "--probe" && command == "plan" && !hasInline:
			parsed.probe = true
		case name == "--dry-run" && (command == "launch" || command == "merge") && !hasInline:
			parsed.dryRun = true
		case name == "--source" && command == "merge":
			var text string
			if text, err = value(); err == nil {
				parsed.sources = append(parsed.sources, text)
			}
		case name == "--harness" && command == "merge":
			var text string
			if text, err = value(); err == nil {
				parsed.harnesses = append(parsed.harnesses, text)
			}
		case name == "--kind" && command == "merge":
			if parsed.kind, err = value(); err == nil && parsed.kind != "mcp" && parsed.kind != "hooks" && parsed.kind != "all" {
				err = fmt.Errorf("--kind is mcp, hooks or all")
			}
		default:
			handled, seamErr := parsed.seams.option(name, next)
			if !handled {
				return nil, fmt.Errorf("unknown option %s", name)
			}
			err = seamErr
		}
		if err != nil {
			return nil, err
		}
	}
	if parsed.project == "" {
		parsed.project = "."
	}
	return parsed, nil
}

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprint(stderr, usage)
		return exitInvalid
	}
	switch args[0] {
	case "--version":
		if len(args) != 1 {
			fmt.Fprint(stderr, usage)
			return exitInvalid
		}
		fmt.Fprintf(stdout, "aibox-harness %s\n", version)
		return exitOK
	case "-h", "--help", "help":
		fmt.Fprint(stdout, usage)
		return exitOK
	case "plan", "launch", "merge":
	default:
		fmt.Fprintf(stderr, "aibox-harness: unknown command\n%s", usage)
		return exitInvalid
	}
	parsed, err := parse(args[0], args[1:])
	if err != nil {
		fmt.Fprintf(stderr, "aibox-harness: %v\n%s", err, usage)
		return exitInvalid
	}
	switch args[0] {
	case "plan":
		return runPlan(parsed, stdout, stderr)
	case "launch":
		return runLaunch(parsed, stdout, stderr)
	default:
		return runMerge(parsed, stdout, stderr)
	}
}

func writeJSON(out io.Writer, value any) int {
	data, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		return exitInternal
	}
	fmt.Fprintf(out, "%s\n", data)
	return exitOK
}

// loadState reads the definition of the project. strict makes an unreadable
// definition an error; a missing one is an empty definition.
func loadState(project string) (*contract.HarnessState, bool, error) {
	data, exists, err := harnessstate.ReadDefinition(project)
	if err != nil {
		return nil, exists, err
	}
	if !exists {
		return harnessstate.Project(map[string]any{}, nil), false, nil
	}
	state, err := harnessstate.FromDeclaration(data)
	return state, true, err
}

func runPlan(parsed *options, stdout, stderr io.Writer) int {
	state, exists, err := loadState(parsed.project)
	if err != nil || !exists {
		fmt.Fprintln(stderr, "aibox-harness: the project definition .devcontainer/devcontainer.json cannot be read")
		return exitInvalid
	}
	if parsed.probe {
		home := os.Getenv("HOME")
		state = harnessstate.Probe(state, harnessstate.ProbeConfig{BinDir: parsed.seams.binDir(), Home: parsed.seams.home(home)})
	}
	if parsed.format == "json" {
		return writeJSON(stdout, state)
	}
	printPlan(stdout, state)
	return exitOK
}

func printPlan(out io.Writer, state *contract.HarnessState) {
	fmt.Fprintf(out, "panes: %s\n", joinOrNone(state.Panes))
	for _, entry := range state.Harnesses {
		position := "-"
		if entry.Launch.Position != nil {
			position = fmt.Sprint(*entry.Launch.Position)
		}
		fmt.Fprintf(out, "%-10s %-24s pane %s", entry.ID, entry.Status, position)
		if entry.BinaryPresent != nil {
			fmt.Fprintf(out, "  binary %v", *entry.BinaryPresent)
		}
		fmt.Fprintln(out)
	}
	home := "unknown"
	if state.Home.Path != nil {
		home = *state.Home.Path
	}
	fmt.Fprintf(out, "home: %s (%s, persistent %v)\n", home, state.Home.Mount.Kind, state.Home.Persistent)
	fmt.Fprintf(out, "authority: %d sensitive request(s)\n", state.Authority.SensitiveRequestCount)
	for _, finding := range state.Findings {
		harness := "-"
		if finding.Harness != nil {
			harness = *finding.Harness
		}
		fmt.Fprintf(out, "%s %s %s\n", finding.Severity, finding.Code, harness)
	}
}

func joinOrNone(list []string) string {
	if len(list) == 0 {
		return "(none)"
	}
	return strings.Join(list, " ")
}

func runLaunch(parsed *options, stdout, stderr io.Writer) int {
	state, _, err := loadState(parsed.project)
	if err != nil {
		if parsed.dryRun {
			fmt.Fprintln(stderr, "aibox-harness: the project definition .devcontainer/devcontainer.json cannot be read")
			return exitInvalid
		}
		// A pane always ends in a shell: without a readable definition no
		// harness is requested.
		state = harnessstate.Project(map[string]any{}, nil)
	}
	decision := harnesslaunch.Decide(state, parsed.id, parsed.seams.binDir())
	if parsed.dryRun {
		if parsed.format == "json" {
			return writeJSON(stdout, decision)
		}
		fmt.Fprintf(stdout, "%s %s\n", decision.Decision, decision.Reason)
		return exitOK
	}
	return launch(decision, parsed.seams.shell(), stderr)
}

func runMerge(parsed *options, stdout, stderr io.Writer) int {
	if len(parsed.sources) == 0 {
		fmt.Fprintln(stderr, "aibox-harness: merge needs at least one --source FILE; this version ships no managed entry")
		return exitInvalid
	}
	// without the tag trtest every variable of the trust test seams is refused
	// (testSeams.release)
	if name := harnessmerge.RefusedSeam(os.Environ()); name != "" {
		fmt.Fprintf(stderr, "aibox-harness: %s is a test variable that this build refuses\n", name)
		return exitInvalid
	}
	var sources []*harnessmerge.Source
	for _, path := range parsed.sources {
		text, err := readBounded(path, harnessmerge.MaxSourceBytes)
		if err != nil {
			fmt.Fprintln(stderr, "aibox-harness: a source document cannot be read within 256 KiB")
			return exitInvalid
		}
		source, err := harnessmerge.ParseSource(text)
		if err != nil {
			fmt.Fprintf(stderr, "aibox-harness: %v\n", err)
			return exitInvalid
		}
		sources = append(sources, source)
	}
	for _, id := range parsed.harnesses {
		if identity, ok := harnessstate.Lookup(id); !ok || !harnessstate.IDPattern.MatchString(id) || identity.ID == "" {
			fmt.Fprintln(stderr, "aibox-harness: --harness names an unknown harness")
			return exitInvalid
		}
	}
	state, _, err := loadState(parsed.project)
	if err != nil {
		fmt.Fprintln(stderr, "aibox-harness: the project definition .devcontainer/devcontainer.json cannot be read")
		return exitInvalid
	}
	included := make([]string, 0, len(state.Harnesses))
	for _, entry := range state.Harnesses {
		included = append(included, entry.ID)
	}
	result, err := harnessmerge.Run(harnessmerge.Options{
		Project: parsed.project, Sources: sources, Harnesses: parsed.harnesses, Included: included,
		Kind: parsed.kind, DryRun: parsed.dryRun,
	})
	if err != nil {
		fmt.Fprintf(stderr, "aibox-harness: %v\n", err)
		return exitInvalid
	}
	if parsed.format == "json" {
		if code := writeJSON(stdout, result); code != exitOK {
			return code
		}
	} else {
		printMerge(stdout, result)
	}
	switch {
	case result.UnsupportedNamed:
		return exitInvalid
	case result.Refused:
		return exitRefused
	}
	return exitOK
}

func readBounded(path string, limit int64) ([]byte, error) {
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return nil, fmt.Errorf("not a regular file")
	}
	data, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err != nil || int64(len(data)) > limit {
		return nil, fmt.Errorf("too large")
	}
	return data, nil
}

func printMerge(out io.Writer, result *harnessmerge.Result) {
	if result.DryRun {
		fmt.Fprintln(out, "dry run: nothing was written")
	}
	for _, file := range result.Files {
		reason := ""
		if file.Reason != nil {
			reason = " (" + *file.Reason + ")"
		}
		fmt.Fprintf(out, "%-9s %-5s %s %s%s\n", file.Harness, file.Kind, file.Path, file.Action, reason)
		for _, entry := range file.Entries {
			detail := ""
			if entry.Reason != nil {
				detail = " (" + *entry.Reason + ")"
			}
			fmt.Fprintf(out, "    %s %s%s\n", entry.Name, entry.Action, detail)
		}
	}
	c := result.Counts
	fmt.Fprintf(out, "added %d, updated %d, unchanged %d, removed %d, skipped %d, refused %d\n",
		c.Added, c.Updated, c.Unchanged, c.Removed, c.Skipped, c.Refused)
}
