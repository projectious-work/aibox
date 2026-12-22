package migrate

import (
	"path"
	"strings"
)

// The private sources of a v0 project (MG-060, MG-062): the personal files `.aibox-local.*`, the configured local env
// file and everything below a v0 home. A versioned setting that names one of them must not make it an input: its content
// would reach a versioned file, its digest the plan.

var privateHomes = []string{".aibox-home", ".root"}

const (
	privateNamePrefix = ".aibox-local"
	// privateSearchLimit bounds the search for another name of a file below the v0 homes.
	privateSearchLimit = 4096
)

// privatePath reports a regular file that is private, by its cleaned path without regard to case (a case-insensitive
// filesystem opens the same file under any spelling) or by file identity (a hard link gives it a second name).
func (s *src) privatePath(rel string) bool {
	clean := strings.ToLower(path.Clean(rel))
	parts := strings.Split(clean, "/")
	if contains(privateHomes, parts[0]) {
		return true
	}
	for _, p := range parts {
		if strings.HasPrefix(p, privateNamePrefix) {
			return true
		}
	}
	if s.localEnv != "" && clean == strings.ToLower(path.Clean(s.localEnv)) {
		return true
	}
	root, err := s.fs.List(".")
	if err != nil {
		return true
	}
	var homes []string
	for _, n := range root {
		lower := strings.ToLower(n)
		if strings.HasPrefix(lower, privateNamePrefix) && s.fs.SameFile(rel, n) {
			return true
		}
		if contains(privateHomes, lower) {
			homes = append(homes, n)
		}
	}
	if s.localEnv != "" && s.fs.SameFile(rel, s.localEnv) {
		return true
	}
	return s.fs.Links(rel) > 1 && s.linkedInto(rel, homes)
}

// linkedInto looks for another name of the file below the directories, without following links. It answers yes when it
// cannot tell: a directory that cannot be listed, or more entries than it looks at.
func (s *src) linkedInto(rel string, dirs []string) bool {
	seen := 0
	for len(dirs) > 0 {
		cur := dirs[len(dirs)-1]
		dirs = dirs[:len(dirs)-1]
		if s.kind(cur) != KindDir {
			continue
		}
		names, err := s.fs.List(cur)
		if err != nil {
			return true
		}
		for _, n := range names {
			if seen++; seen > privateSearchLimit {
				return true
			}
			switch p := cur + "/" + n; s.kind(p) {
			case KindDir:
				dirs = append(dirs, p)
			case KindFile:
				if s.fs.SameFile(rel, p) {
					return true
				}
			}
		}
	}
	return false
}
