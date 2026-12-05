package harnessmerge

import (
	"fmt"
	"regexp"
	"sort"
)

// hookShape is hooks.shapes: groups (Claude, Codex, Gemini) or flat (Cursor).
type hookTarget struct {
	file   string
	shape  string
	events []string
}

var hookTargets = map[string]hookTarget{
	"claude": {".claude/settings.json", "groups", []string{"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Notification", "Stop", "SessionEnd"}},
	"codex":  {".codex/hooks.json", "groups", []string{"SessionStart", "UserPromptSubmit", "PreToolUse"}},
	"gemini": {".gemini/settings.json", "groups", []string{"BeforeAgent", "AfterAgent", "Notification", "SessionEnd"}},
	"cursor": {".cursor/hooks.json", "flat", []string{"preToolUse", "beforeMCPExecution"}},
}

var flatSuffix = regexp.MustCompile(` # aibox-managed owner=(\S+) name=(\S+) sha256=([0-9a-f]{64})$`)

type hookMarker struct {
	owner, name, sha string
}

func markerOfHook(shape string, item Value) *hookMarker {
	if shape == "groups" {
		marker := markerOf(item)
		if marker == nil {
			return nil
		}
		_, hasOwner := marker.values["owner"]
		_, hasName := marker.values["name"]
		if !hasOwner || !hasName {
			return nil
		}
		if !namePattern.MatchString(markerText(marker, "name")) {
			return nil
		}
		return &hookMarker{markerText(marker, "owner"), markerText(marker, "name"), markerText(marker, "sha256")}
	}
	object, ok := item.(*Object)
	if !ok {
		return nil
	}
	command, _ := object.values["command"].(string)
	match := flatSuffix.FindStringSubmatch(command)
	if match == nil || !namePattern.MatchString(match[2]) {
		return nil
	}
	return &hookMarker{match[1], match[2], match[3]}
}

// plainHook is the item with its marker removed: the value the hash covers.
func plainHook(shape string, item Value) Value {
	if shape == "groups" {
		return stripMarker(item)
	}
	object, ok := item.(*Object)
	if !ok {
		return item
	}
	plain := object.Clone()
	command, _ := plain.values["command"].(string)
	plain.Set("command", flatSuffix.ReplaceAllString(command, ""))
	return plain
}

func buildHook(shape, owner string, hook Hook) *Object {
	if shape == "groups" {
		command := NewObject()
		command.Set("type", "command")
		command.Set("command", hook.Command)
		if hook.HasTimeout {
			command.Set("timeout", timeoutNumber(hook.TimeoutSeconds))
		}
		group := NewObject()
		if hook.HasMatcher {
			group.Set("matcher", hook.Matcher)
		}
		group.Set("hooks", []Value{command})
		return withMarker(owner, hook.Name, group)
	}
	plain := NewObject()
	plain.Set("command", hook.Command)
	item := NewObject()
	item.Set("command", fmt.Sprintf("%s # aibox-managed owner=%s name=%s sha256=%s", hook.Command, owner, hook.Name, Digest(plain)))
	return item
}

// refusal is a file-level refusal reason carried as an error.
type refusal string

func (r refusal) Error() string { return string(r) }

// mergeHooks applies M2 to M7 to the hooks of one document for one owner. It
// returns the entry results, or a refusal.
func mergeHooks(document *Object, harness, owner string, hooks []Hook) ([]EntryResult, error) {
	target := hookTargets[harness]
	shape := target.shape
	var container *Object
	if raw, present := document.values["hooks"]; present {
		object, ok := raw.(*Object)
		if !ok {
			return nil, refusal(ReasonShape)
		}
		for _, key := range object.keys {
			if _, ok := object.values[key].([]Value); !ok {
				return nil, refusal(ReasonShape)
			}
		}
		container = object
	} else {
		container = NewObject()
		document.Set("hooks", container)
	}
	var results []EntryResult
	wanted := map[string]Hook{}
	for _, hook := range hooks {
		if len(hook.Harnesses) > 0 && !contains(hook.Harnesses, harness) {
			continue
		}
		if !contains(target.events, hook.Event) {
			results = append(results, EntryResult{hook.Name, ActionSkipped, SkipEvent})
			continue
		}
		wanted[hook.Name] = hook
	}
	counts := map[string]int{}
	for _, key := range container.keys {
		for _, item := range container.values[key].([]Value) {
			if marker := markerOfHook(shape, item); marker != nil && marker.owner == owner {
				counts[marker.name]++
			}
		}
	}
	for _, count := range counts {
		if count > 1 {
			return nil, refusal(ReasonDuplicateMark)
		}
	}
	locate := func(name string) (string, int, bool) {
		for _, event := range container.keys {
			for index, item := range container.values[event].([]Value) {
				if marker := markerOfHook(shape, item); marker != nil && marker.owner == owner && marker.name == name {
					return event, index, true
				}
			}
		}
		return "", 0, false
	}
	appendTo := func(event string, item Value) {
		existing, _ := container.values[event].([]Value)
		container.Set(event, append(existing, item))
	}
	names := make([]string, 0, len(wanted))
	for name := range wanted {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		hook := wanted[name]
		fresh := buildHook(shape, owner, hook)
		event, index, found := locate(name)
		if !found {
			foreign := false
			for _, key := range container.keys {
				for _, item := range container.values[key].([]Value) {
					if marker := markerOfHook(shape, item); marker != nil && marker.name == name {
						foreign = true
					}
				}
			}
			if foreign {
				results = append(results, EntryResult{name, ActionSkipped, SkipForeign})
				continue
			}
			appendTo(hook.Event, fresh)
			results = append(results, EntryResult{name, ActionAdded, ""})
			continue
		}
		items := container.values[event].([]Value)
		current := items[index]
		marker := markerOfHook(shape, current)
		switch {
		case Digest(plainHook(shape, current)) != marker.sha:
			results = append(results, EntryResult{name, ActionSkipped, SkipUserEdited})
		case event != hook.Event:
			remaining := append(append([]Value{}, items[:index]...), items[index+1:]...)
			if len(remaining) == 0 {
				container.Delete(event)
			} else {
				container.Set(event, remaining)
			}
			appendTo(hook.Event, fresh)
			results = append(results, EntryResult{name, ActionUpdated, ""})
		case Equal(current, fresh):
			results = append(results, EntryResult{name, ActionUnchanged, ""})
		default:
			items[index] = fresh
			results = append(results, EntryResult{name, ActionUpdated, ""})
		}
	}
	for _, event := range container.Keys() {
		items := container.values[event].([]Value)
		kept := make([]Value, 0, len(items))
		removedHere := false
		for _, item := range items {
			marker := markerOfHook(shape, item)
			if marker != nil && marker.owner == owner {
				if _, still := wanted[marker.name]; !still {
					if Digest(plainHook(shape, item)) != marker.sha {
						results = append(results, EntryResult{marker.name, ActionSkipped, SkipUserEdited})
					} else {
						removedHere = true
						results = append(results, EntryResult{marker.name, ActionRemoved, ""})
						continue
					}
				}
			}
			kept = append(kept, item)
		}
		switch {
		case removedHere && len(kept) == 0:
			container.Delete(event)
		case removedHere:
			container.Set(event, kept)
		}
	}
	sort.SliceStable(results, func(a, b int) bool { return results[a].Name < results[b].Name })
	return results, nil
}

func contains(list []string, item string) bool {
	for _, candidate := range list {
		if candidate == item {
			return true
		}
	}
	return false
}
