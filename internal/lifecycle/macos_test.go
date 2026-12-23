package lifecycle

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/project"
)

// asMacOS runs the path rules of macOS over a file system that finds a name
// below base whatever its case.
func asMacOS(t *testing.T, base string) {
	t.Helper()
	host := project.Host
	t.Cleanup(func() { project.Host = host })
	insensitive := func(path string) (os.FileInfo, error) {
		rest, below := strings.CutPrefix(path, base+"/")
		if !below {
			return os.Stat(path)
		}
		at := base
		for _, name := range strings.Split(rest, "/") {
			names, err := host.Names(at)
			if err != nil {
				return nil, err
			}
			for _, candidate := range names {
				if strings.EqualFold(candidate, name) {
					name = candidate
					break
				}
			}
			at = filepath.Join(at, name)
		}
		return os.Stat(at)
	}
	project.Host = project.FileSystem{MacOS: true, Stat: insensitive, Names: host.Names}
}

func TestMacOSComparesOneSpellingOfAPath(t *testing.T) {
	base := resolvedPath(t.TempDir())
	for _, dir := range []string{"Work/Proj", "Policy"} {
		if err := os.MkdirAll(filepath.Join(base, dir), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	other := filepath.Join(base, "policy")
	protected := Protected{Dirs: []string{filepath.Join(base, "Policy")}}
	if protected.meets(other) {
		t.Fatal("another case is another folder here")
	}
	asMacOS(t, base)
	for _, source := range []string{other, other + "/new", filepath.Join(base, "POLICY")} {
		if !protected.meets(source) {
			t.Error("a protected folder is reached as", source)
		}
	}
	if got := project.OnDiskSpelling(filepath.Join(base, "work", "PROJ", "Absent")); got != filepath.Join(base, "Work", "Proj", "Absent") {
		t.Error(got)
	}
	for given, want := range map[string]string{
		"/private/etc": "/etc", "/private/var/run": "/var/run", "/private/tmp/x": "/tmp/x", "/private/other": "/private/other",
		"/System/Volumes/Data/Users/a": "/Users/a",
	} {
		if got := project.ComparablePath(given); got != want {
			t.Error(given, got)
		}
	}
}

// /etc is a link to /private/etc on macOS: the second name of a broad folder
// is refused like the first.
func TestMacOSRefusesTheSecondNameOfABroadFolder(t *testing.T) {
	refused := func() bool {
		root := t.TempDir()
		if err := os.MkdirAll(filepath.Join(root, ".devcontainer"), 0o755); err != nil {
			t.Fatal(err)
		}
		configuration := `{"image":"x","mounts":["type=bind,source=/private/etc,target=/x"]}`
		if err := os.WriteFile(filepath.Join(root, ConfigRelPath), []byte(configuration), 0o644); err != nil {
			t.Fatal(err)
		}
		def, err := LoadDefinition(root, nil)
		if err != nil {
			t.Fatal(err)
		}
		_, err = def.Gate(Protected{})
		var r *refusal
		return errors.As(err, &r) && r.code == CodeSensitiveRefused
	}
	if refused() {
		t.Fatal("/private/etc is another folder here")
	}
	asMacOS(t, t.TempDir())
	if !refused() {
		t.Error("/private/etc was not refused")
	}
}
