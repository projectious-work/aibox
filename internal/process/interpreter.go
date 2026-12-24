package process

import (
	"path/filepath"
	"slices"
	"strings"
)

// The interpreter of an operator executable that begins with `#!` (OPC-097)
// and the shims of version managers (OPC-099).

// Search says how the name of a `#!/usr/bin/env NAME` line is looked up.
type Search struct {
	// Launcher is the Dev Container CLI launcher, which aibox starts itself:
	// the folder of its configured path is searched first.
	Launcher bool
	// PATH are the folders of PATH of the child environment.
	PATH []string
}

// Script is how a launcher that begins with `#!` is started (OPC-098).
type Script struct {
	// Path is the resolved interpreter, Arg0 the path of the line or of the
	// found name, Word the one word after that path, or "".
	Path, Arg0, Word string
}

// programFiles is what the determination of an interpreter reads.
type programFiles struct {
	// resolve follows links; it fails where nothing is at the path.
	resolve func(string) (string, error)
	// runnable is a regular file that the effective user may execute.
	runnable func(string) bool
	// script reports whether a resolved file begins with `#!`.
	script func(string) (bool, error)
}

const envPath = "/usr/bin/env"

// lineLimit is the length of a `#!` line that aibox accepts; systems cut a
// longer one.
const lineLimit = 256

// folderOf is the folder of a path as it is written: cleaning it would remove
// a `..` that the system resolves after the links before it.
func folderOf(path string) string {
	if i := strings.LastIndexByte(path, filepath.Separator); i > 0 {
		return path[:i]
	}
	return string(filepath.Separator)
}

// shim is OPC-099: such a program chooses the program by files of the project.
func shim(configured, resolved string) *Refused {
	name := filepath.Base(resolved)
	shims := func(path string) bool {
		return slices.Contains(strings.Split(filepath.Dir(path), string(filepath.Separator)), "shims")
	}
	if name != "volta-shim" && name != "mise" && !shims(configured) && !shims(resolved) {
		return nil
	}
	return &Refused{Path: configured, Reason: "is a shim of a version manager, which chooses the program by files of the project; " +
		"configure the program itself, as `volta which`, `mise which`, `asdf which` or `nodenv which` names it"}
}

// interpretation is what OPC-097 determined for one `#!` line.
type interpretation struct {
	Script
	// searched are the folders that the name was looked up in, env whether the
	// line is of /usr/bin/env.
	searched []string
	env      bool
}

// interpret determines the interpreter of the `#!` line of an executable. line
// is the first line without its line end. The searched folders are returned
// with a refusal too.
func (fsys programFiles) interpret(configured, line string, search Search) (interpretation, error) {
	var out interpretation
	refused := func(path, reason string) (interpretation, error) { return out, &Refused{Path: path, Reason: reason} }
	if len(line) > lineLimit {
		return refused(configured, "begins with a `#!` line that is too long")
	}
	words := strings.FieldsFunc(strings.TrimPrefix(line, "#!"), func(r rune) bool { return r == ' ' || r == '\t' })
	if len(words) == 0 || !filepath.IsAbs(words[0]) {
		return refused(configured, "has no absolute interpreter in its `#!` line")
	}
	// as written: the system resolves `..` after the links before it
	path := words[0]
	if words[0] == envPath {
		out.env = true
		if len(words) != 2 || strings.ContainsAny(words[1], "/=") || strings.HasPrefix(words[1], "-") || words[1] == "." || words[1] == ".." {
			return refused(configured, "has a `#!` line of env that is not `/usr/bin/env NAME` with one plain name")
		}
		folders := search.PATH
		if search.Launcher {
			folders = append([]string{folderOf(configured)}, folders...)
		}
		path = ""
		for _, folder := range folders {
			if !filepath.IsAbs(folder) || slices.Contains(out.searched, folder) {
				continue
			}
			out.searched = append(out.searched, folder)
			candidate := strings.TrimSuffix(folder, "/") + "/" + words[1]
			if resolved, err := fsys.resolve(candidate); err == nil && fsys.runnable(resolved) {
				path = candidate
				break
			}
		}
		if path == "" {
			reason := "has an interpreter name that is not found in the PATH of the child"
			if search.Launcher {
				reason = "has an interpreter name that is not found in its folder or the PATH of the child; " +
					"put links to the program and to its interpreter into one folder of your own and configure the link there"
			}
			return refused(configured, reason)
		}
	} else {
		if len(words) > 2 {
			return refused(configured, "has a `#!` line with more than one word after the interpreter")
		}
		if len(words) == 2 {
			out.Word = words[1]
		}
	}
	resolved, err := fsys.resolve(path)
	if err != nil || !fsys.runnable(resolved) {
		return refused(path, "is the interpreter and not a file that you can execute")
	}
	out.Path, out.Arg0 = resolved, path
	if !out.env {
		out.Arg0 = words[0]
		if filepath.Base(path) == "env" || filepath.Base(resolved) == "env" {
			return refused(path, "is env in a form other than `/usr/bin/env NAME`")
		}
	}
	if found := shim(path, resolved); found != nil {
		return out, found
	}
	script, err := fsys.script(resolved)
	switch {
	case err != nil:
		return refused(resolved, "is an interpreter that cannot be read")
	case script:
		return refused(resolved, "is an interpreter that is itself a script")
	}
	return out, nil
}
