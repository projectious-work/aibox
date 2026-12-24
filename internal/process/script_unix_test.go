//go:build linux || darwin

package process

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func program(t *testing.T, path, content string, mode os.FileMode) string {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), mode); err != nil {
		t.Fatal(err)
	}
	return path
}

// The layouts of version managers and Homebrew: a launcher of
// `#!/usr/bin/env node` beside its node, reached through a link or not, is
// accepted, and a shim is refused (OPC-097, OPC-099).
func TestLauncherLayouts(t *testing.T) {
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	project := filepath.Join(top, "project")
	if err := os.Mkdir(project, 0o755); err != nil {
		t.Fatal(err)
	}
	const launcher = "#!/usr/bin/env node\n"
	for name, layout := range map[string]struct{ bin, lib, node string }{
		"homebrew": {"homebrew/bin", "homebrew/lib/node_modules/@devcontainers/cli", "homebrew/Cellar/node/1/bin/node"},
		"nvm":      {"u/.nvm/versions/node/v1/bin", "u/.nvm/versions/node/v1/lib/node_modules/@devcontainers/cli", ""},
		"asdf":     {"u/.asdf/installs/nodejs/1/bin", "u/.asdf/installs/nodejs/1/lib/node_modules/@devcontainers/cli", ""},
		"volta":    {"u/aibox-tools", "u/.volta/tools/image/packages/cli/lib", "u/.volta/tools/image/node/1/bin/node"},
	} {
		bin := filepath.Join(top, name, layout.bin)
		script := program(t, filepath.Join(top, name, layout.lib, "devcontainer.js"), launcher, 0o755)
		if err := os.MkdirAll(bin, 0o755); err != nil {
			t.Fatal(err)
		}
		node := filepath.Join(bin, "node")
		if layout.node == "" {
			program(t, node, "\x7fELF", 0o755)
		} else {
			target := program(t, filepath.Join(top, name, layout.node), "\x7fELF", 0o755)
			if err := os.Symlink(target, node); err != nil {
				t.Fatal(err)
			}
		}
		configured := filepath.Join(bin, "devcontainer")
		if err := os.Symlink(script, configured); err != nil {
			t.Fatal(err)
		}
		search := Search{Launcher: true, PATH: []string{"/usr/bin", "/bin"}}
		found, err := ResolveExecutable(configured, project, search)
		if err != nil || found.Path != script || found.Script == nil || found.Script.Arg0 != node {
			t.Errorf("%s: %+v, %v", name, found.Script, err)
		}
		files, links := WayOf(configured, search)
		if !slices.Contains(files, bin) || !slices.Contains(files, node) || !slices.Contains(links, configured) {
			t.Errorf("%s: protects %v and %v", name, files, links)
		}
	}
	for _, shim := range []string{"u/.asdf/shims/devcontainer", "u/mise", "u/volta-shim"} {
		path := program(t, filepath.Join(top, shim), "#!/usr/bin/env bash\n", 0o755)
		if _, err := ResolveExecutable(path, project, Search{Launcher: true, PATH: []string{"/usr/bin", "/bin"}}); err == nil || !strings.Contains(err.Error(), "shim") {
			t.Error(shim, err)
		}
	}
}

// The node of this computer starts a `#!/usr/bin/env node` launcher, also
// where its owner is a number without account.
func TestNodeOfThisSystemStartsTheLauncher(t *testing.T) {
	node, err := exec.LookPath("node")
	if err != nil {
		t.Skip("no node")
	}
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	launcher := program(t, filepath.Join(top, "tool", "devcontainer"),
		"#!/usr/bin/env node\nconsole.log(process.argv0, process.argv.slice(2).join())\n", 0o755)
	found, err := ResolveExecutable(launcher, t.TempDir(), Search{Launcher: true, PATH: []string{filepath.Dir(node), "/usr/bin", "/bin"}})
	if err != nil || found.Script == nil {
		t.Fatalf("%+v: %v", found, err)
	}
	out, err := Run(context.Background(), Request{Executable: found.Script.Path, Argument0: found.Script.Arg0,
		Arguments: []string{found.Path, "a", "b"}, Directory: top})
	if err != nil || out.Stdout != found.Script.Arg0+" a,b\n" {
		t.Fatalf("%q %q %v", out.Stdout, out.Stderr, err)
	}
	t.Log(found.Script.Path)
}
