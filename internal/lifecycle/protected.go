package lifecycle

import (
	"bufio"
	"io"
	"os"
	"path/filepath"
	"strings"

	"github.com/projectious-work/aibox/internal/project"
)

// Protected are the host paths that no source may be, contain or lie in
// (protectedPaths).
type Protected struct {
	Files []string
	Dirs  []string
}

// resolvedPath resolves the links of a path; an absent path keeps its absent
// tail behind the resolved existing prefix.
func resolvedPath(path string) string {
	path = filepath.Clean(path)
	rest := ""
	for current := path; ; current = filepath.Dir(current) {
		if real, err := filepath.EvalSymlinks(current); err == nil {
			return project.ComparablePath(filepath.Join(real, rest))
		}
		if current == filepath.Dir(current) {
			return project.ComparablePath(path)
		}
		rest = filepath.Join(filepath.Base(current), rest)
	}
}

// within reports whether path equals dir or lies inside it.
func within(dir, path string) bool {
	_, inside := insideRoot(project.ComparablePath(dir), project.ComparablePath(path))
	return inside
}

// meets is protectedPathRule for one absolute source.
func (p Protected) meets(source string) bool {
	source = resolvedPath(source)
	for _, file := range p.Files {
		if file != "" && within(source, resolvedPath(file)) {
			return true
		}
	}
	for _, dir := range p.Dirs {
		if dir == "" {
			continue
		}
		resolved := resolvedPath(dir)
		if within(source, resolved) || within(resolved, source) {
			return true
		}
	}
	return false
}

// interpreterOf is the script interpreter of an executable, or "".
func interpreterOf(path string) []string {
	file, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer file.Close()
	line, _ := bufio.NewReader(io.LimitReader(file, 512)).ReadString('\n')
	rest, ok := strings.CutPrefix(line, "#!")
	if !ok {
		return nil
	}
	fields := strings.Fields(rest)
	if len(fields) == 0 || !filepath.IsAbs(fields[0]) {
		return nil
	}
	return fields[:1]
}
