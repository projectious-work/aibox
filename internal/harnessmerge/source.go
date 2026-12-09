package harnessmerge

import (
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"unicode/utf8"
)

// MaxSourceBytes is the HS-097 bound on a managed-entries document.
const MaxSourceBytes = 256 << 10

// MCPServer is one element of mcpServers of schemas/managed-entries.schema.json.
type MCPServer struct {
	Name           string
	Command        string
	Args           []string
	EnvPassthrough []string
	Harnesses      []string
}

// Hook is one element of hooks of schemas/managed-entries.schema.json.
type Hook struct {
	Name           string
	Event          string
	Matcher        string
	HasMatcher     bool
	Command        string
	TimeoutSeconds int
	HasTimeout     bool
	Harnesses      []string
}

// Source is one validated managed-entries document: entries of one owner.
type Source struct {
	Owner      string
	MCPServers []MCPServer
	Hooks      []Hook
}

var (
	ownerPattern   = regexp.MustCompile(`^[a-z][a-z0-9-]{0,31}$`)
	namePattern    = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`)
	eventPattern   = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9]{0,63}$`)
	envNamePattern = regexp.MustCompile(`^[A-Z_][A-Z0-9_]{0,63}$`)
	oneLine        = regexp.MustCompile(`^[^\n\r]*$`)

	mcpHarnessEnum  = map[string]bool{"claude": true, "cursor": true, "gemini": true, "codex": true, "continue": true, "pi": true}
	hookHarnessEnum = map[string]bool{"claude": true, "codex": true, "gemini": true, "cursor": true}
)

// ErrInvalidSource reports a source document that does not validate.
var ErrInvalidSource = errors.New("invalid managed-entries document")

func invalid(format string, args ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalidSource, fmt.Sprintf(format, args...))
}

// ParseSource validates a managed-entries document (HS-040, HS-097).
func ParseSource(text []byte) (*Source, error) {
	if len(text) > MaxSourceBytes {
		return nil, invalid("larger than %d bytes", MaxSourceBytes)
	}
	value, err := ParseStrict(text)
	if err != nil {
		return nil, invalid("not strict JSON")
	}
	document, ok := value.(*Object)
	if !ok {
		return nil, invalid("not an object")
	}
	for _, key := range document.Keys() {
		switch key {
		case "schemaVersion", "owner", "mcpServers", "hooks":
		default:
			return nil, invalid("unknown member")
		}
	}
	if version, _ := document.values["schemaVersion"].(string); version != "aibox.managed-entries/v1" {
		return nil, invalid("schemaVersion")
	}
	owner, _ := document.values["owner"].(string)
	if !ownerPattern.MatchString(owner) {
		return nil, invalid("owner")
	}
	source := &Source{Owner: owner}
	rawServers, hasServers := document.values["mcpServers"]
	rawHooks, hasHooks := document.values["hooks"]
	if !hasServers && !hasHooks {
		return nil, invalid("neither mcpServers nor hooks")
	}
	if hasServers {
		list, ok := rawServers.([]Value)
		if !ok || len(list) > 64 {
			return nil, invalid("mcpServers")
		}
		seen := map[string]bool{}
		for _, item := range list {
			server, err := parseServer(item)
			if err != nil {
				return nil, err
			}
			if seen[server.Name] {
				return nil, invalid("duplicate mcpServers name")
			}
			seen[server.Name] = true
			source.MCPServers = append(source.MCPServers, *server)
		}
	}
	if hasHooks {
		list, ok := rawHooks.([]Value)
		if !ok || len(list) > 64 {
			return nil, invalid("hooks")
		}
		seen := map[string]bool{}
		for _, item := range list {
			hook, err := parseHook(item)
			if err != nil {
				return nil, err
			}
			if seen[hook.Name] {
				return nil, invalid("duplicate hooks name")
			}
			seen[hook.Name] = true
			source.Hooks = append(source.Hooks, *hook)
		}
	}
	return source, nil
}

func members(item Value, allowed ...string) (*Object, error) {
	object, ok := item.(*Object)
	if !ok {
		return nil, invalid("element is not an object")
	}
	known := map[string]bool{}
	for _, name := range allowed {
		known[name] = true
	}
	for _, key := range object.Keys() {
		if !known[key] {
			return nil, invalid("unknown member")
		}
	}
	return object, nil
}

func text(object *Object, key string, required bool, min, max int) (string, bool, error) {
	raw, present := object.values[key]
	if !present {
		if required {
			return "", false, invalid("%s is required", key)
		}
		return "", false, nil
	}
	value, ok := raw.(string)
	length := utf8.RuneCountInString(value)
	if !ok || length < min || length > max || !oneLine.MatchString(value) {
		return "", false, invalid("%s", key)
	}
	return value, true, nil
}

func stringList(object *Object, key string, maxItems int, unique bool, check func(string) bool) ([]string, error) {
	raw, present := object.values[key]
	if !present {
		return nil, nil
	}
	list, ok := raw.([]Value)
	if !ok || len(list) > maxItems {
		return nil, invalid("%s", key)
	}
	out := make([]string, 0, len(list))
	seen := map[string]bool{}
	for _, item := range list {
		value, ok := item.(string)
		if !ok || !check(value) || (unique && seen[value]) {
			return nil, invalid("%s", key)
		}
		seen[value] = true
		out = append(out, value)
	}
	return out, nil
}

func parseServer(item Value) (*MCPServer, error) {
	object, err := members(item, "name", "command", "args", "envPassthrough", "harnesses")
	if err != nil {
		return nil, err
	}
	name, _, err := text(object, "name", true, 1, 64)
	if err != nil || !namePattern.MatchString(name) {
		return nil, invalid("name")
	}
	command, _, err := text(object, "command", true, 1, 512)
	if err != nil {
		return nil, err
	}
	args, err := stringList(object, "args", 64, false, func(value string) bool {
		return utf8.RuneCountInString(value) <= 512 && oneLine.MatchString(value)
	})
	if err != nil {
		return nil, err
	}
	env, err := stringList(object, "envPassthrough", 32, true, envNamePattern.MatchString)
	if err != nil {
		return nil, err
	}
	harnesses, err := stringList(object, "harnesses", 6, true, func(value string) bool { return mcpHarnessEnum[value] })
	if err != nil {
		return nil, err
	}
	return &MCPServer{Name: name, Command: command, Args: args, EnvPassthrough: env, Harnesses: harnesses}, nil
}

func parseHook(item Value) (*Hook, error) {
	object, err := members(item, "name", "event", "matcher", "command", "timeoutSeconds", "harnesses")
	if err != nil {
		return nil, err
	}
	name, _, err := text(object, "name", true, 1, 64)
	if err != nil || !namePattern.MatchString(name) {
		return nil, invalid("name")
	}
	event, _, err := text(object, "event", true, 1, 64)
	if err != nil || !eventPattern.MatchString(event) {
		return nil, invalid("event")
	}
	hook := &Hook{Name: name, Event: event}
	if hook.Matcher, hook.HasMatcher, err = text(object, "matcher", false, 1, 256); err != nil {
		return nil, err
	}
	if hook.Command, _, err = text(object, "command", true, 1, 1024); err != nil {
		return nil, err
	}
	if raw, present := object.values["timeoutSeconds"]; present {
		number, ok := raw.(json.Number)
		seconds, convErr := number.Int64()
		if !ok || convErr != nil || seconds < 1 || seconds > 600 {
			return nil, invalid("timeoutSeconds")
		}
		hook.TimeoutSeconds, hook.HasTimeout = int(seconds), true
	}
	if hook.Harnesses, err = stringList(object, "harnesses", 4, true, func(value string) bool { return hookHarnessEnum[value] }); err != nil {
		return nil, err
	}
	return hook, nil
}

// Merge combines the documents of one owner into one source: entries of the
// same owner given in several files are one set. A name used twice in the
// combined set is refused.
func Merge(sources []*Source) ([]*Source, error) {
	byOwner := map[string]*Source{}
	var order []string
	for _, source := range sources {
		combined, ok := byOwner[source.Owner]
		if !ok {
			combined = &Source{Owner: source.Owner}
			byOwner[source.Owner] = combined
			order = append(order, source.Owner)
		}
		combined.MCPServers = append(combined.MCPServers, source.MCPServers...)
		combined.Hooks = append(combined.Hooks, source.Hooks...)
	}
	out := make([]*Source, 0, len(order))
	for _, owner := range order {
		combined := byOwner[owner]
		names, hooks := map[string]bool{}, map[string]bool{}
		for _, server := range combined.MCPServers {
			if names[server.Name] {
				return nil, invalid("duplicate mcpServers name across sources of one owner")
			}
			names[server.Name] = true
		}
		for _, hook := range combined.Hooks {
			if hooks[hook.Name] {
				return nil, invalid("duplicate hooks name across sources of one owner")
			}
			hooks[hook.Name] = true
		}
		sort.SliceStable(combined.MCPServers, func(a, b int) bool { return combined.MCPServers[a].Name < combined.MCPServers[b].Name })
		out = append(out, combined)
	}
	return out, nil
}
