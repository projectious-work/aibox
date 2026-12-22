package migrate

import (
	"path"
	"strings"
)

// The private sources of a v0 project (MG-060, MG-062): the personal files `.aibox-local.*`, every configured local
// env file and everything below a v0 home. A versioned setting that names one of them must not make it an input: its content
// would reach a versioned file, its digest the plan.

var privateHomes = []string{".aibox-home", ".root"}

const privateNamePrefix = ".aibox-local"

// privateReason says why a regular file that a setting names counts as private, or nothing. It compares the cleaned path
// without regard to case (a case-insensitive file system opens the same file under any spelling) and the identity with
// the private files of the root. A file with a second name is not read either: the other name, which may lie anywhere
// below a home, cannot be proven harmless.
func (s *src) privateReason(rel string) string {
	const private = "private file"
	clean := strings.ToLower(path.Clean(rel))
	parts := strings.Split(clean, "/")
	if contains(privateHomes, parts[0]) {
		return private
	}
	for _, p := range parts {
		if strings.HasPrefix(p, privateNamePrefix) {
			return private
		}
	}
	for _, env := range s.localEnvs {
		if clean == strings.ToLower(path.Clean(env)) || s.fs.SameFile(rel, env) {
			return private
		}
	}
	root, err := s.fs.List(".")
	if err != nil {
		return private
	}
	for _, n := range root {
		if strings.HasPrefix(strings.ToLower(n), privateNamePrefix) && s.fs.SameFile(rel, n) {
			return private
		}
	}
	if s.fs.Links(rel) > 1 {
		return "hard link, the other name cannot be proven harmless"
	}
	return ""
}

// reportPrivate reports a configured path that names a private file and says whether it did.
func (s *src) reportPrivate(rel, key string) bool {
	if s.kind(rel) != KindFile {
		return false
	}
	reason := s.privateReason(rel)
	if reason == "" {
		return false
	}
	s.add(newFinding("input_not_read", reason, key, "v0:aibox.toml", ""))
	return true
}
