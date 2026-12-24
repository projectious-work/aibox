package lifecycle

import (
	"path/filepath"
	"regexp"
	"strings"
)

var variablePattern = regexp.MustCompile(`\$\{(.*?)\}`)

// substitution replaces the variables of devcontainer.json as the pinned CLI
// does in the child environment (LC-366).
type substitution struct {
	env  map[string]string
	root string
	// container is the value of the two workspace folder variables; empty
	// leaves them as written.
	container string
	// id is the value of ${devcontainerId}; empty leaves it as written.
	id string
}

// placeholderFolder stands for the container workspace folder where no output
// of read-configuration is at hand (metadata.comparison).
const placeholderFolder = "/workspace"

func (s substitution) apply(text string) string {
	if !strings.Contains(text, "${") {
		return text
	}
	return variablePattern.ReplaceAllStringFunc(text, func(found string) string {
		parts := strings.Split(found[2:len(found)-1], ":")
		switch parts[0] {
		case "env", "localEnv":
			if len(parts) < 2 {
				return found
			}
			if value, ok := s.env[parts[1]]; ok {
				return value
			}
			if len(parts) > 2 {
				return parts[2]
			}
			return ""
		case "devcontainerId":
			if s.id != "" {
				return s.id
			}
		case "localWorkspaceFolder":
			return s.root
		case "localWorkspaceFolderBasename":
			return baseName(s.root)
		case "containerWorkspaceFolder":
			if s.container != "" {
				return s.container
			}
		case "containerWorkspaceFolderBasename":
			if s.container != "" {
				return baseName(s.container)
			}
		}
		return found
	})
}

// baseName is the last segment of a folder as the pinned CLI reads it: empty
// for the root of the file system.
func baseName(folder string) string {
	if base := filepath.Base(folder); base != "/" {
		return base
	}
	return ""
}

// withFolder is the substitution with another container workspace folder.
func (s substitution) withFolder(folder string) substitution {
	s.container = folder
	return s
}

// value applies the substitution to every string of a JSON value.
func (s substitution) value(v any) any {
	switch typed := v.(type) {
	case string:
		return s.apply(typed)
	case []any:
		out := make([]any, len(typed))
		for i, item := range typed {
			out[i] = s.value(item)
		}
		return out
	case map[string]any:
		out := make(map[string]any, len(typed))
		for key, item := range typed {
			out[key] = s.value(item)
		}
		return out
	}
	return v
}

// environMap is environment.child as a map.
func environMap(environ []string) map[string]string {
	out := map[string]string{}
	for _, entry := range environ {
		if key, value, ok := strings.Cut(entry, "="); ok {
			out[key] = value
		}
	}
	return out
}
