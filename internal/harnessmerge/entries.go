package harnessmerge

import (
	"encoding/json"
	"fmt"
	"sort"
	"strings"
)

// Entry actions and skip reasons (interfaces.json mcp.resultActions).
const (
	ActionAdded     = "added"
	ActionUpdated   = "updated"
	ActionUnchanged = "unchanged"
	ActionRemoved   = "removed"
	ActionSkipped   = "skipped"

	SkipCollision   = "name_collision"
	SkipForeign     = "foreign_owner"
	SkipUserEdited  = "user_edited"
	SkipEnvRef      = "env_reference_unsupported"
	SkipEvent       = "unsupported_event"
	SkipOperatorEnd = "operator_endpoint"
)

// markerMember is the JSON ownership member (mcp.markers.json).
const markerMember = "_aibox_managed"

// EntryResult is one entry of a file result; Reason is empty for null.
type EntryResult struct {
	Name   string
	Action string
	Reason string
}

// wantedEntry is a source entry rendered for one harness, or the reason it is
// skipped for that harness.
type wantedEntry struct {
	entry  *Object
	reason string
}

var envReference = map[string]string{
	"claude": "${%s}", "cursor": "${env:%s}", "gemini": "$%s", "pi": "${%s}",
}

func list(items []string) []Value {
	out := make([]Value, 0, len(items))
	for _, item := range items {
		out = append(out, item)
	}
	return out
}

// mcpEntry renders a source server for a harness (mcp.supported, HS-054,
// HS-055). The command basename aibox is skipped as operator_endpoint.
func mcpEntry(harness, format string, server MCPServer) wantedEntry {
	command := server.Command
	if index := strings.LastIndex(command, "/"); index >= 0 {
		command = command[index+1:]
	}
	if command == "aibox" {
		return wantedEntry{reason: SkipOperatorEnd}
	}
	entry := NewObject()
	switch format {
	case "perfile":
		if len(server.EnvPassthrough) > 0 {
			return wantedEntry{reason: SkipEnvRef}
		}
		entry.Set("name", server.Name)
		entry.Set("command", server.Command)
		entry.Set("args", list(server.Args))
	case "toml":
		entry.Set("command", server.Command)
		entry.Set("args", list(server.Args))
		entry.Set("env_vars", list(server.EnvPassthrough))
	default:
		entry.Set("command", server.Command)
		entry.Set("args", list(server.Args))
		if len(server.EnvPassthrough) > 0 {
			env := NewObject()
			for _, name := range server.EnvPassthrough {
				env.Set(name, fmt.Sprintf(envReference[harness], name))
			}
			entry.Set("env", env)
		}
	}
	return wantedEntry{entry: entry}
}

func makeMarker(owner, name string, entry *Object) *Object {
	marker := NewObject()
	marker.Set("owner", owner)
	marker.Set("name", name)
	marker.Set("sha256", Digest(entry))
	return marker
}

// withMarker is the entry followed by its _aibox_managed member.
func withMarker(owner, name string, entry *Object) *Object {
	marked := entry.Clone()
	marked.Set(markerMember, makeMarker(owner, name, entry))
	return marked
}

func stripMarker(value Value) Value {
	object, ok := value.(*Object)
	if !ok {
		return value
	}
	stripped := object.Clone()
	stripped.Delete(markerMember)
	return stripped
}

func markerOf(value Value) *Object {
	object, ok := value.(*Object)
	if !ok {
		return nil
	}
	marker, _ := object.values[markerMember].(*Object)
	return marker
}

func markerText(marker *Object, key string) string {
	text, _ := marker.values[key].(string)
	return text
}

// validMarker is the marker of an entry when its name equals the key of the
// entry; any other marker makes the entry the user's (HS-044).
func validMarker(name string, value Value) *Object {
	marker := markerOf(value)
	if marker != nil && markerText(marker, "name") == name {
		return marker
	}
	return nil
}

// mergeJSONMap applies rule M5 and M6 to the mcpServers object. Names of pi
// that are equal after replacing - by _ are one name.
func mergeJSONMap(container *Object, owner, harness string, wanted map[string]wantedEntry) []EntryResult {
	normal := func(name string) string { return name }
	if harness == "pi" {
		normal = func(name string) string { return strings.ReplaceAll(name, "-", "_") }
	}
	names := map[string]bool{}
	for name := range wanted {
		names[name] = true
	}
	for _, key := range container.Keys() {
		current := container.values[key]
		if marker := validMarker(key, current); marker != nil && markerText(marker, "owner") == owner && namePattern.MatchString(key) {
			names[key] = true
		}
	}
	ordered := make([]string, 0, len(names))
	for name := range names {
		ordered = append(ordered, name)
	}
	sort.Strings(ordered)
	var results []EntryResult
	for _, name := range ordered {
		current, exists := container.values[name]
		want, isWanted := wanted[name]
		var marker *Object
		if exists {
			marker = validMarker(name, current)
		}
		mine := marker != nil && markerText(marker, "owner") == owner
		switch {
		case isWanted && want.entry == nil:
			results = append(results, EntryResult{name, ActionSkipped, want.reason})
		case isWanted:
			fresh := withMarker(owner, name, want.entry)
			switch {
			case !exists:
				collides := false
				for _, key := range container.keys {
					collides = collides || (key != name && normal(key) == normal(name))
				}
				if collides {
					results = append(results, EntryResult{name, ActionSkipped, SkipCollision})
				} else {
					container.Set(name, fresh)
					results = append(results, EntryResult{name, ActionAdded, ""})
				}
			case mine:
				switch {
				case Digest(stripMarker(current)) != markerText(marker, "sha256"):
					results = append(results, EntryResult{name, ActionSkipped, SkipUserEdited})
				case Equal(current, fresh):
					results = append(results, EntryResult{name, ActionUnchanged, ""})
				default:
					container.Set(name, fresh)
					results = append(results, EntryResult{name, ActionUpdated, ""})
				}
			case marker != nil:
				results = append(results, EntryResult{name, ActionSkipped, SkipForeign})
			default:
				results = append(results, EntryResult{name, ActionSkipped, SkipCollision})
			}
		default:
			if Digest(stripMarker(current)) != markerText(marker, "sha256") {
				results = append(results, EntryResult{name, ActionSkipped, SkipUserEdited})
			} else {
				container.Delete(name)
				results = append(results, EntryResult{name, ActionRemoved, ""})
			}
		}
	}
	return results
}

func timeoutNumber(seconds int) Value { return json.Number(fmt.Sprint(seconds)) }
