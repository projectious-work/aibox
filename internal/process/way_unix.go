//go:build linux || darwin

package process

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/project"
)

// The way to an operator executable: every directory in which a component of
// the configured path, or of a symbolic link on the way, is looked up, and
// those links (OPC-083, OPC-086, OPC-087).

const linkLimit = 40

type link struct {
	path   string // in its physical directory
	target string
	uid    uint32
}

type way struct {
	resolved    string
	directories []string
	links       []link
}

// fileSystem is what the walk reads; lstat does not follow links.
type fileSystem struct {
	lstat    func(string) (pathFacts, error)
	readlink func(string) (string, error)
}

var hostFiles = fileSystem{lstat: lstatFacts, readlink: os.Readlink}

// walk resolves an absolute path one component at a time, as the system does:
// ".." leaves the directory that the links before it led to. Where it fails,
// what it has found so far is returned with the error.
func (fsys fileSystem) walk(configured string) (way, error) {
	var found way
	split := func(path string) []string {
		return slices.DeleteFunc(strings.Split(path, string(filepath.Separator)), func(name string) bool { return name == "" || name == "." })
	}
	current, pending := string(filepath.Separator), split(configured)
	seen := map[string]bool{}
	note := func(directory string) {
		if !seen[directory] {
			seen[directory] = true
			found.directories = append(found.directories, directory)
		}
	}
	note(current)
	for len(pending) > 0 {
		name := pending[0]
		pending = pending[1:]
		if name == ".." {
			note(current) // ".." is looked up in the folder that is left
			current = filepath.Dir(current)
			continue
		}
		note(current)
		path := filepath.Join(current, name)
		facts, err := fsys.lstat(path)
		if errors.Is(err, fs.ErrNotExist) {
			return found, &Refused{Path: path, Reason: "does not exist, as after an update that moved the program", Err: err}
		}
		if err != nil {
			return found, &Refused{Path: path, Reason: "cannot be examined", Err: err}
		}
		if facts.mode&os.ModeSymlink == 0 {
			if len(pending) > 0 && !facts.mode.IsDir() {
				return found, &Refused{Path: path, Reason: "is not a directory"}
			}
			current = path
			continue
		}
		if len(found.links) == linkLimit {
			return found, &Refused{Path: path, Reason: "too many symbolic links"}
		}
		target, err := fsys.readlink(path)
		if err != nil {
			return found, err
		}
		found.links = append(found.links, link{path: path, target: target, uid: facts.uid})
		if filepath.IsAbs(target) {
			current = string(filepath.Separator)
		}
		pending = append(split(target), pending...)
	}
	found.resolved = current
	return found, nil
}

// inProject reports whether a path is the canonical project root or lies in it.
func inProject(root, path string) bool {
	relative, err := filepath.Rel(project.ComparablePath(root), project.ComparablePath(path))
	return err == nil && relative != ".." && !hasParentPrefix(relative)
}

// examine walks the way to configured and applies every rule but those of the
// file itself.
func (a account) examine(fsys fileSystem, configured, root string) (way, error) {
	found, err := fsys.walk(configured)
	if err != nil {
		return found, err
	}
	if found.resolved == "" {
		return found, errors.New("operator executable path resolves to nothing")
	}
	if inProject(root, found.resolved) {
		return found, &Refused{Path: found.resolved, Reason: "lies inside the project"}
	}
	for _, one := range found.links {
		switch {
		case !a.ownerIsTrusted(one.uid):
			return found, &Refused{Path: one.path, Reason: "is a symbolic link of another account than yours or root"}
		case inProject(root, one.path):
			return found, &Refused{Path: one.path, Reason: "is a symbolic link inside the project"}
		}
	}
	for _, directory := range found.directories {
		if inProject(root, directory) {
			return found, &Refused{Path: directory, Reason: "is a directory inside the project on the way to the program"}
		}
		facts, err := fsys.lstat(directory)
		if err != nil {
			return found, err
		}
		if reason := a.distrusts(facts); reason != "" {
			return found, &Refused{Path: directory, Reason: reason}
		}
	}
	return found, nil
}

// LinksOf are the symbolic links that are followed on the way to path, as far
// as it can be walked, each in its physical directory (OPC-087).
func LinksOf(path string) []string {
	if !filepath.IsAbs(path) {
		return nil
	}
	found, _ := hostFiles.walk(path)
	out := []string{}
	for _, one := range found.links {
		out = append(out, one.path)
	}
	return out
}
