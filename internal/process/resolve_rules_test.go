//go:build linux || darwin

package process

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"testing"
)

type fixtureFacts struct {
	Path string `json:"path"`
	Mode string `json:"mode"`
	UID  uint32 `json:"uid"`
	GID  uint32 `json:"gid"`
}

// facts reads the octal mode of a fixture, in which 01000 is the sticky bit.
func (f fixtureFacts) facts(t *testing.T, kind os.FileMode) pathFacts {
	t.Helper()
	bits, err := strconv.ParseUint(f.Mode, 8, 32)
	if err != nil || bits&^0o1777 != 0 {
		t.Fatalf("mode %q: %v", f.Mode, err)
	}
	mode := kind | os.FileMode(bits&0o777)
	if bits&0o1000 != 0 {
		mode |= os.ModeSticky
	}
	return pathFacts{mode: mode, uid: f.UID, gid: f.GID}
}

// TestExecutableAncestorsFixture decides every case of operation-core@v2 with
// the rules of ResolveExecutable, from injected facts, on every system.
func TestExecutableAncestorsFixture(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operation-core/v2/fixtures/executable-ancestors.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Cases []struct {
			ID           string         `json:"id"`
			Expect       string         `json:"expect"`
			OS           string         `json:"os"`
			EffectiveUID uint32         `json:"effectiveUid"`
			Directories  []fixtureFacts `json:"directories"`
			File         fixtureFacts   `json:"file"`
			Configured   string         `json:"configuredPath"`
			ProjectRoot  string         `json:"projectRoot"`
			Accounts     []uint32       `json:"accounts"`
			NameService  string         `json:"nameService"`
			Links        []struct {
				Path   string `json:"path"`
				Target string `json:"target"`
				UID    uint32 `json:"uid"`
			} `json:"links"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	if len(fixture.Cases) == 0 {
		t.Fatal("the fixture holds no case")
	}
	for _, c := range fixture.Cases {
		t.Run(c.ID, func(t *testing.T) {
			if (c.Expect != "accepted" && c.Expect != "refused") || (c.OS != "darwin" && c.OS != "linux") {
				t.Fatalf("expect %q, os %q", c.Expect, c.OS)
			}
			directories := map[string]pathFacts{}
			for _, d := range c.Directories {
				directories[d.Path] = d.facts(t, os.ModeDir)
			}
			links, targets := map[string]pathFacts{}, map[string]string{}
			for _, l := range c.Links {
				links[l.Path], targets[l.Path] = pathFacts{mode: os.ModeSymlink | 0o777, uid: l.UID}, l.Target
			}
			files := map[string]bool{}
			fsys := fileSystem{
				lstat: func(path string) (pathFacts, error) {
					if facts, ok := links[path]; ok {
						return facts, nil
					}
					if facts, ok := directories[path]; ok {
						return facts, nil
					}
					files[path] = true
					return c.File.facts(t, 0), nil
				},
				readlink: func(path string) (string, error) { return targets[path], nil },
			}
			operator := account{euid: c.EffectiveUID, macOS: c.OS == "darwin", hasAccount: func(uid uint32) bool {
				return c.NameService == "unavailable" || slices.Contains(c.Accounts, uid)
			}}
			found, err := operator.examine(fsys, c.Configured, c.ProjectRoot)
			accepted := err == nil && operator.trustsFile(c.File.facts(t, 0))
			if accepted != (c.Expect == "accepted") {
				t.Fatalf("accepted = %v, want %s (%v)", accepted, c.Expect, err)
			}
			if accepted && (len(files) != 1 || !files[found.resolved] || len(found.directories) != len(directories) || len(found.links) != len(links)) {
				t.Fatalf("walked to %q: %d files, %d of %d directories, %d of %d links",
					found.resolved, len(files), len(found.directories), len(directories), len(found.links), len(links))
			}
		})
	}
}

// The walk leaves ".." from where a link led, stops at a loop, and reports the
// links in their physical directories.
func TestWalkFollowsLinksAsTheSystemDoes(t *testing.T) {
	top, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	for _, directory := range []string{"real/bin", "lib", "links"} {
		if err := os.MkdirAll(filepath.Join(top, directory), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	program := filepath.Join(top, "real/program")
	if err := os.WriteFile(program, nil, 0o700); err != nil {
		t.Fatal(err)
	}
	for name, target := range map[string]string{"links/bin": "../real/bin", "links/again": "bin/../program", "links/loop": "loop"} {
		if err := os.Symlink(target, filepath.Join(top, name)); err != nil {
			t.Fatal(err)
		}
	}
	found, err := hostFiles.walk(filepath.Join(top, "links/again"))
	if err != nil || found.resolved != program {
		t.Fatalf("resolved %q: %v", found.resolved, err)
	}
	want := []string{filepath.Join(top, "links/again"), filepath.Join(top, "links/bin")}
	if got := LinksOf(filepath.Join(top, "links/again")); !slices.Equal(got, want) {
		t.Fatalf("links %v, want %v", got, want)
	}
	if _, err := hostFiles.walk(filepath.Join(top, "links/loop")); err == nil {
		t.Fatal("followed a loop")
	}
}
