package lifecycle

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// LC-389: no key and no value of the resolved Compose definition holds a
// character that Compose or the Dev Container CLI can take for a line end;
// every attack has a harmless twin.
func TestComposeLineCharacters(t *testing.T) {
	const app = "services:\n  app:\n    build:\n      context: .\n      target: dev\n"
	const dockerfile = "FROM x AS dev\nUSER one\nFROM x AS other\nUSER two\n"
	label := func(value string) string { return app + "      labels:\n        a: \"" + value + "\"\n" }
	other := func(body string) map[string]string { return map[string]string{"a.yml": app + body} }
	one := func(name, value string) map[string]string {
		return map[string]string{"a.yml": app, name: value}
	}
	cases := map[string]struct {
		attack, twin map[string]string
	}{
		"label ends in U+2028": {map[string]string{"a.yml": label(`x\ny\u2028`)}, map[string]string{"a.yml": label(`x\ny\n`)}},
		"label ends in U+2029": {map[string]string{"a.yml": label(`x\ny\u2029`)}, map[string]string{"a.yml": label(`x\ty`)}},
		"CR":                   {map[string]string{"a.yml": label(`x\r`)}, map[string]string{"a.yml": app}},
		"next line":            {map[string]string{"a.yml": label(`x\N`)}, map[string]string{"a.yml": label("x\u00a0")}},
		"C1":                   {map[string]string{"a.yml": label(`x\x9f`)}, map[string]string{"a.yml": label("é")}},
		"DEL":                  {map[string]string{"a.yml": label(`x\x7f`)}, map[string]string{"a.yml": label("~")}},
		"byte order mark":      {map[string]string{"a.yml": label(`x\uFEFF`)}, map[string]string{"a.yml": "\ufeff" + app}},
		"environment":          {other("    environment:\n      A: \"x\\ny\\L\"\n"), other("    environment:\n      A: \"x\\ny\"\n")},
		"command":              {other("    command: [a, \"x\\ny\\P\"]\n"), other("    command: [a, \"x\\ny\"]\n")},
		"key":                  {other("    labels:\n      \"a\\L\": b\n"), other("    labels:\n      \"a\": b\n")},
		"extension":            {map[string]string{"a.yml": "x-a: \"\\L\"\n" + app}, map[string]string{"a.yml": "x-a: \"\\n\"\n" + app}},
		"another service":      {map[string]string{"a.yml": app + "  b:\n    image: y\n    working_dir: \"/a\\L\"\n"}, map[string]string{"a.yml": app + "  b:\n    image: y\n"}},
		".env":                 {one(".env", "A=x\u2028\n"), one(".env", "\ufeffA=x\r\n")},
		".env escape":          {one(".env", "A=\"x\\0342\\0200\\0250\"\n"), one(".env", "A=\"x\\n\"\n")},
		".env CR":              {one(".env", "A=x\ry\n"), one(".env", "A=x\\ry\n")},
		"env_file":             {map[string]string{"a.yml": app + "    env_file: e\n", "e": "A=x\u2029\n"}, map[string]string{"a.yml": app + "    env_file: e\n", "e": "A=x\n"}},
		"binary":               {map[string]string{"a.yml": label("") + "        b: !!binary 4oCo\n"}, map[string]string{"a.yml": label("") + "        b: eA==\n"}},
		"label_file":           {other("    label_file: e\n"), map[string]string{"a.yml": app}},
	}
	for name, c := range cases {
		for _, features := range []string{``, `,"features":{"./f":{}}`} {
			for i, files := range []map[string]string{c.attack, c.twin} {
				f := newSvc(t, "minimal")
				f.define(ConfigRelPath, `{"dockerComposeFile":"a.yml","service":"app"`+features+`}`)
				f.define(".devcontainer/f/devcontainer-feature.json", `{"id":"f"}`)
				f.define(".devcontainer/Dockerfile", dockerfile)
				for file, content := range files {
					f.define(".devcontainer/"+file, content)
				}
				definition, err := LoadDefinition(f.root, nil)
				if err == nil {
					_, err = definition.Gate(Protected{})
				}
				if (i == 0) != (err != nil) {
					t.Errorf("%s %d %s: %v", name, i, features, err)
				}
			}
		}
	}
}

// A refusal says what the character is and where it stands, never a value.
func TestComposeCharacterIsNamed(t *testing.T) {
	const app = "services:\n  app:\n    image: x\n"
	for name, c := range map[string]struct {
		files map[string]string
		want  string
	}{
		"colour": {map[string]string{"a.yml": app + "    environment:\n      PS1: \"secretword\\e[0m\"\n"},
			"the control character U+001B in .devcontainer/a.yml, key services.app.environment.PS1"},
		"line end": {map[string]string{"a.yml": app + "    working_dir: \"/secretword\\L\"\n"},
			"the line end U+2028 in .devcontainer/a.yml, key services.app.working_dir"},
		"escape":       {map[string]string{"a.yml": app, ".env": "A=\"secretword\nB=x\"\nC=\"y\\0z\"\n"}, "escape \\0, which Compose can turn into such a character in a file with a double quote, in .env, key C"},
		"quoted lines": {map[string]string{"a.yml": app, ".env": "A=\"x\nsecretword=\\b\"\n"}, "in .env, key A;"},
		"form feed":    {map[string]string{"a.yml": app, ".env": "D=secretword\f\n"}, "the line end U+000C in .env, key D"},
	} {
		files := map[string]string{}
		for file, content := range c.files {
			files[".devcontainer/"+file] = content
		}
		_, compose, _, refused := composeProject(t, files, "a.yml")
		if refused != nil || compose.unwritable == nil {
			t.Fatal(name, refused)
		}
		if got := compose.unwritable.Error(); !strings.Contains(got, c.want) || strings.Contains(got, "secretword") {
			t.Error(name, got)
		}
	}
}

// The message names the expression that is not read, never its word.
func TestComposeImageExpressionIsNamed(t *testing.T) {
	for _, operator := range []string{":?", ":+"} {
		files := map[string]string{".devcontainer/a.yml": "services:\n  app:\n    image: \"${IMAGE" + operator + "secretword}\"\n"}
		_, compose, _, refused := composeProject(t, files, "a.yml")
		if refused != nil || compose.unwritable == nil {
			t.Fatal(operator, refused)
		}
		message := compose.unwritable.Error()
		if !strings.Contains(message, "${IMAGE"+operator+"…}") || strings.Contains(message, "secretword") {
			t.Error(message)
		}
	}
}

func TestComposeUserExpressionIsNamed(t *testing.T) {
	for _, operator := range []string{":?", ":+"} {
		files := map[string]string{".devcontainer/a.yml": "services:\n  app:\n    image: x\n    user: \"${IMAGE" + operator + "secretword}\"\n"}
		_, compose, _, refused := composeProject(t, files, "a.yml")
		if refused != nil || compose.unwritable == nil {
			t.Fatal(operator, refused)
		}
		message := compose.unwritable.Error()
		if !strings.Contains(message, "${IMAGE"+operator+"…}") || strings.Contains(message, "secretword") {
			t.Error(message)
		}
	}
}

// The passed variables and the paths of the project are printed by Compose too.
func TestComposeLineCharactersOfVariablesAndPaths(t *testing.T) {
	for _, c := range []struct {
		folder, home string
		ok           bool
	}{{"p", "/h", true}, {"p", "/h\u2028", false}, {"p\u2029", "/h", false}} {
		top, err := filepath.EvalSymlinks(t.TempDir())
		if err != nil {
			t.Fatal(err)
		}
		root := filepath.Join(top, c.folder)
		if err := os.MkdirAll(filepath.Join(root, ".devcontainer"), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, ".devcontainer/a.yml"), []byte("services:\n  app:\n    image: x\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		found := &sources{home: c.home, env: map[string]string{"HOME": c.home}}
		compose, refused := loadCompose(root, filepath.Join(root, ".devcontainer"), []string{"a.yml"}, "app", nil, newInputs(root), found)
		if refused != nil {
			t.Fatal(refused)
		}
		if c.ok != (compose.unwritable == nil) {
			t.Errorf("%q %q: %v", c.folder, c.home, compose.unwritable)
		}
	}
}

// writtenValues.dateLike: the CLI reads such a string as a date.
func TestComposeDateLikeValues(t *testing.T) {
	const from = "FROM registry.example/base@sha256:0000000000000000000000000000000000000000000000000000000000000000 AS "
	for _, c := range []struct {
		service, stage string
		ok             bool
	}{
		{"    image: base\n    user: \"2001-12-14\"\n", "a", false},
		{"    image: base\n    user: \"u2001-12-14\"\n", "a", true},
		{"    image: base\n    user: ${U:-2001-1-4}\n", "a", false},
		{"    image: base\n    user: ${UID:-1000}:${GID}\n", "a", true},
		{"    image: 2001-12-14\n", "a", false},
		{"    image: base:2001-12-14\n", "a", true},
		{"    build: {context: .., dockerfile: .devcontainer/Dockerfile, target: 2200-33-32}\n", "2200-33-32", false},
		{"    build: {context: .., dockerfile: .devcontainer/Dockerfile, target: s2200-33-32}\n", "s2200-33-32", true},
	} {
		root, err := filepath.EvalSymlinks(t.TempDir())
		if err != nil {
			t.Fatal(err)
		}
		for name, content := range map[string]string{
			".devcontainer/compose.yaml": "services:\n  app:\n" + c.service,
			".devcontainer/Dockerfile":   from + c.stage + "\n",
		} {
			path := filepath.Join(root, name)
			if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		compose, refused := loadCompose(root, filepath.Join(root, ".devcontainer"), []string{"compose.yaml"}, "app", nil,
			newInputs(root), &sources{env: map[string]string{}})
		if refused != nil {
			t.Fatal(c.service, refused)
		}
		if got := compose.unwritable == nil; got != c.ok {
			t.Errorf("%q: %v", c.service, compose.unwritable)
		}
	}
}
