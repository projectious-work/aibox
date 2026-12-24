package lifecycle

import (
	"path/filepath"
	"strings"

	"github.com/projectious-work/aibox/internal/credentialdelivery"
	"github.com/projectious-work/aibox/internal/project"
)

// Protected are the host paths that no source may be, contain or lie in
// (protectedPaths).
type Protected struct {
	Files []string
	Dirs  []string
	// Links are symbolic links on the way to an executable: a source that is
	// one, or holds one, can exchange it. They are not followed.
	Links []string
}

// nameOf is path with the links of its directory resolved, and its last name
// as it stands, whether it is a link or not.
func nameOf(path string) string {
	path = filepath.Clean(path)
	return filepath.Join(resolvedPath(filepath.Dir(path)), filepath.Base(path))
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
func within(dir, path string) bool { return project.Holds(dir, path) }

// refusedMount is the rule that no approval can pass for a resolved source.
// On macOS folders have further names, and some of them hold the user's data.
func refusedMount(source, target string) (kind string, refused bool) {
	if kind, refused = credentialdelivery.RefusedMount(source, target); refused || !project.Host.MacOS || !filepath.IsAbs(source) {
		return kind, refused
	}
	if broadOnMacOS(source) {
		return "broad_bind_mount", true
	}
	return "", false
}

// broadOnMacOS finds, by file identity, the folders of LC-391 and the broad
// sources of credential-transfer@v3 under any other spelling.
func broadOnMacOS(source string) bool {
	for _, folder := range []string{"/System/Volumes/Data", "/System/Volumes", "/System", "/private", "/Volumes",
		"/", "/etc", "/var", "/var/run", "/run", "/root", "/home", "/Users", "/proc", "/sys", "/dev"} {
		if project.Same(source, folder) {
			return true
		}
	}
	source = project.ComparablePath(source)
	if above := filepath.Dir(source); source != above && (project.Same(above, "/Users") || project.Same(above, "/home")) {
		return true
	}
	// a credential folder in another case
	_, broad := credentialdelivery.RefusedMount("/below/"+strings.ToLower(filepath.Base(source)), "")
	return broad
}

// meets is protectedPathRule for one absolute source.
func (p Protected) meets(source string) bool {
	written := nameOf(source)
	source = resolvedPath(source)
	for _, link := range p.Links {
		// a source that is the link itself, or a directory that holds it
		if name := nameOf(link); within(source, name) || within(written, name) {
			return true
		}
	}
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
