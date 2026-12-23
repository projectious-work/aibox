package lifecycle

import (
	"encoding/json"
	"io/fs"
	"os"
	"slices"
	"testing"

	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/project"
)

type identified struct {
	os.FileInfo
	id string
}

// LC-391, every case of the fixture, from injected identities.
func TestMacOSMountFixture(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/environment-lifecycle/v5/fixtures/protected/macos-mounts.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		RefusedAlways, Protected, ProtectedDirectories []string
		Identity                                       map[string]string
		Cases                                          []struct {
			ID, Source, Expect string
			Absent             []string
		}
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	if len(fixture.Cases) == 0 {
		t.Fatal("the fixture holds no case")
	}
	host := project.Host
	t.Cleanup(func() { project.Host = host })
	for _, c := range fixture.Cases {
		project.Host = project.FileSystem{MacOS: true,
			Stat: func(path string) (os.FileInfo, error) {
				id, ok := fixture.Identity[path]
				if !ok || slices.Contains(c.Absent, path) {
					return nil, fs.ErrNotExist
				}
				return identified{id: id}, nil
			},
			Names:    func(string) ([]string, error) { return nil, fs.ErrPermission },
			SameFile: func(a, b os.FileInfo) bool { return a.(identified).id == b.(identified).id },
		}
		protected := Protected{Files: fixture.Protected, Dirs: fixture.ProtectedDirectories}
		_, broad := refusedMount(resolvedPath(c.Source), "/x")
		if refused := broad || protected.meets(c.Source); refused != (c.Expect == "refused") {
			t.Errorf("%s: refused %v (broad %v), want %s", c.ID, refused, broad, c.Expect)
		}
	}
	// an absent name in another Unicode normalization
	project.Host.Stat = func(path string) (os.FileInfo, error) {
		if path == "/Users" {
			return identified{id: "1"}, nil
		}
		return nil, fs.ErrNotExist
	}
	if !project.Same("/Users/Jos\u00e9", "/Users/jose\u0301") || project.Same("/Users/Jos\u00e9", "/Users/jose") {
		t.Error("absent names are compared without regard to normalization only")
	}
}

// OPC-087, every mount source of the fixture.
func TestExecutableMountFixture(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operation-core/v2/fixtures/executable-ancestors.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Mounts []struct {
			ID, Source, Expect string
			Links              []string
		}
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	if len(fixture.Mounts) == 0 {
		t.Fatal("the fixture holds no case")
	}
	for _, c := range fixture.Mounts {
		if got := (Protected{Links: c.Links}).meets(c.Source); got != (c.Expect == "refused") {
			t.Error(c.ID, got)
		}
	}
}

// LC-011 and OPC-098: a launcher script is started by its interpreter.
func TestLauncherScriptIsStartedByItsInterpreter(t *testing.T) {
	rt := &Runtime{Tools: Tools{Devcontainer: "/t/devcontainer.js", Runtime: "/usr/bin/docker", Root: "/w",
		Script: &process.Script{Path: "/opt/node/bin/node", Arg0: "/usr/local/bin/node", Word: "-e"}}}
	req := rt.request(rt.Tools.Devcontainer, []string{"--version"})
	if req.Executable != "/opt/node/bin/node" || req.Argument0 != "/usr/local/bin/node" ||
		!slices.Equal(req.Arguments, []string{"-e", "/t/devcontainer.js", "--version"}) {
		t.Fatalf("%+v", req)
	}
	if req := rt.request(rt.Tools.Runtime, []string{"info"}); req.Executable != "/usr/bin/docker" || req.Argument0 != "" || len(req.Arguments) != 1 {
		t.Fatalf("%+v", req)
	}
}
