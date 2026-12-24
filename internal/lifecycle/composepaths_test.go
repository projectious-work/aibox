package lifecycle

import (
	"os"
	"path/filepath"
	"slices"
	"testing"
)

// composeProject writes the files below a root and analyzes the named Compose
// files of .devcontainer for the service app.
func composeProject(t *testing.T, content map[string]string, files ...string) (string, *Compose, *sources, *refusal) {
	t.Helper()
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	for name, text := range content {
		path := filepath.Join(root, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	found := &sources{home: "/home/someone"}
	c, refused := loadCompose(root, filepath.Join(root, ".devcontainer"), files, "app", nil, newInputs(root), found)
	return root, c, found, refused
}

// LC-379 (review finding 2): every file of dockerComposeFile resolves its
// paths against the folder of the first one; an extended file against its own.
func TestPathsOfLaterFilesResolveAgainstTheFirstFolder(t *testing.T) {
	root, c, found, refused := composeProject(t, map[string]string{
		".devcontainer/a.yml": "services:\n  app:\n    image: x\n",
		".devcontainer/s1/b.yml": `services:
  app:
    volumes: ["../v:/v"]
    env_file: ["../e.env"]
    build: {context: ../ctx}
  other:
    extends: {file: base/c.yml, service: base}
`,
		".devcontainer/base/c.yml": "services:\n  base:\n    image: x\n    volumes: [\"./w:/w\"]\n    env_file: [f.env]\n",
		"e.env":                    "A=1\n",
		"ctx/Dockerfile":           "FROM x\n",
		".devcontainer/base/f.env": "B=1\n",
	}, "a.yml", "s1/b.yml")
	if refused != nil {
		t.Fatal(refused)
	}
	for _, want := range []string{"e.env", ".devcontainer/base/f.env"} {
		if !slices.Contains(c.EnvFiles, want) {
			t.Error("env files:", c.EnvFiles)
		}
	}
	if !slices.Contains(c.InputFiles, "ctx/Dockerfile") {
		t.Error("input files:", c.InputFiles)
	}
	var paths []string
	for _, source := range found.list {
		if path, ok := source.lexical(""); ok {
			paths = append(paths, path)
		}
	}
	for _, want := range []string{"v", ".devcontainer/base/w", "ctx"} {
		if !slices.Contains(paths, filepath.Join(root, want)) {
			t.Error("sources lack", want, paths)
		}
	}
}

// LC-380 (review finding 3): a short volume that Compose splits otherwise is
// refused.
func TestShortVolumesThatComposeReadsOtherwiseAreRefused(t *testing.T) {
	analyze := func(service string) *refusal {
		_, _, _, refused := composeProject(t, map[string]string{
			".devcontainer/a.yml": "services:\n  app:\n    image: x\n    " + service + "\nvolumes:\n  c: {}\n  cc: {}\n  data: {}\n",
		}, "a.yml")
		return refused
	}
	for _, volume := range []string{"c:x/../../../../pol:/x", "c:/x", "data:c:ro", "é:/x", "./d:/d:ro:z", "./a::/x", ":/x", "./a:/x:"} {
		if refused := analyze(`volumes: ["` + volume + `"]`); refused == nil || refused.code != CodeUnsupportedDefinition {
			t.Errorf("%s: %v", volume, refused)
		}
	}
	for _, volume := range []string{"cc:/x", "./d:/d:ro", "/d", "data:/c"} {
		if refused := analyze(`volumes: ["` + volume + `"]`); refused != nil {
			t.Errorf("%s: %v", volume, refused)
		}
	}
}

// Compose expands ~ in every path, and the last of ro and rw counts.
func TestHomePathsAndAccessAreReadAsComposeDoes(t *testing.T) {
	for _, service := range []string{`env_file: ["~/e"]`, `build: ~/ctx`, `extends: {file: ~/b.yml, service: x}`,
		`build: {context: ., additional_contexts: {a: ~/x}}`} {
		if _, _, _, refused := composeProject(t, map[string]string{
			".devcontainer/a.yml":      "services:\n  app:\n    image: x\n    " + service + "\n",
			".devcontainer/Dockerfile": "FROM x\n",
			".devcontainer/~/e":        "A=1\n",
		}, "a.yml"); refused == nil {
			t.Error(service, "read as a path below the Compose folder")
		}
	}
	_, c, _, refused := composeProject(t, map[string]string{
		".devcontainer/a.yml": "services:\n  app:\n    image: x\n    volumes: [\"..:/w:ro,rw\"]\n",
	}, "a.yml")
	if refused != nil || len(c.Entries) == 0 || c.Entries[0].Access != "read_write" {
		t.Error(refused, c.Entries)
	}
}

// LC-387 (review finding 7): no value of the definition reaches a child as an
// option.
func TestValuesThatBecomeArgumentsAreNames(t *testing.T) {
	const compose = "services:\n  app:\n    image: x\n  db:\n    image: x\n"
	for name, c := range map[string]struct {
		members string
		ok      bool
	}{
		"declared":          {`"service":"app","runServices":["db","app"]`, true},
		"null":              {`"service":"app","runServices":null`, true},
		"option":            {`"service":"app","runServices":["--remove-orphans"]`, false},
		"undeclared":        {`"service":"app","runServices":["web"]`, false},
		"not a name":        {`"service":"app","runServices":[1]`, false},
		"not a list":        {`"service":"app","runServices":"db"`, false},
		"image option":      {`"service":"app","image":"--privileged"`, false},
		"service as option": {`"service":"-d"`, false},
	} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, `{"dockerComposeFile":"c.yml",`+c.members+`}`)
		f.define(".devcontainer/c.yml", compose+"  -d:\n    image: x\n")
		if name != "service as option" {
			f.define(".devcontainer/c.yml", compose)
		}
		_, err := f.load()
		refused, _ := err.(*refusal)
		if c.ok != (err == nil) || !c.ok && (refused == nil || refused.code != CodeUnsupportedDefinition) {
			t.Errorf("%s: %v", name, err)
		}
	}
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"-x"}`)
	if _, err := f.load(); err == nil {
		t.Error("an image that starts with - was accepted")
	}
}

func TestAReportedImageNameThatIsAnOptionIsNotPassedOn(t *testing.T) {
	out := decodeDevcontainer(`{"outcome":"success","imageName":["ok","--help"]}`)
	if out.Outcome != "" || len(out.ImageNames) != 0 {
		t.Fatal(out)
	}
}

// Review finding 9: a relative or ~ device is resolved before it is compared
// with the protected paths.
func TestRelativeVolumeDeviceIsResolved(t *testing.T) {
	for device, want := range map[string]string{"../../pol": "pol", "~/x": "/home/someone/x", "sub": ".devcontainer/sub"} {
		root, _, found, refused := composeProject(t, map[string]string{
			".devcontainer/a.yml":   "services:\n  app:\n    image: x\n    volumes: [\"data:/v\"]\n",
			".devcontainer/s/b.yml": "volumes:\n  data:\n    driver: local\n    driver_opts: {o: bind, type: none, device: \"" + device + "\"}\n",
		}, "a.yml", "s/b.yml")
		if !filepath.IsAbs(want) {
			want = filepath.Join(root, want)
			if device == "../../pol" {
				want = filepath.Join(filepath.Dir(root), "pol")
			}
		}
		if refused != nil || !slices.Contains(found.devices, want) {
			t.Error(device, refused, found.devices)
		}
	}
}

// v4 review M2: Compose resolves a device only for driver local with o bind.
func TestRelativeDeviceThatComposeDoesNotResolveIsRefused(t *testing.T) {
	for name, c := range map[string]struct {
		volume, override string
		ok               bool
	}{
		"local bind":       {`{driver: local, driver_opts: {o: bind, device: sub}}`, "", true},
		"absolute":         {`{driver_opts: {o: rbind, device: /srv}}`, "", true},
		"no driver":        {`{driver_opts: {o: bind, device: etc}}`, "", false},
		"other options":    {`{driver: local, driver_opts: {o: "bind,ro", device: etc}}`, "", false},
		"home":             {`{driver_opts: {o: rbind, device: ~/x}}`, "", false},
		"override of o":    {`{driver: local, driver_opts: {o: bind, device: sub}}`, `{driver_opts: {o: "bind,ro"}}`, false},
		"across two files": {`{driver_opts: {device: sub}}`, `{driver: local, driver_opts: {o: bind}}`, true},
	} {
		files := map[string]string{
			".devcontainer/a.yml": "services:\n  app:\n    image: x\n    volumes: [\"data:/v\"]\nvolumes:\n  data: " + c.volume + "\n",
			".devcontainer/b.yml": "services: {}\n",
		}
		if c.override != "" {
			files[".devcontainer/b.yml"] = "volumes:\n  data: " + c.override + "\n"
		}
		_, _, _, refused := composeProject(t, files, "a.yml", "b.yml")
		if c.ok != (refused == nil) || !c.ok && refused.code != CodeUnsupportedDefinition {
			t.Error(name, refused)
		}
	}
	d := &Definition{sub: substitution{env: map[string]string{}}}
	d.found.mountString("type=volume,source=v,target=/v,volume-opt=o=bind,volume-opt=device=srv/pol", "/w")
	if d.found.refused == nil || d.found.refused.code != CodeUnsupportedDefinition {
		t.Error("a relative device of a mount string:", d.found.refused)
	}
}
