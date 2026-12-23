//go:build linux || darwin

package process

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// The system resolves `..` after the links before it: the interpreter that is
// examined is the one that is started.
func TestInterpreterPathWithDotDotBehindALink(t *testing.T) {
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	good := program(t, filepath.Join(top, "real/bin/node"), "\x7fELF", 0o755)
	program(t, filepath.Join(top, "a/bin/node"), "\x7fELF", 0o755)
	if err := os.MkdirAll(filepath.Join(top, "real/sub"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink("../real/sub", filepath.Join(top, "a/link")); err != nil {
		t.Fatal(err)
	}
	launcher := program(t, filepath.Join(top, "tool/devcontainer"), "#!"+top+"/a/link/../bin/node\n", 0o755)
	search := Search{Launcher: true}
	found, err := ResolveExecutable(launcher, t.TempDir(), search)
	if err != nil || found.Script == nil || found.Script.Path != good {
		t.Fatalf("%+v: %v", found.Script, err)
	}
	if files, _ := WayOf(launcher, search); !slices.Contains(files, good) {
		t.Errorf("protects %v", files)
	}
}

// A refusal says what is wrong and, where there is one, what helps.
func TestRefusalsSayWhatIsWrong(t *testing.T) {
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	dangling := filepath.Join(top, "dangling")
	if err := os.Symlink("gone", dangling); err != nil {
		t.Fatal(err)
	}
	writable := program(t, filepath.Join(top, "writable"), "\x7fELF", 0o755)
	plain := program(t, filepath.Join(top, "plain"), "\x7fELF", 0o644)
	large := program(t, filepath.Join(top, "large"), "\x7fELF", 0o755)
	if err := os.Chmod(writable, 0o775); err != nil {
		t.Fatal(err)
	}
	if err := os.Truncate(large, maxExecutableBytes+1); err != nil {
		t.Fatal(err)
	}
	lonely := program(t, filepath.Join(top, "lonely"), "#!/usr/bin/env no-such-program\n", 0o755)
	for path, want := range map[string]string{
		filepath.Join(top, "absent"): "does not exist", dangling: "does not exist", writable: "chmod go-w",
		plain: "is not executable", large: "128 MiB", lonely: "one folder of your own",
	} {
		_, err := ResolveExecutable(path, t.TempDir(), Search{Launcher: true, PATH: []string{"/usr/bin"}})
		var refused *Refused
		if !errors.As(err, &refused) || !strings.Contains(err.Error(), want) || refused.Path == "" {
			t.Errorf("%s: %v", path, err)
		}
	}
}

// OPC-087: the real folder of a program is protected too.
func TestWayOfAProgramBehindDotDot(t *testing.T) {
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	docker := program(t, filepath.Join(top, "real/bin/docker"), "\x7fELF", 0o755)
	for _, dir := range []string{"real/sub", "a"} {
		if err := os.MkdirAll(filepath.Join(top, dir), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.Symlink("../real/sub", filepath.Join(top, "a/link")); err != nil {
		t.Fatal(err)
	}
	if files, _ := WayOf(top+"/a/link/../bin/docker", Search{}); !slices.Contains(files, docker) {
		t.Errorf("protects %v", files)
	}
}
