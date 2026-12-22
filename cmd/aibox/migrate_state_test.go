package main

import (
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
)

// names lists every path below a directory.
func names(t *testing.T, root string) string {
	t.Helper()
	var out []string
	filepath.WalkDir(root, func(p string, _ fs.DirEntry, err error) error {
		if err == nil {
			out = append(out, strings.TrimPrefix(p, root))
		}
		return nil
	})
	sort.Strings(out)
	return strings.Join(out, "\n")
}

// MG-063 (verification F4): where the per-user state directory lies in the project, apply refuses before any effect.
func TestApplyRefusesAStateDirectoryInsideTheProject(t *testing.T) {
	for _, how := range []string{"XDG_STATE_HOME below the project", "XDG_STATE_HOME links into the project", "the project is HOME"} {
		t.Run(how, func(t *testing.T) {
			h := newHarness(t)
			h.engine = engineUp
			root := v0Project(t, h, "c01-minimal")
			switch how {
			case "XDG_STATE_HOME below the project":
				h.environ = append(h.environ, "XDG_STATE_HOME="+filepath.Join(root, "var/state"))
			case "XDG_STATE_HOME links into the project":
				link := filepath.Join(filepath.Dir(root), "state-link")
				if err := os.Symlink(root, link); err != nil {
					t.Fatal(err)
				}
				h.environ = append(h.environ, "XDG_STATE_HOME="+filepath.Join(link, "var/state"))
			default:
				h.environ = []string{"HOME=" + root, "PATH=/usr/bin:/bin"}
			}
			if code := h.run("migrate", "preview", "--project", root, "--format", "json"); code != 0 {
				t.Fatalf("preview: exit %d %s", code, h.stdout.String())
			}
			env := h.envelope()
			plan := env["data"].(map[string]any)["planId"].(string)
			digest := env["inputDigest"].(string)
			before := names(t, root)
			code := h.run("migrate", "apply", "--project", root, "--plan-id", plan, "--digest", digest, "--yes", "--format", "json", "--log-level", "off")
			env = h.envelope()
			if code != 2 || errorCodeOf(env) != "invalid_input" {
				t.Errorf("apply: exit %d %v", code, env["error"])
			}
			if after := names(t, root); after != before {
				t.Errorf("the refused apply changed the project:\n%s", after)
			}
		})
	}
}
