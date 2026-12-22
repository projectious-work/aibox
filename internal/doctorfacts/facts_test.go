package doctorfacts

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/project"
)

// doctor@v3 testSeams inContainer: "create <root>/.dockerenv". Nothing else (not /run/.containerenv, not cgroup
// names) makes a container.
func TestInContainerIsTheDockerenvFileAlone(t *testing.T) {
	root := t.TempDir()
	if (&Facts{Root: root}).InContainer() {
		t.Fatal("an empty root is not a container")
	}
	if err := os.MkdirAll(filepath.Join(root, "run"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "run", ".containerenv"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if (&Facts{Root: root}).InContainer() {
		t.Fatal("/run/.containerenv is outside the contract of doctor@v3")
	}
	if err := os.WriteFile(filepath.Join(root, ".dockerenv"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if !(&Facts{Root: root}).InContainer() {
		t.Fatal(".dockerenv present but not a container")
	}
}

func write(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}
}

// DR-077, F15: a missing file or a missing oom_kill line is not 0; it is unread.
func TestCgroupMetricsThatCannotBeReadAreUnread(t *testing.T) {
	root := t.TempDir()
	cgroup := filepath.Join(root, "sys/fs/cgroup")
	write(t, filepath.Join(cgroup, "memory.current"), "1048576000\n")
	write(t, filepath.Join(cgroup, "pids.current"), "12\n")
	write(t, filepath.Join(cgroup, "memory.events"), "low 0\nhigh 0\nmax 0\n")
	got, ok := (&Facts{Root: root}).Cgroup()
	if !ok || got.MemoryMiB != 1000 || got.Processes != 12 || got.OOMKills != doctor.Unread {
		t.Fatalf("%+v %v", got, ok)
	}
	write(t, filepath.Join(cgroup, "memory.events"), "oom 3\noom_kill 7\n")
	if got, _ := (&Facts{Root: root}).Cgroup(); got.OOMKills != 7 {
		t.Fatalf("%+v", got)
	}
	write(t, filepath.Join(cgroup, "memory.events"), "oom_kill lots\n")
	if got, _ := (&Facts{Root: root}).Cgroup(); got.OOMKills != doctor.Unread {
		t.Fatalf("%+v", got)
	}
	if err := os.Remove(filepath.Join(cgroup, "memory.events")); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(cgroup, "pids.current")); err != nil {
		t.Fatal(err)
	}
	got, _ = (&Facts{Root: root}).Cgroup()
	if got.OOMKills != doctor.Unread || got.Processes != doctor.Unread || got.MemoryMiB != 1000 {
		t.Fatalf("%+v", got)
	}
}

// F8 (doctor@v3 ownContainer): only the project that is the workspace of this container, by the folder of the
// definition or /workspaces/<basename>.
func TestOwnContainer(t *testing.T) {
	root := t.TempDir()
	project := filepath.Join(t.TempDir(), "myproject")
	other := filepath.Join(t.TempDir(), "elsewhere")
	for _, d := range []string{project, other} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	canonical := func(p string) string { r, _ := filepath.EvalSymlinks(p); return r }
	facts := &Facts{Root: root, ProjectRoot: canonical(project)}
	if facts.OwnContainer(nil) {
		t.Fatal("no workspace folder exists")
	}
	if err := os.MkdirAll(filepath.Join(root, "workspaces"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(project, filepath.Join(root, "workspaces", "myproject")); err != nil {
		t.Fatal(err)
	}
	if !facts.OwnContainer([]byte(`{}`)) {
		t.Fatal("the link /workspaces/<basename> names the project")
	}
	if (&Facts{Root: root, ProjectRoot: canonical(other)}).OwnContainer(nil) {
		t.Fatal("another project is not the workspace of this container")
	}
	if err := os.Symlink(other, filepath.Join(root, "workspaces", "elsewhere")); err != nil {
		t.Fatal(err)
	}
	// a workspaceFolder of the definition wins over the basename
	if !(&Facts{Root: root, ProjectRoot: canonical(other)}).OwnContainer([]byte(`{"workspaceFolder": "/workspaces/elsewhere"}`)) {
		t.Fatal("the workspaceFolder of the definition names the project")
	}
	if facts.OwnContainer([]byte(`{"workspaceFolder": "/workspaces/elsewhere"}`)) {
		t.Fatal("the workspaceFolder names another project")
	}
	// a relative workspaceFolder is ignored
	if !facts.OwnContainer([]byte(`{"workspaceFolder": "relative"}`)) {
		t.Fatal("a relative workspaceFolder is not a folder of the container")
	}
	if (&Facts{Root: root}).OwnContainer(nil) {
		t.Fatal("no project root")
	}
}

// m41 (DR-052): the digest of a project whose definition cannot be read is the digest of the empty manifest of
// its root, and the digest of a readable one is the digest of the manifest of its definition.
func TestDigestOfAProjectWithoutADefinition(t *testing.T) {
	root := t.TempDir()
	root, _ = filepath.EvalSymlinks(root)
	encoded, _ := json.Marshal(struct {
		Version     string   `json:"version"`
		ProjectRoot string   `json:"projectRoot"`
		Files       []string `json:"files"`
	}{"aibox.input-manifest/v1", root, []string{}})
	sum := sha256.Sum256(encoded)
	if got, want := Digest(root), "sha256:"+hex.EncodeToString(sum[:]); got != want {
		t.Fatalf("%s, want %s", got, want)
	}
	write(t, filepath.Join(root, ".devcontainer", "devcontainer.json"), `{"image":"x"}`)
	_, want, err := project.HashInputManifest(root, []string{doctor.DefaultConfig}, "", "")
	if err != nil || Digest(root) != want || !strings.HasPrefix(want, "sha256:") {
		t.Fatalf("%s %s %v", Digest(root), want, err)
	}
}
