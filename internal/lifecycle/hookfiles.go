package lifecycle

import (
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// maxHookCommand bounds the host command that a summary shows in full.
const maxHookCommand = 16 << 10

// stringBytes is the sum of the bytes of the strings of a command: the string,
// every element of an array, every name and string of an object.
func stringBytes(value any) int {
	total := 0
	switch typed := value.(type) {
	case string:
		total = len(typed)
	case []any:
		for _, item := range typed {
			total += stringBytes(item)
		}
	case map[string]any:
		for name, item := range typed {
			total += len(name) + stringBytes(item)
		}
	}
	return total
}

// hookDisplay is hostHook.display: the command as the pinned CLI will run it,
// one line per command of an object.
func hookDisplay(value any) []string {
	switch typed := value.(type) {
	case string:
		return []string{typed}
	case []any:
		quoted := make([]string, 0, len(typed))
		for _, item := range typed {
			text, _ := item.(string)
			quoted = append(quoted, "'"+strings.ReplaceAll(text, "'", `'\''`)+"'")
		}
		return []string{strings.Join(quoted, " ")}
	case map[string]any:
		names := make([]string, 0, len(typed))
		for name := range typed {
			names = append(names, name)
		}
		sort.Strings(names)
		var out []string
		for _, name := range names {
			for _, line := range hookDisplay(typed[name]) {
				out = append(out, name+": "+line)
			}
		}
		return out
	}
	return nil
}

const hookSeparators = " \t\r\n;|&()<>=`"

// hookCandidates are the words of a hook command that can name a file
// (hostHook.files).
func hookCandidates(value any) []string {
	var out []string
	split := func(text string) {
		rest := text
		for {
			open := strings.IndexAny(rest, `"'`)
			if open < 0 {
				break
			}
			closing := strings.IndexByte(rest[open+1:], rest[open])
			if closing < 0 {
				break
			}
			out = append(out, rest[open+1:open+1+closing])
			rest = rest[open+closing+2:]
		}
		bare := strings.NewReplacer(`"`, "", `'`, "").Replace(text)
		out = append(out, strings.FieldsFunc(bare, func(r rune) bool { return strings.ContainsRune(hookSeparators, r) })...)
	}
	switch typed := value.(type) {
	case string:
		split(typed)
	case []any:
		for _, item := range typed {
			if text, ok := item.(string); ok {
				out = append(out, text)
				split(text)
			}
		}
	case map[string]any:
		for _, item := range typed {
			out = append(out, hookCandidates(item)...)
		}
	}
	return out
}

// maxHookLookups bounds the candidates that are looked up.
const maxHookLookups = 4096

// hookFiles are the regular files below the root that the command of a host
// hook names, relative to the root and sorted. A symbolic link in a component
// below the root is refused.
func hookFiles(root, canonical, configDir string, command any) ([]string, *refusal) {
	candidates := hookCandidates(command)
	bases := []string{root, configDir}
	seenBase := map[string]bool{root: true, configDir: true}
	files := map[string]bool{}
	lookups := 0
	for next := 0; next < len(bases); next++ {
		for _, candidate := range candidates {
			if candidate == "" || strings.ContainsRune(candidate, 0) || next > 0 && filepath.IsAbs(candidate) {
				continue
			}
			abs := resolveAgainst(bases[next], candidate)
			rel, inside := insideRoot(root, abs)
			if !inside {
				rel, inside = insideRoot(canonical, abs)
			}
			if !inside || rel == "." {
				continue
			}
			if lookups++; lookups > maxHookLookups {
				return nil, refuse(CodeInvalidInput, "initializeCommand names more paths than aibox examines")
			}
			abs = filepath.Join(canonical, rel)
			_, absent, err := belowRoot(canonical, abs)
			if err != nil {
				if absent {
					continue
				}
				if !errors.Is(err, errLink) {
					return nil, refuse(CodeInvalidInput, "initializeCommand names a path that cannot be examined: "+visible(filepath.ToSlash(rel)))
				}
				return nil, refuse(CodeInvalidInput, "initializeCommand names a path that is or passes through a symbolic link: "+visible(filepath.ToSlash(rel)))
			}
			info, err := os.Lstat(abs)
			if err != nil {
				continue
			}
			switch {
			case info.Mode().IsRegular():
				files[filepath.ToSlash(rel)] = true
			case info.IsDir() && !seenBase[filepath.Join(root, rel)]:
				seenBase[filepath.Join(root, rel)] = true
				bases = append(bases, filepath.Join(root, rel))
			}
			if len(files) > maxInputFiles {
				return nil, refuse(CodeInvalidInput, "initializeCommand names more files than the input set holds")
			}
		}
	}
	out := make([]string, 0, len(files))
	for file := range files {
		out = append(out, file)
	}
	sort.Strings(out)
	return out, nil
}
