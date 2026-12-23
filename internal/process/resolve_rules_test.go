//go:build linux || darwin

package process

import (
	"encoding/json"
	"errors"
	"os"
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
			deepest := c.Directories[len(c.Directories)-1].Path
			looked := 0
			operator := account{euid: c.EffectiveUID, macOS: c.OS == "darwin"}
			err := operator.examineAncestors(deepest+"/program", func(path string) (pathFacts, error) {
				facts, ok := directories[path]
				if !ok {
					return pathFacts{}, errors.New("not in the case: " + path)
				}
				looked++
				return facts, nil
			})
			accepted := err == nil && operator.trustsFile(c.File.facts(t, 0))
			if accepted != (c.Expect == "accepted") {
				t.Fatalf("accepted = %v, want %s (%v)", accepted, c.Expect, err)
			}
			if err == nil && looked != len(directories) {
				t.Fatalf("examined %d of %d directories", looked, len(directories))
			}
		})
	}
}

// A link that takes the place of a directory of the resolved path is refused,
// whatever it points to.
func TestExecutableAncestorsRefuseALink(t *testing.T) {
	operator := account{euid: 501, macOS: true}
	err := operator.examineAncestors("/opt/bin/docker", func(path string) (pathFacts, error) {
		if path == "/opt/bin" {
			return pathFacts{mode: os.ModeSymlink | 0o755, uid: 501, gid: adminGroup}, nil
		}
		return pathFacts{mode: os.ModeDir | 0o755}, nil
	})
	if err == nil {
		t.Fatal("accepted a link in the resolved path")
	}
}
