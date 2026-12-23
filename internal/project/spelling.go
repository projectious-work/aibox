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
	path = OnDiskSpelling(path)
	if rest, found := strings.CutPrefix(path, "/System/Volumes/Data/"); found {
		path = "/" + rest
	}
	for _, name := range []string{"etc", "tmp", "var"} {
		if path == "/private/"+name || strings.HasPrefix(path, "/private/"+name+"/") {
			return strings.TrimPrefix(path, "/private")
		}
	}
	return path
}
