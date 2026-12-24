//go:build linux || darwin

package process

import (
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/project"
	"golang.org/x/sys/unix"
)

// firstLine is the `#!` line of an open file, "" for another file.
func firstLine(file io.ReaderAt) (string, error) {
	head := make([]byte, lineLimit+2)
	n, err := file.ReadAt(head, 0)
	if err != nil && err != io.EOF {
		return "", err
	}
	text := string(head[:n])
	if !strings.HasPrefix(text, "#!") {
		return "", nil
	}
	line, _, _ := strings.Cut(text, "\n")
	return line, nil
}

// openProgram opens a resolved file without following a link and without
// waiting for a FIFO.
func openProgram(path string) (*os.File, error) {
	return os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
}

var hostPrograms = programFiles{
	resolve: func(path string) (string, error) {
		found, err := hostFiles.walk(path)
		return found.resolved, err
	},
	runnable: func(path string) bool {
		info, err := os.Stat(path)
		return err == nil && info.Mode().IsRegular() && unix.Faccessat(unix.AT_FDCWD, path, unix.X_OK, unix.AT_EACCESS) == nil
	},
	script: func(path string) (bool, error) {
		file, err := openProgram(path)
		if err != nil {
			return false, err
		}
		defer file.Close()
		line, err := firstLine(file)
		return line != "", err
	},
}

// trustedProgram applies OPC-081 to OPC-083 and OPC-086 to a further program
// of a `#!` line; the size limit of the executable does not apply to it.
func (a account) trustedProgram(configured, root string) error {
	found, err := a.examine(hostFiles, configured, root)
	if err != nil {
		return err
	}
	facts, err := lstatFacts(found.resolved)
	if err != nil || !a.trustsFile(facts) {
		return &Refused{Path: found.resolved, Reason: a.fileReason(facts)}
	}
	return nil
}

// trustedFolder applies the rules of the directories to a searched folder, or
// to its nearest existing parent where it is absent.
func (a account) trustedFolder(folder, root string) error {
	found, walked := hostFiles.walk(folder)
	directories := found.directories
	if walked == nil {
		directories = append(directories, found.resolved)
	} else if !errors.Is(walked, fs.ErrNotExist) {
		return walked
	}
	for _, one := range found.links {
		if !a.ownerIsTrusted(one.uid) || inProject(root, one.path) {
			return &Refused{Path: one.path, Reason: "is a symbolic link to a searched folder, of another account or inside the project"}
		}
	}
	for _, directory := range directories {
		if inProject(root, directory) {
			return &Refused{Path: directory, Reason: "is a directory inside the project that is searched for the interpreter"}
		}
		facts, err := lstatFacts(directory)
		if err != nil {
			return err
		}
		if reason := a.distrusts(facts); reason != "" {
			return &Refused{Path: directory, Reason: reason}
		}
	}
	return nil
}

// scriptOf is OPC-097 for the opened executable: nil for a program without
// `#!`.
func (a account) scriptOf(configured, root string, file io.ReaderAt, search Search) (*Script, error) {
	line, err := firstLine(file)
	if err != nil || line == "" {
		return nil, err
	}
	found, err := hostPrograms.interpret(configured, line, search)
	if err != nil {
		return nil, err
	}
	for _, folder := range found.searched {
		if err := a.trustedFolder(folder, root); err != nil {
			return nil, err
		}
	}
	if err := a.trustedProgram(found.Arg0, root); err != nil {
		return nil, err
	}
	// env looks the name up itself where the CLI starts the script
	if found.env && !search.Launcher {
		if err := a.trustedProgram(envPath, root); err != nil {
			return nil, err
		}
	}
	found.Path = project.OnDiskSpelling(found.Path)
	return &found.Script, nil
}

// WayOf is what no mount may be or hold besides the executable itself
// (OPC-087): the links on the way to it and to its interpreter, the
// interpreter, and the folders that were searched for it. It judges nothing.
// The file that the system resolves is among them: the text of a configured
// path with `..` behind a link names another folder.
func WayOf(configured string, search Search) (files, links []string) {
	links = LinksOf(configured)
	resolved, err := hostPrograms.resolve(configured)
	if err != nil {
		return nil, links
	}
	files = []string{resolved}
	file, err := openProgram(resolved)
	if err != nil {
		return files, links
	}
	defer file.Close()
	line, err := firstLine(file)
	if err != nil || line == "" {
		return files, links
	}
	found, _ := hostPrograms.interpret(configured, line, search)
	// the walk resolves `..` as the system does; a comparison of the text of
	// a path would not
	real := func(path string) string {
		if walked, err := hostFiles.walk(path); err == nil {
			return walked.resolved
		}
		return filepath.Clean(path)
	}
	for _, folder := range found.searched {
		files = append(files, real(folder))
		links = append(links, LinksOf(folder)...)
	}
	if found.Arg0 != "" {
		files = append(files, found.Path, real(found.Arg0))
		if found.Arg0 == filepath.Clean(found.Arg0) {
			files = append(files, found.Arg0)
		}
		links = append(links, LinksOf(found.Arg0)...)
	}
	return slices.Compact(files), links
}
