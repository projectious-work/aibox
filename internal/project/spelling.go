package project

import (
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
)

// FileSystem is what the spelling of a path is read from. The tests replace
// Host to run the rules of macOS on another system.
type FileSystem struct {
	// MacOS says that names are found whatever their case and Unicode
	// normalization, as the default APFS volume does.
	MacOS bool
	// Stat follows links; Names lists the entries of a directory.
	Stat  func(string) (os.FileInfo, error)
	Names func(string) ([]string, error)
}

// Host is the file system of this computer.
var Host = FileSystem{MacOS: runtime.GOOS == "darwin", Stat: os.Stat, Names: entryNames}

func entryNames(directory string) ([]string, error) {
	file, err := os.Open(directory)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return file.Readdirnames(-1)
}

// OnDiskSpelling writes each name of an absolute, clean path without links as
// its directory holds it. On macOS `~/Proj` and `~/proj` are one folder, and
// EvalSymlinks keeps the spelling that it was given; a comparison of paths as
// text, and every identity that is derived from a path, needs one spelling. A
// name that is absent, or whose directory cannot be listed, stays as given.
// On other systems the path is returned unchanged.
func OnDiskSpelling(path string) string {
	if !Host.MacOS || !filepath.IsAbs(path) {
		return path
	}
	spelled := string(filepath.Separator)
	for _, name := range strings.Split(strings.Trim(filepath.Clean(path), "/"), "/") {
		if name != "" {
			spelled = filepath.Join(spelled, onDiskName(spelled, name))
		}
	}
	return spelled
}

func onDiskName(directory, name string) string {
	names, err := Host.Names(directory)
	if err != nil || slices.Contains(names, name) {
		return name
	}
	wanted, err := Host.Stat(filepath.Join(directory, name))
	if err != nil {
		return name
	}
	for _, candidate := range names {
		if found, err := Host.Stat(filepath.Join(directory, candidate)); err == nil && os.SameFile(wanted, found) && strings.EqualFold(candidate, name) {
			return candidate
		}
	}
	// another normalization of the same name
	for _, candidate := range names {
		if found, err := Host.Stat(filepath.Join(directory, candidate)); err == nil && os.SameFile(wanted, found) {
			return candidate
		}
	}
	return name
}

// ComparablePath is the one form in which two resolved paths are compared:
// the on-disk spelling, and on macOS without the prefixes under which the
// same directories appear a second time: /private for etc, tmp and var
// (which are links to it), and the data volume, whose directories the system
// volume shows at the root.
func ComparablePath(path string) string {
	if !Host.MacOS {
		return path
	}
	path = withoutDataVolume(OnDiskSpelling(path))
	for _, name := range []string{"etc", "tmp", "var"} {
		if path == "/private/"+name || strings.HasPrefix(path, "/private/"+name+"/") {
			return strings.TrimPrefix(path, "/private")
		}
	}
	return path
}

const dataVolume = "/System/Volumes/Data"

// withoutDataVolume writes a path below the data volume of macOS as the system
// volume shows it; the data volume itself is "/".
func withoutDataVolume(path string) string {
	if path == dataVolume {
		return "/"
	}
	if rest, found := strings.CutPrefix(path, dataVolume+"/"); found {
		return "/" + rest
	}
	return path
}

// Holds reports whether path is dir or lies inside it, for absolute paths
// without links. On macOS a name counts as the same where the system finds the
// same directory, also where a folder cannot be listed, and names that are
// absent are compared whatever their case.
func Holds(dir, path string) bool {
	dir, path = ComparablePath(dir), ComparablePath(path)
	if relative, err := filepath.Rel(dir, path); err == nil && relative != ".." && !strings.HasPrefix(relative, "../") {
		return true
	}
	if !Host.MacOS {
		return false
	}
	// the deepest existing part of dir, and the absent names below it
	var absent []string
	existing, err := Host.Stat(dir)
	for err != nil && dir != filepath.Dir(dir) {
		absent = append([]string{filepath.Base(dir)}, absent...)
		dir = filepath.Dir(dir)
		existing, err = Host.Stat(dir)
	}
	if err != nil {
		return false
	}
	var below []string // the names of path below current
	for current := path; ; current = filepath.Dir(current) {
		if found, err := Host.Stat(current); err == nil && os.SameFile(existing, found) &&
			len(below) >= len(absent) && slices.EqualFunc(below[:len(absent)], absent, strings.EqualFold) {
			return true
		}
		if current == filepath.Dir(current) {
			return false
		}
		below = append([]string{filepath.Base(current)}, below...)
	}
}
