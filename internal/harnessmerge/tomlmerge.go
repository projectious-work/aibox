package harnessmerge

import (
	"fmt"
	"reflect"
	"regexp"
	"sort"
	"strings"

	toml "github.com/pelletier/go-toml/v2"
)

var fence = regexp.MustCompile(`(?ms)^# aibox-managed:begin owner=(\S+) name=(\S+) sha256=([0-9a-f]{64})\n(.*?)^# aibox-managed:end\n`)

func parseTOML(text string) (map[string]any, error) {
	var table map[string]any
	if err := toml.Unmarshal([]byte(text), &table); err != nil {
		return nil, refusal(ReasonUnparseable)
	}
	if table == nil {
		table = map[string]any{}
	}
	return table, nil
}

// tomlString writes a TOML basic string: JSON escaping plus the DEL control
// character, which TOML forbids unescaped.
func tomlString(text string) string {
	var builder strings.Builder
	quote(&builder, text)
	return strings.ReplaceAll(builder.String(), "\x7f", `\u007f`)
}

func tomlStrings(list Value) string {
	items, _ := list.([]Value)
	parts := make([]string, 0, len(items))
	for _, item := range items {
		parts = append(parts, tomlString(item.(string)))
	}
	return strings.Join(parts, ", ")
}

func tomlBody(name string, entry *Object) string {
	command, _ := entry.Get("command")
	args, _ := entry.Get("args")
	lines := []string{
		fmt.Sprintf("[mcp_servers.%s]", name),
		"command = " + tomlString(command.(string)),
		"args = [" + tomlStrings(args) + "]",
	}
	if env, _ := entry.Get("env_vars"); env != nil && len(env.([]Value)) > 0 {
		lines = append(lines, "env_vars = ["+tomlStrings(env)+"]")
	}
	return strings.Join(lines, "\n") + "\n"
}

// mergeTOML applies M2 to M7 to the text of a Codex configuration. It is
// byte-preserving outside the fences. The whole file is parsed before and the
// result after the merge; a collision is the parsed key mcp_servers.<name>.
func mergeTOML(text, owner string, wanted map[string]wantedEntry) (string, []EntryResult, error) {
	whole, err := parseTOML(text)
	if err != nil {
		return "", nil, err
	}
	fences := fence.FindAllStringSubmatch(text, -1)
	if strings.Count(text, "# aibox-managed:begin") != len(fences) || strings.Count(text, "# aibox-managed:end") != len(fences) {
		return "", nil, refusal(ReasonShape)
	}
	var servers map[string]any
	if raw, present := whole["mcp_servers"]; present {
		table, ok := raw.(map[string]any)
		if !ok {
			return "", nil, refusal(ReasonShape)
		}
		servers = table
	}
	type fenced struct{ whole, owner, name, sha, body string }
	seen := map[[2]string]bool{}
	var blocks []fenced
	for _, match := range fences {
		block := fenced{match[0], match[1], match[2], match[3], match[4]}
		key := [2]string{block.owner, block.name}
		if seen[key] {
			return "", nil, refusal(ReasonDuplicateMark)
		}
		seen[key] = true
		body, err := parseTOML(block.body)
		if err != nil {
			return "", nil, err
		}
		inner, _ := body["mcp_servers"].(map[string]any)
		if len(body) != 1 || len(inner) != 1 || inner[block.name] == nil {
			return "", nil, refusal(ReasonShape)
		}
		if !reflect.DeepEqual(servers[block.name], inner[block.name]) {
			return "", nil, refusal(ReasonShape)
		}
		if !namePattern.MatchString(block.name) {
			return "", nil, refusal(ReasonShape)
		}
		blocks = append(blocks, block)
	}
	mine := map[string]fenced{}
	foreign := map[string]bool{}
	fencedNames := map[string]bool{}
	for _, block := range blocks {
		fencedNames[block.name] = true
		if block.owner == owner {
			mine[block.name] = block
		} else {
			foreign[block.name] = true
		}
	}
	names := map[string]bool{}
	for name := range wanted {
		names[name] = true
	}
	for name := range mine {
		names[name] = true
	}
	ordered := make([]string, 0, len(names))
	for name := range names {
		ordered = append(ordered, name)
	}
	sort.Strings(ordered)
	out := text
	var results []EntryResult
	for _, name := range ordered {
		want, isWanted := wanted[name]
		block, hasBlock := mine[name]
		switch {
		case isWanted && want.entry == nil:
			results = append(results, EntryResult{name, ActionSkipped, want.reason})
		case isWanted:
			body := tomlBody(name, want.entry)
			fresh := fmt.Sprintf("# aibox-managed:begin owner=%s name=%s sha256=%s\n%s# aibox-managed:end\n", owner, name, sum(body), body)
			switch {
			case hasBlock && sum(block.body) != block.sha:
				results = append(results, EntryResult{name, ActionSkipped, SkipUserEdited})
			case hasBlock && block.whole == fresh:
				results = append(results, EntryResult{name, ActionUnchanged, ""})
			case hasBlock:
				out = strings.ReplaceAll(out, block.whole, fresh)
				results = append(results, EntryResult{name, ActionUpdated, ""})
			case foreign[name]:
				results = append(results, EntryResult{name, ActionSkipped, SkipForeign})
			case !fencedNames[name] && hasKey(servers, name):
				results = append(results, EntryResult{name, ActionSkipped, SkipCollision})
			default:
				switch {
				case out == "" || strings.HasSuffix(out, "\n\n"):
				case strings.HasSuffix(out, "\n"):
					out += "\n"
				default:
					out += "\n\n"
				}
				out += fresh
				results = append(results, EntryResult{name, ActionAdded, ""})
			}
		default:
			if sum(block.body) != block.sha {
				results = append(results, EntryResult{name, ActionSkipped, SkipUserEdited})
			} else {
				out = strings.ReplaceAll(out, block.whole, "")
				results = append(results, EntryResult{name, ActionRemoved, ""})
			}
		}
	}
	if out != text {
		if _, err := parseTOML(out); err != nil {
			return "", nil, err
		}
	}
	return out, results, nil
}

func hasKey(table map[string]any, key string) bool {
	_, present := table[key]
	return present
}
