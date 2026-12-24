package harnessmerge

import (
	"errors"
	"hash/maphash"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strconv"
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
	// root is the project directory, opened once. Every read, create, rename
	// and delete goes through it and follows no link that leaves it (TR-060).
	root *os.Root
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
	root, err := os.OpenRoot(project)
	if err != nil {
		return nil, errors.New("the project is not a directory")
	}
	defer func() { _ = root.Close() }()
	merged, err := Merge(options.Sources)
	if err != nil {
		return nil, err
	}
	r := &runner{options: options, project: project, refusal: reason, owners: merged,
		included: map[string]bool{}, pending: map[string]string{}, root: root}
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
	beforeWrite(r.project)
	if reason := r.linked(found.File); reason != "" {
		return refused(harness, kind, found, reason)
	}
	if err := writeAtomic(r.root, found.File, []byte(out)); err != nil {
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
	if _, err := r.root.Lstat(relative); err != nil {
		if errors.Is(err, fs.ErrNotExist) {
			return "", false, ""
		}
		return "", true, ReasonPathEscape
	}
	// O_NONBLOCK: a pipe that replaced the file does not block the open
	file, err := r.root.OpenFile(relative, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "", true, ReasonPathEscape
	}
	defer func() { _ = file.Close() }()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return "", true, ReasonNotRegular
	}
	data, err := io.ReadAll(io.LimitReader(file, MaxNativeBytes+1))
	if err != nil || len(data) > MaxNativeBytes {
		return "", true, ReasonUnparseable
	}
	return string(data), true, ""
}

// linked refuses a target where a component is now a symbolic link.
func (r *runner) linked(relative string) string {
	current := ""
	for _, part := range strings.Split(filepath.ToSlash(relative), "/") {
		current = filepath.Join(current, part)
		info, err := r.root.Lstat(current)
		switch {
		case errors.Is(err, fs.ErrNotExist):
			return ""
		case err != nil:
			return ReasonPathEscape
		case info.Mode()&os.ModeSymlink != 0:
			return ReasonNotRegular
		}
	}
	return ""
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
	var entries []fs.DirEntry
	if opened, err := r.root.Open(directory); err == nil {
		entries, _ = opened.ReadDir(-1)
		_ = opened.Close()
		sort.Slice(entries, func(a, b int) bool { return entries[a].Name() < entries[b].Name() })
	}
	for _, entry := range entries {
		name := entry.Name()
		if !strings.HasSuffix(name, ".json") {
			continue
		}
		stem := strings.TrimSuffix(name, ".json")
		if info, err := r.root.Lstat(filepath.Join(directory, name)); err != nil || !info.Mode().IsRegular() {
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
	if !r.options.DryRun {
		beforeWrite(r.project)
		for _, name := range names {
			if reason := r.linked(filepath.Join(directory, name+".json")); reason != "" {
				return refused(harness, kind, found, reason)
			}
		}
	}
	for _, name := range names {
		relative := filepath.Join(directory, name+".json")
		switch {
		case r.options.DryRun && final[name] != nil:
			r.pending[relative] = *final[name]
		case r.options.DryRun:
		case final[name] != nil:
			if err := writeAtomic(r.root, relative, []byte(*final[name])); err != nil {
				return refused(harness, kind, found, ReasonWriteFailed)
			}
		default:
			if err := r.root.Remove(relative); err != nil {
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

// randomName gives the changing part of the name of a temporary file. O_EXCL makes the file safe, not the name; the
// seed of maphash comes from the runtime, so that the helper stays free of crypto/rand (gate of V1-10, HS-084).
func randomName() string {
	return strconv.FormatUint(maphash.String(maphash.MakeSeed(), ""), 36)
}

// writeAtomic writes through a temporary file in the same directory and a
// rename (M9). The mode, and where permitted the owner and group, of a
// replaced file are kept; a new file has mode 0644 and new parent
// directories mode 0755. relative is below the project.
func writeAtomic(root *os.Root, relative string, data []byte) error {
	directory := filepath.Dir(relative)
	if err := makeDirectories(root, directory); err != nil {
		return err
	}
	mode := os.FileMode(0o644)
	var owner *syscall.Stat_t
	if info, err := root.Stat(relative); err == nil {
		mode = info.Mode().Perm()
		owner, _ = info.Sys().(*syscall.Stat_t)
	}
	name := filepath.Join(directory, ".aibox-harness-"+randomName())
	temporary, err := root.OpenFile(name, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	fail := func(err error) error {
		_ = temporary.Close()
		_ = root.Remove(name)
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
		_ = root.Remove(name)
		return err
	}
	if err := root.Rename(name, relative); err != nil {
		_ = root.Remove(name)
		return err
	}
	return nil
}

// makeDirectories creates missing parents below the project with mode 0755.
func makeDirectories(root *os.Root, directory string) error {
	if directory == "." {
		return nil
	}
	if info, err := root.Stat(directory); err == nil {
		if !info.IsDir() {
			return errors.New("not a directory")
		}
		return nil
	}
	if err := makeDirectories(root, filepath.Dir(directory)); err != nil {
		return err
	}
	if err := root.Mkdir(directory, 0o755); err != nil {
		if errors.Is(err, fs.ErrExist) {
			// Created by someone else since the Stat: leave its mode and target alone.
			return nil
		}
		return err
	}
	// The mode is fixed against the umask only for the directory this call created.
	return root.Chmod(directory, 0o755)
}
