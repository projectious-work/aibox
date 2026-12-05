package harnessmerge

import (
	"os"
	"os/user"
	"path/filepath"
	"strconv"
	"strings"
)

// Refusal reasons of a file (interfaces.json mcp.resultActions.refuseReasons).
const (
	ReasonUnparseable   = "native_file_unparseable"
	ReasonShape         = "native_shape_mismatch"
	ReasonPathEscape    = "path_escape"
	ReasonNotRegular    = "not_regular_file"
	ReasonWriteFailed   = "write_failed"
	ReasonDuplicateMark = "duplicate_marker"
)

// MaxNativeBytes is the HS-097 bound on a native file.
const MaxNativeBytes = 4 << 20

// realpath resolves symbolic links of the longest existing prefix of path and
// appends the remainder, like a non-strict realpath.
func realpath(path string) (string, error) {
	path, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	rest := ""
	current := path
	for {
		resolved, err := filepath.EvalSymlinks(current)
		if err == nil {
			if rest == "" {
				return resolved, nil
			}
			return filepath.Join(resolved, rest), nil
		}
		parent := filepath.Dir(current)
		if parent == current {
			return "", err
		}
		rest = filepath.Join(filepath.Base(current), rest)
		current = parent
	}
}

// homes returns the resolved home directories of rule M13: $HOME and the
// passwd home of the effective user. ok is false when HOME is unset or empty.
func homes() (list []string, ok bool) {
	home := os.Getenv("HOME")
	if home == "" {
		return nil, false
	}
	for _, candidate := range []string{home, passwdHome()} {
		if candidate == "" {
			continue
		}
		if resolved, err := realpath(candidate); err == nil {
			list = append(list, resolved)
		}
	}
	return list, true
}

func passwdHome() string {
	account, err := user.LookupId(strconv.Itoa(os.Geteuid()))
	if err != nil {
		return ""
	}
	return account.HomeDir
}

// CheckProject applies rule M13 to a project directory and returns its
// resolved path. A non-empty reason refuses every target.
func CheckProject(project string) (resolved, reason string, err error) {
	resolved, err = realpath(project)
	if err != nil {
		return "", "", err
	}
	list, ok := homes()
	if !ok {
		return resolved, ReasonPathEscape, nil
	}
	for _, home := range list {
		if resolved == home || strings.HasPrefix(home, strings.TrimRight(resolved, "/")+"/") ||
			strings.HasPrefix(resolved, strings.TrimRight(home, "/")+"/") {
			return resolved, ReasonPathEscape, nil
		}
	}
	return resolved, "", nil
}

// CheckTarget applies rule M4 to the relative path of a target below the
// resolved project directory: it stays inside, no component is a symbolic
// link, and an existing file is a regular file. wantDir checks a directory
// instead of a regular file.
func CheckTarget(project, relative string, wantDir bool) string {
	real, err := realpath(filepath.Join(project, relative))
	if err != nil || (real != project && !strings.HasPrefix(real, strings.TrimRight(project, "/")+"/")) {
		return ReasonPathEscape
	}
	current := project
	for _, part := range strings.Split(relative, "/") {
		current = filepath.Join(current, part)
		if info, err := os.Lstat(current); err == nil && info.Mode()&os.ModeSymlink != 0 {
			return ReasonNotRegular
		}
	}
	if info, err := os.Lstat(filepath.Join(project, relative)); err == nil {
		if wantDir && !info.IsDir() {
			return ReasonNotRegular
		}
		if !wantDir && !info.Mode().IsRegular() {
			return ReasonNotRegular
		}
	}
	return ""
}
