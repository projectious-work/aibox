package migrate

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const privateCanary = "PRIVATE-CANARY-7c1d"

// planWith computes the plan of c01-minimal with extra settings and files; link holds hard links (new name → old name).
func planWith(t *testing.T, settings string, files, link map[string]string) *Plan {
	t.Helper()
	e := newEnv(t, "c01-minimal")
	v0 := filepath.Join(e.root, "aibox.toml")
	old, err := os.ReadFile(v0)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(v0, append(old, []byte("\n"+settings)...), 0o644); err != nil {
		t.Fatal(err)
	}
	for rel, text := range files {
		p := filepath.Join(e.root, rel)
		os.MkdirAll(filepath.Dir(p), 0o755)
		if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for name, target := range link {
		p := filepath.Join(e.root, name)
		os.MkdirAll(filepath.Dir(p), 0o755)
		if err := os.Link(filepath.Join(e.root, target), p); err != nil {
			t.Fatal(err)
		}
	}
	p, perr, err := e.svc.computePlan(e.root, "")
	if err != nil || perr != nil {
		t.Fatalf("plan: %v %v", err, perr)
	}
	return p
}

// MG-060, MG-062 (verification F1): a versioned setting that names a private file, under any spelling or by another
// name of the same file, is reported and never read: neither the content nor its digest reaches the plan.
func TestASettingThatNamesAPrivateFileIsNotRead(t *testing.T) {
	content := "ENV CANARY=" + privateCanary + "\n"
	sum := sha256.Sum256([]byte(content))
	digest := hex.EncodeToString(sum[:])
	dockerfile := func(p string) string { return "[container.paths]\ndockerfile_local = \"" + p + "\"\n" }
	cases := []struct {
		name, settings string
		files, link    map[string]string
	}{
		{"local env", dockerfile(".aibox-local.env"), map[string]string{".aibox-local.env": content}, nil},
		{"local settings", dockerfile(".aibox-local.toml"), map[string]string{".aibox-local.toml": "# " + content}, nil},
		{"uncleaned", dockerfile("./.aibox-local.env"), map[string]string{".aibox-local.env": content}, nil},
		{"other case", dockerfile(".AIBOX-Local.env"), map[string]string{".AIBOX-Local.env": content}, nil},
		{"home", dockerfile(".aibox-home/notes"), map[string]string{".aibox-home/notes": content}, nil},
		{"home other case", dockerfile(".Aibox-Home/notes"), map[string]string{".Aibox-Home/notes": content}, nil},
		{"root home", dockerfile(".root/notes"), map[string]string{".root/notes": content}, nil},
		{"configured env file", "[container.paths]\nlocal_env = \"me.env\"\ndockerfile_local = \"./Me.env\"\n", map[string]string{"Me.env": content}, nil},
		{"hard link to the env file", dockerfile("layers"), map[string]string{".aibox-local.env": content}, map[string]string{"layers": ".aibox-local.env"}},
		{"hard link into the home", dockerfile("layers"), map[string]string{".aibox-home/a/b": content}, map[string]string{"layers": ".aibox-home/a/b"}},
		{"env file of a snapshot", dockerfile("secrets/my.env"), map[string]string{"secrets/my.env": content,
			".aibox-env/work/aibox.toml": "[container.paths]\nlocal_env = \"./secrets/My.env\"\n"}, nil},
		{"default path is a hard link", "", map[string]string{".aibox-local.env": content}, map[string]string{".devcontainer/Dockerfile.local": ".aibox-local.env"}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			p := planWith(t, c.settings, c.files, c.link)
			all := Pretty(p.Doc)
			for _, text := range p.Texts {
				all += text
			}
			if strings.Contains(all, privateCanary) {
				t.Error("private content is in the plan")
			}
			if strings.Contains(all, digest) {
				t.Error("the digest of a private file is in the plan")
			}
			reported := false
			for _, f := range p.Findings {
				reported = reported || f.Code == "input_not_read" && f.Path == "container.paths.dockerfile_local"
			}
			if !reported {
				t.Errorf("no input_not_read finding: %+v", p.Findings)
			}
		})
	}
}

// A file with a second name is not read, wherever that name is: it cannot be proven harmless.
func TestAHardLinkedLayerFileIsNotRead(t *testing.T) {
	p := planWith(t, "[container.paths]\ndockerfile_local = \"layers\"\n",
		map[string]string{"shared/layers": "RUN echo " + privateCanary + "\n"}, map[string]string{"layers": "shared/layers"})
	if strings.Contains(p.Texts[".devcontainer/Dockerfile"], privateCanary) {
		t.Error("the hard-linked file was read")
	}
	reason := ""
	for _, f := range p.Findings {
		if f.Code == "input_not_read" {
			reason = f.Message
		}
	}
	if !strings.Contains(reason, "hard link") {
		t.Errorf("the finding does not give the reason: %q", reason)
	}
}

// A configured path that names a private file is reported, also where the migration would read nothing of it.
func TestAPrivateFileThatASettingNamesIsReported(t *testing.T) {
	for _, key := range []string{"docker_compose_override", "dockerfile", "devcontainer_json"} {
		p := planWith(t, "[container.paths]\n"+key+" = \".aibox-local.env\"\n", map[string]string{".aibox-local.env": "A=1\n"}, nil)
		reported := false
		for _, f := range p.Findings {
			reported = reported || f.Code == "input_not_read" && f.Path == "container.paths."+key
		}
		if !reported {
			t.Errorf("%s: %+v", key, p.Findings)
		}
	}
}

// The other settings that name a path are not read at all: nothing of a private file reaches the plan through them.
func TestNoOtherSettingCopiesAPrivateFile(t *testing.T) {
	content := "CANARY=" + privateCanary + "\n"
	sum := sha256.Sum256([]byte(content))
	for _, settings := range []string{
		"[container.paths]\ndocker_compose_override = \".aibox-local.env\"\n",
		"[container.paths]\ndockerfile = \".aibox-local.env\"\ndevcontainer_json = \".aibox-local.env\"\n",
		"[container.paths]\nlocal_env = \".aibox-home/env\"\n",
		"[container]\nname = \"a\"\npost_create_command = \".aibox-local.env\"\n",
	} {
		p := planWith(t, settings, map[string]string{".aibox-local.env": content, ".aibox-home/env": content}, nil)
		all := Pretty(p.Doc)
		for _, text := range p.Texts {
			all += text
		}
		if strings.Contains(all, privateCanary) || strings.Contains(all, hex.EncodeToString(sum[:])) {
			t.Errorf("a private file reaches the plan with %q", settings)
		}
	}
}
