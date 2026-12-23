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

// Compose expands ~ in every path.
func TestHomePathsAreReadAsComposeDoes(t *testing.T) {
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
}
