package lifecycle

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/project"
)

// LC-072: the root is found by file identity, not by its spelling.
func TestLinkBelowTheRootUnderAnotherSpelling(t *testing.T) {
	top := resolvedPath(t.TempDir())
	root := filepath.Join(top, "Proj")
	for _, dir := range []string{root + "/real", top + "/outside"} {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	for link, target := range map[string]string{root + "/data": top + "/outside", top + "/alias": root} {
		if err := os.Symlink(target, link); err != nil {
			t.Fatal(err)
		}
	}
	for _, source := range []string{top + "/alias/data", top + "/alias/data/x", top + "/alias/absent"} {
		if checkBelowRoot(root, root, source) == nil {
			t.Error("accepted", source)
		}
	}
	for _, source := range []string{top + "/alias", top + "/alias/real", top + "/outside", root + "/real"} {
		if r := checkBelowRoot(root, root, source); r != nil {
			t.Error(source, r)
		}
	}
}

// LC-080: the policy file and allowedRoots are compared by identity on macOS.
func TestMacOSPolicyComparesByIdentity(t *testing.T) {
	top := resolvedPath(t.TempDir())
	for _, dir := range []string{"Proj/sub", "alias"} {
		if err := os.MkdirAll(filepath.Join(top, dir), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(top, "alias/policy.json"), nil, 0o600); err != nil {
		t.Fatal(err)
	}
	host := project.Host
	t.Cleanup(func() { project.Host = host })
	project.Host.MacOS = true
	// alias is another name of Proj, as /System/Volumes/Data/... is one
	project.Host.Stat = func(path string) (os.FileInfo, error) {
		return os.Stat(strings.Replace(path, top+"/alias", top+"/Proj", 1))
	}
	policy := &Policy{Path: top + "/alias/policy.json", AllowedRoots: []string{top + "/alias"}}
	if policy.CheckOutsideProject(top+"/Proj") == nil {
		t.Error("a policy inside the project was accepted")
	}
	if !policy.RootAllowed(top + "/Proj/sub") {
		t.Error("the allowed root was not found under its other name")
	}
}

// A file that can hold a secret gets no digest also below /private/tmp.
func TestMacOSSecretBelowPrivateTmp(t *testing.T) {
	dir := resolvedPath(t.TempDir())
	if err := os.WriteFile(filepath.Join(dir, "plainname"), []byte("s"), 0o600); err != nil {
		t.Fatal(err)
	}
	host := project.Host
	t.Cleanup(func() { project.Host = host })
	in := newInputs(dir)
	if _, err := in.sum("plainname"); err != nil {
		t.Fatal(err)
	}
	project.Host.MacOS = true
	const root = "/private/tmp/no-such-project"
	f := &flow{root: root, def: &Definition{InputFiles: []string{"plainname"}, in: in, sub: substitution{env: map[string]string{}},
		found: sources{list: []hostSource{{path: root + "/plainname", build: true}}}}}
	// read once, then kept
	in.canonical = dir
	if got := f.inputFiles(); len(got) != 1 || got[0].SHA256 != nil {
		t.Fatalf("%+v", got)
	}
}

// The refusal of a mount that no approval can pass names its source.
func TestRefusedMountNamesItsSource(t *testing.T) {
	d := &Definition{sub: substitution{env: map[string]string{}}, found: sources{list: []hostSource{{path: "/srv/protected", target: "/p"}}}}
	refusal := d.checkProtected(Protected{Dirs: []string{"/srv/protected"}})
	if refusal == nil || !strings.Contains(refusal.message, "/srv/protected") {
		t.Fatal(refusal)
	}
}

// TR-010: the lockfile is read where the form in which paths are compared
// names no file, as below a folder of synthetic.conf.
func TestMacOSAmbiguousLockfileIsRead(t *testing.T) {
	root := resolvedPath(t.TempDir())
	config := filepath.Join(root, ".devcontainer")
	if err := os.Mkdir(config, 0o755); err != nil {
		t.Fatal(err)
	}
	for name, content := range map[string]string{"devcontainer.json": `{"image":"x"}`, "devcontainer-lock.json": "\ufeff{}"} {
		if err := os.WriteFile(filepath.Join(config, name), []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	host := project.Host
	t.Cleanup(func() { project.Host = host })
	const other = "Devcontainer-lock.json"
	project.Host.MacOS = true
	project.Host.Names = func(directory string) ([]string, error) {
		if directory == config {
			return []string{"devcontainer.json", other}, nil
		}
		return host.Names(directory)
	}
	project.Host.Stat = func(path string) (os.FileInfo, error) {
		return os.Stat(strings.Replace(path, other, "devcontainer-lock.json", 1))
	}
	if _, err := LoadDefinition(root, nil); err == nil || !strings.Contains(err.Error(), "devcontainer-lock.json") {
		t.Fatal(err)
	}
}
