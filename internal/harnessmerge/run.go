package harnessmerge

import (
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
)

// ResultSchemaVersion is the schemaVersion of Result.
const ResultSchemaVersion = "aibox.harness-merge/v1"

// Target is one native file of a harness (mcp.supported, hooks.supported).
type Target struct {
	File   string
	Format string
}

var mcpTargets = map[string]Target{
	"claude":   {".mcp.json", "json"},
	"cursor":   {".cursor/mcp.json", "json"},
	"gemini":   {".gemini/settings.json", "json"},
	"codex":    {".codex/config.toml", "toml"},
	"continue": {".continue/mcpServers/{name}.json", "perfile"},
	"pi":       {".pi/mcp.json", "json"},
}

// Elements are listed in the order of rule M11.
var (
	mcpOrder   = []string{"claude", "cursor", "gemini", "codex", "continue", "pi"}
	hooksOrder = []string{"claude", "codex", "gemini", "cursor"}
)

// Supported reports whether a harness has a native file for a kind.
func Supported(harness, kind string) bool {
	if kind == "hooks" {
		_, ok := hookTargets[harness]
		return ok
	}
	_, ok := mcpTargets[harness]
	return ok
}

// Options is one merge run.
type Options struct {
	// Project is the project directory as given (resolved by Run).
	Project string
	// Sources are the validated managed-entries documents.
	Sources []*Source
	// Harnesses are the ids of --harness; empty means every included harness.
	Harnesses []string
	// Included are the installed or named harnesses of the definition.
	Included []string
	// Kind is mcp, hooks or all.
	Kind   string
	DryRun bool
}

// FileResult is one element of files of schemas/merge-result.schema.json.
type FileResult struct {
	Harness string        `json:"harness"`
	Kind    string        `json:"kind"`
	Path    string        `json:"path"`
	Format  string        `json:"format"`
	Action  string        `json:"action"`
	Reason  *string       `json:"reason"`
	Entries []EntryOutput `json:"entries"`
}

// EntryOutput is one entry of a file result.
type EntryOutput struct {
	Name   string  `json:"name"`
	Action string  `json:"action"`
	Reason *string `json:"reason"`
}

// Counts sums the entry and file actions.
type Counts struct {
	Added     int `json:"added"`
	Updated   int `json:"updated"`
	Unchanged int `json:"unchanged"`
	Removed   int `json:"removed"`
	Skipped   int `json:"skipped"`
	Refused   int `json:"refused"`
}

// Result is schemas/merge-result.schema.json.
type Result struct {
	SchemaVersion string       `json:"schemaVersion"`
	DryRun        bool         `json:"dryRun"`
	Owners        []string     `json:"owners"`
	Files         []FileResult `json:"files"`
	Counts        Counts       `json:"counts"`
	// UnsupportedNamed is true when a harness named with --harness has no
	// native file for any considered kind (exit 2, HS-031).
	UnsupportedNamed bool `json:"-"`
	// Refused is true when at least one native file was refused (exit 3).
	Refused bool `json:"-"`
}

type runner struct {
	options  Options
	project  string
	refusal  string
	owners   []*Source
	included map[string]bool
	pending  map[string]string // dry run: the text each file would hold
}

func reasonPtr(reason string) *string {
	if reason == "" {
		return nil
	}
	return &reason
}

// Run performs rules M1 to M14. It returns an error only when the project
// directory cannot be resolved at all.
func Run(options Options) (*Result, error) {
	project, reason, err := CheckProject(options.Project)
	if err != nil {
		return nil, err
	}
	if info, statErr := os.Stat(project); statErr != nil || !info.IsDir() {
		return nil, errors.New("the project is not a directory")
	}
	merged, err := Merge(options.Sources)
	if err != nil {
		return nil, err
	}
	r := &runner{options: options, project: project, refusal: reason, owners: merged,
		included: map[string]bool{}, pending: map[string]string{}}
	for _, id := range options.Included {
		r.included[id] = true
	}
	result := &Result{SchemaVersion: ResultSchemaVersion, DryRun: options.DryRun, Owners: []string{}, Files: []FileResult{}}
	for _, owner := range merged {
		result.Owners = append(result.Owners, owner.Owner)
	}
	named := map[string]bool{}
	for _, id := range options.Harnesses {
		named[id] = true
	}
	supportedKinds := map[string]bool{}
	for _, kind := range kinds(options.Kind) {
		order := mcpOrder
		if kind == "hooks" {
			order = hooksOrder
		}
		// Selected harnesses without a native file for this kind come first
		// in catalog order of the included list, after the files of the kind.
		listed := map[string]bool{}
		for _, harness := range order {
			listed[harness] = true
			if len(named) > 0 && !named[harness] {
				continue
			}
			if len(named) == 0 && !r.included[harness] && r.refusal == "" {
				result.Files = append(result.Files, notSelected(harness, kind))
				continue
			}
			supportedKinds[harness] = true
			result.Files = append(result.Files, r.file(harness, kind))
		}
		var extra []string
		if len(named) > 0 {
			extra = options.Harnesses
		} else {
			extra = options.Included
		}
		seen := map[string]bool{}
		for _, harness := range extra {
			if listed[harness] || seen[harness] {
				continue
			}
			seen[harness] = true
			result.Files = append(result.Files, unsupported(harness, kind))
		}
	}
	for id := range named {
		if !supportedKinds[id] {
			result.UnsupportedNamed = true
		}
	}
	for _, file := range result.Files {
		for _, entry := range file.Entries {
			switch entry.Action {
			case ActionAdded:
				result.Counts.Added++
			case ActionUpdated:
				result.Counts.Updated++
			case ActionUnchanged:
				result.Counts.Unchanged++
			case ActionRemoved:
				result.Counts.Removed++
			case ActionSkipped:
				result.Counts.Skipped++
			}
		}
		if file.Action == "refused" {
			result.Counts.Refused++
			result.Refused = true
		}
	}
	return result, nil
}

func kinds(kind string) []string {
	switch kind {
	case "mcp":
		return []string{"mcp"}
	case "hooks":
		return []string{"hooks"}
	}
	return []string{"mcp", "hooks"}
}

func target(harness, kind string) (Target, bool) {
	if kind == "hooks" {
		hook, ok := hookTargets[harness]
		return Target{File: hook.file, Format: hook.shape}, ok
	}
	found, ok := mcpTargets[harness]
	return found, ok
}

func notSelected(harness, kind string) FileResult {
	found, _ := target(harness, kind)
	return FileResult{Harness: harness, Kind: kind, Path: found.File, Format: found.Format, Action: "not_selected",
		Reason: reasonPtr("harness_not_selected"), Entries: []EntryOutput{}}
}

func unsupported(harness, kind string) FileResult {
	format := "json"
	if kind == "hooks" {
		format = "groups"
	}
	return FileResult{Harness: harness, Kind: kind, Path: "none", Format: format, Action: "unsupported",
		Reason: reasonPtr("no_native_target"), Entries: []EntryOutput{}}
}

func refused(harness, kind string, found Target, reason string) FileResult {
	return FileResult{Harness: harness, Kind: kind, Path: found.File, Format: found.Format, Action: "refused",
		Reason: reasonPtr(reason), Entries: []EntryOutput{}}
}

func outputs(results []EntryResult) []EntryOutput {
	out := make([]EntryOutput, 0, len(results))
	sort.SliceStable(results, func(a, b int) bool { return results[a].Name < results[b].Name })
	for _, entry := range results {
		out = append(out, EntryOutput{Name: entry.Name, Action: entry.Action, Reason: reasonPtr(entry.Reason)})
	}
	return out
}

func changed(results []EntryResult) bool {
	for _, entry := range results {
		if entry.Action == ActionAdded || entry.Action == ActionUpdated || entry.Action == ActionRemoved {
			return true
		}
	}
	return false
}

func (r *runner) file(harness, kind string) FileResult {
	found, _ := target(harness, kind)
	if r.refusal != "" {
		return refused(harness, kind, found, r.refusal)
	}
	if found.Format == "perfile" {
		return r.perFile(harness, kind, found)
	}
	if reason := CheckTarget(r.project, found.File, false); reason != "" {
		return refused(harness, kind, found, reason)
	}
	text, exists, reason := r.read(found.File)
	if reason != "" {
		return refused(harness, kind, found, reason)
	}
	var results []EntryResult
	var out string
	var err error
	if found.Format == "toml" {
		out, results, err = r.mergeTOMLFile(text, harness)
	} else {
		out, results, err = r.mergeJSONFile(text, exists, harness, kind, found.Format)
	}
	if err != nil {
		var refused_ refusal
		if errors.As(err, &refused_) {
			return refused(harness, kind, found, string(refused_))
		}
		return refused(harness, kind, found, ReasonUnparseable)
	}
	file := FileResult{Harness: harness, Kind: kind, Path: found.File, Format: found.Format, Entries: outputs(results)}
	if !changed(results) {
		file.Action = ActionUnchanged
		return file
	}
	file.Action = "updated"
	if !exists {
		file.Action = "created"
	}
	if r.options.DryRun {
		r.pending[found.File] = out
		return file
	}
	if err := writeAtomic(filepath.Join(r.project, found.File), r.project, []byte(out)); err != nil {
		return refused(harness, kind, found, ReasonWriteFailed)
	}
	return file
}

// read returns the text of a project file; a pending dry-run result is read
// before the disk so that two kinds of one file see each other.
func (r *runner) read(relative string) (text string, exists bool, reason string) {
	if pending, ok := r.pending[relative]; ok {
		return pending, true, ""
	}
	path := filepath.Join(r.project, relative)
	info, err := os.Lstat(path)
	if err != nil {
		return "", false, ""
	}
	if info.Size() > MaxNativeBytes {
		return "", true, ReasonUnparseable
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return "", true, ReasonUnparseable
	}
	return string(data), true, ""
}

func (r *runner) mergeJSONFile(text string, exists bool, harness, kind, format string) (string, []EntryResult, error) {
	document := NewObject()
	// An existing zero-byte file is not a JSON document (M2); only an absent file starts empty.
	if exists {
		value, err := ParseStrict([]byte(text))
		if err != nil {
			return "", nil, refusal(ReasonUnparseable)
		}
		object, ok := value.(*Object)
		if !ok {
			return "", nil, refusal(ReasonShape)
		}
		document = object
	}
	var results []EntryResult
	for _, owner := range r.owners {
		var part []EntryResult
		if kind == "hooks" {
			var err error
			if part, err = mergeHooks(document, harness, owner.Owner, owner.Hooks); err != nil {
				return "", nil, err
			}
		} else {
			container := document
			var servers *Object
			if raw, present := container.values["mcpServers"]; present {
				object, ok := raw.(*Object)
				if !ok {
					return "", nil, refusal(ReasonShape)
				}
				servers = object
			} else {
				servers = NewObject()
				container.Set("mcpServers", servers)
			}
			part = mergeJSONMap(servers, owner.Owner, harness, wantedFor(harness, "json", owner))
		}
		results = append(results, part...)
	}
	return Marshal(document), results, nil
}

func wantedFor(harness, format string, owner *Source) map[string]wantedEntry {
	wanted := map[string]wantedEntry{}
	for _, server := range owner.MCPServers {
		if len(server.Harnesses) > 0 && !contains(server.Harnesses, harness) {
			continue
		}
		wanted[server.Name] = mcpEntry(harness, format, server)
	}
	return wanted
}

func (r *runner) mergeTOMLFile(text, harness string) (string, []EntryResult, error) {
	var results []EntryResult
	for _, owner := range r.owners {
		out, part, err := mergeTOML(text, owner.Owner, wantedFor(harness, "toml", owner))
		if err != nil {
			return "", nil, err
		}
		text = out
		results = append(results, part...)
	}
	return text, results, nil
}

func (r *runner) perFile(harness, kind string, found Target) FileResult {
	directory := ".continue/mcpServers"
	if reason := CheckTarget(r.project, directory, true); reason != "" {
		return refused(harness, kind, found, reason)
	}
	existing := map[string]string{}
	exists := false
	entries, _ := os.ReadDir(filepath.Join(r.project, directory))
	for _, entry := range entries {
		name := entry.Name()
		if !strings.HasSuffix(name, ".json") {
			continue
		}
		stem := strings.TrimSuffix(name, ".json")
		path := filepath.Join(r.project, directory, name)
		if info, err := os.Lstat(path); err != nil || !info.Mode().IsRegular() {
			continue
		}
		exists = true
		text, _, reason := r.read(filepath.Join(directory, name))
		if reason != "" {
			return refused(harness, kind, found, reason)
		}
		existing[stem] = text
	}
	for stem := range r.pendingStems(directory) {
		existing[stem] = r.pending[filepath.Join(directory, stem+".json")]
	}
	var results []EntryResult
	final := map[string]*string{}
	for _, owner := range r.owners {
		wanted := wantedFor(harness, "perfile", owner)
		for name := range wanted {
			if reason := CheckTarget(r.project, filepath.Join(directory, name+".json"), false); reason != "" {
				return refused(harness, kind, found, reason)
			}
		}
		writes, deletes, part, err := mergePerFile(existing, owner.Owner, wanted)
		if err != nil {
			var refused_ refusal
			if errors.As(err, &refused_) {
				return refused(harness, kind, found, string(refused_))
			}
			return refused(harness, kind, found, ReasonUnparseable)
		}
		for name, text := range writes {
			existing[name] = text
			copyOf := text
			final[name] = &copyOf
		}
		for _, name := range deletes {
			delete(existing, name)
			final[name] = nil
		}
		results = append(results, part...)
	}
	file := FileResult{Harness: harness, Kind: kind, Path: found.File, Format: found.Format, Entries: outputs(results)}
	if !changed(results) {
		file.Action = ActionUnchanged
		return file
	}
	file.Action = "updated"
	if !exists {
		file.Action = "created"
	}
	names := make([]string, 0, len(final))
	for name := range final {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		relative := filepath.Join(directory, name+".json")
		switch {
		case r.options.DryRun && final[name] != nil:
			r.pending[relative] = *final[name]
		case r.options.DryRun:
		case final[name] != nil:
			if err := writeAtomic(filepath.Join(r.project, relative), r.project, []byte(*final[name])); err != nil {
				return refused(harness, kind, found, ReasonWriteFailed)
			}
		default:
			if err := os.Remove(filepath.Join(r.project, relative)); err != nil {
				return refused(harness, kind, found, ReasonWriteFailed)
			}
		}
	}
	return file
}

func (r *runner) pendingStems(directory string) map[string]bool {
	stems := map[string]bool{}
	for path := range r.pending {
		if filepath.Dir(path) == directory {
			stems[strings.TrimSuffix(filepath.Base(path), ".json")] = true
		}
	}
	return stems
}

// writeAtomic writes through a temporary file in the same directory and a
// rename (M9). The mode, and where permitted the owner and group, of a
// replaced file are kept; a new file has mode 0644 and new parent
// directories mode 0755.
func writeAtomic(path, project string, data []byte) error {
	directory := filepath.Dir(path)
	if err := makeDirectories(directory, project); err != nil {
		return err
	}
	mode := os.FileMode(0o644)
	var owner *syscall.Stat_t
	if info, err := os.Stat(path); err == nil {
		mode = info.Mode().Perm()
		owner, _ = info.Sys().(*syscall.Stat_t)
	}
	temporary, err := os.CreateTemp(directory, ".aibox-harness-*")
	if err != nil {
		return err
	}
	name := temporary.Name()
	fail := func(err error) error {
		_ = temporary.Close()
		_ = os.Remove(name)
		return err
	}
	if _, err := temporary.Write(data); err != nil {
		return fail(err)
	}
	if err := temporary.Chmod(mode); err != nil {
		return fail(err)
	}
	if owner != nil {
		_ = temporary.Chown(int(owner.Uid), int(owner.Gid))
	}
	if err := temporary.Sync(); err != nil {
		return fail(err)
	}
	if err := temporary.Close(); err != nil {
		_ = os.Remove(name)
		return err
	}
	if err := os.Rename(name, path); err != nil {
		_ = os.Remove(name)
		return err
	}
	return nil
}

// makeDirectories creates missing parents below the project with mode 0755.
func makeDirectories(directory, project string) error {
	if info, err := os.Stat(directory); err == nil {
		if !info.IsDir() {
			return errors.New("not a directory")
		}
		return nil
	}
	if directory == project || filepath.Dir(directory) == directory {
		return errors.New("no directory")
	}
	if err := makeDirectories(filepath.Dir(directory), project); err != nil {
		return err
	}
	if err := os.Mkdir(directory, 0o755); err != nil {
		if os.IsExist(err) {
			// Created by someone else since the Stat: leave its mode and target alone.
			return nil
		}
		return err
	}
	// The mode is fixed against the umask only for the directory this call created.
	return os.Chmod(directory, 0o755)
}
