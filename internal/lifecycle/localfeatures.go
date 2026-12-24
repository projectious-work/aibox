package lifecycle

import (
	"encoding/json"
	"errors"
	"io/fs"
	"path/filepath"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/jsonc"
)

// membersRead is metadata.membersRead.
var membersRead = []string{"mounts", "privileged", "capAdd", "securityOpt"}

const featureFile = "devcontainer-feature.json"

// localFeature is one local Feature directory with the members that aibox
// classifies.
type localFeature struct {
	dir     string // relative to the root
	members map[string]any
	// written are the members whose values the CLI writes out (LC-389).
	written map[string]any
}

// relativeReference reports whether a Feature is named by a path.
func relativeReference(name string) bool {
	return strings.HasPrefix(name, ".") || strings.HasPrefix(name, "/")
}

// loadLocalFeatures follows features and the relative dependsOn of local
// Features until no new directory appears (LC-360). The files of every
// directory are part of the input set.
func loadLocalFeatures(in *inputs, root, configDir string, features map[string]any) ([]localFeature, []string, *refusal) {
	var queue []string
	add := func(names map[string]any) {
		for _, name := range sortedKeys(names) {
			if relativeReference(name) {
				queue = append(queue, resolveAgainst(configDir, name))
			}
		}
	}
	add(features)
	seen := map[string]bool{}
	var out []localFeature
	var files []string
	for len(queue) > 0 {
		dir := queue[0]
		queue = queue[1:]
		if seen[dir] {
			continue
		}
		seen[dir] = true
		rel, inside := insideRoot(root, dir)
		if !inside {
			return nil, nil, refuse(CodeInvalidInput, "a local Feature lies outside the project root")
		}
		rel = filepath.ToSlash(rel)
		if r := checkBelowRoot(root, in.canonical, dir); r != nil {
			return nil, nil, r
		}
		real := filepath.Join(in.canonical, rel)
		var bad *refusal
		err := filepath.WalkDir(real, func(path string, entry fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			name, _ := filepath.Rel(in.canonical, path)
			name = filepath.ToSlash(name)
			switch {
			case entry.IsDir():
			case entry.Type().IsRegular():
				if files = append(files, name); len(files) > maxInputFiles {
					bad = refuse(CodeInvalidInput, "the local Features hold more files than the input set allows")
					return fs.SkipAll
				}
			default:
				bad = refuse(CodeInvalidInput, "a local Feature holds a symbolic link or a special file: "+visible(name))
				return fs.SkipAll
			}
			return nil
		})
		if bad != nil {
			return nil, nil, bad
		}
		if err != nil {
			return nil, nil, refuse(CodeInvalidInput, "a local Feature directory cannot be read: "+visible(rel))
		}
		data, err := in.read(filepath.Join(real, featureFile), maxDeclarationBytes)
		if err != nil {
			return nil, nil, refuse(CodeInvalidInput, "a local Feature has no readable "+featureFile+": "+visible(rel))
		}
		var metadata map[string]any
		standard, err := jsonc.Standardize(data)
		if errors.Is(err, jsonc.ErrAmbiguous) {
			return nil, nil, readDifferently(rel + "/" + featureFile)
		}
		if err != nil || json.Unmarshal(standard, &metadata) != nil {
			return nil, nil, refuse(CodeInvalidInput, "the metadata of a local Feature is not a JSON object: "+visible(rel))
		}
		members := map[string]any{}
		for _, key := range membersRead {
			if value, present := metadata[key]; present {
				members[key] = value
			}
		}
		written := map[string]any{}
		for _, key := range []string{"containerUser", "remoteUser", "containerEnv", "mounts", "capAdd", "securityOpt", "entrypoint"} {
			if value, present := metadata[key]; present {
				written[key] = value
			}
		}
		out = append(out, localFeature{dir: rel, members: members, written: written})
		add(asMap(metadata["dependsOn"]))
	}
	return out, files, nil
}

// memberEntry is one classified element of the members that metadata adds.
type memberEntry struct {
	member, kind, target, source string
	sensitive                    bool
	// raw is the element as written, canonically encoded.
	raw string
}

// key is what an entry of the definition must share to hold another one.
func (e memberEntry) key() string { return e.kind + "\x00" + e.target + "\x00" + e.source }

// memberEntries classifies the members metadata.membersRead, one element at a
// time, after substitution, with the classifier of devcontainer.json.
func memberEntries(members map[string]any, sub substitution, foreign func(string) bool) []memberEntry {
	var out []memberEntry
	one := func(member string, element any) {
		raw, _ := json.Marshal(element)
		value := sub.value(element)
		document := map[string]any{member: value}
		if member == "mounts" || member == "capAdd" || member == "securityOpt" {
			document[member] = []any{value}
		}
		encoded, err := json.Marshal(document)
		if err != nil {
			return
		}
		entries, _, err := credentialdelivery.ClassifyWithVolumes(encoded, nil, foreign)
		source := ""
		switch typed := value.(type) {
		case string:
			source = typed
			if member == "mounts" {
				parsed, ok := credentialdelivery.ParseMountString(typed)
				if ok {
					source = parsed.Source
				}
			}
		case map[string]any:
			source, _ = typed["source"].(string)
		}
		if err != nil {
			out = append(out, memberEntry{member: member, kind: "unrecognized", sensitive: true, raw: string(raw)})
			return
		}
		for _, entry := range entries {
			out = append(out, memberEntry{member: member, kind: entry.Kind, target: entry.Target, source: source,
				sensitive: entry.Class == classSensitive, raw: string(raw)})
		}
	}
	for _, member := range membersRead {
		value, present := members[member]
		if !present || value == nil {
			continue
		}
		list, isList := value.([]any)
		if isList && member != "privileged" {
			for _, element := range list {
				one(member, element)
			}
			continue
		}
		if member == "privileged" {
			one(member, value)
			continue
		}
		// a container of the wrong type: nothing can hold it
		raw, _ := json.Marshal(value)
		out = append(out, memberEntry{member: member, kind: "unrecognized", target: member, sensitive: true, raw: string(raw)})
	}
	return out
}

// workspaceVariable is true where an element names a workspace folder of the
// container.
func workspaceVariable(raw string) bool { return strings.Contains(raw, "${containerWorkspaceFolder") }

// newSensitive is the first sensitive entry of added that the definition does
// not hold (LC-360, LC-361). Without a value of the container workspace folder
// an entry that names it is held only by an identical element.
func newSensitive(added, held []memberEntry, folderKnown bool) (memberEntry, bool) {
	keys, raws := map[string]bool{}, map[string]bool{}
	for _, entry := range held {
		if folderKnown || !workspaceVariable(entry.raw) {
			keys[entry.key()] = true
		}
		raws[entry.member+"\x00"+entry.raw] = true
	}
	for _, entry := range added {
		if !entry.sensitive || raws[entry.member+"\x00"+entry.raw] {
			continue
		}
		if !folderKnown && workspaceVariable(entry.raw) || !keys[entry.key()] {
			return entry, true
		}
	}
	return memberEntry{}, false
}

func sortedKeys[T any](values map[string]T) []string {
	out := make([]string, 0, len(values))
	for key := range values {
		out = append(out, key)
	}
	sort.Strings(out)
	return out
}
