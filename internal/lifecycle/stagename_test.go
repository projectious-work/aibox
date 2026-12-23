package lifecycle

import "testing"

// LC-389: the name of the base stage, the version line, the image and the
// paths of the mounts are written unquoted into the Compose files of the CLI.
// Every definition is decided with and without Features.
func TestPermittedStageName(t *testing.T) {
	const build = "services:\n  app:\n    build: {context: .}\n"
	const nel = "FROM x AS dev\u0085privileged:true\n"
	for name, c := range map[string]struct {
		compose, dockerfile string
		ok                  bool
	}{
		"no stage name":            {build, "FROM x\n", true},
		"stage name":               {build, "FROM x AS dev-1.a_B\n", true},
		"next line in the name":    {build, nel, false},
		"next line, earlier stage": {build, nel + "FROM x AS dev\n", false}, // the character rule
		"brace":                    {build, "FROM x AS dev{x}\n", false},
		"not ASCII":                {build, "FROM x AS d\u00e9v\n", false},
		"FROM in a heredoc":        {build, "FROM x\nRUN <<EOF\nFROM y AS z\nEOF\n", false},
		"line separator":           {build, "FROM x AS dev\nRUN a\u2028b\n", false},
		"inline":                   {"services:\n  app:\n    build: {context: ., dockerfile_inline: \"FROM x\"}\n", "FROM x\n", false},
		"no build":                 {"services:\n  app:\n    image: x\n", nel, true},
		"image, next line":         {"services:\n  app:\n    image: \"x\u0085y\"\n", "FROM x\n", false},
		"image, absent variable":   {"services:\n  app:\n    image: \"x${NOPE}\"\n", "FROM x\n", true},
		"version comment":          {"x-a: \"\nversion: 1 # a b \u00e9\n\"\n" + build, "FROM x\n", true},
		"version comment, next":    {"x-a: \"\nversion: 1 # a\u0085b: c\n\"\n" + build, "FROM x\n", false},
		"version behind a space":   {"x-a: \"\n\u00a0version: a b\n\"\n" + build, "FROM x\n", false},
	} {
		for _, features := range []string{``, `,"features":{"./f":{}}`} {
			f := newSvc(t, "minimal")
			f.define(ConfigRelPath, `{"dockerComposeFile":"a.yml","service":"app"`+features+`}`)
			f.define(".devcontainer/f/devcontainer-feature.json", `{"id":"f"}`)
			f.define(".devcontainer/a.yml", c.compose)
			f.define(".devcontainer/Dockerfile", c.dockerfile)
			definition, err := LoadDefinition(f.root, nil)
			if err == nil {
				_, err = definition.Gate(Protected{})
			}
			if c.ok != (err == nil) {
				t.Errorf("%s %s: %v", name, features, err)
			}
		}
	}
}

func TestPermittedComposeMountPaths(t *testing.T) {
	for path, ok := range map[string]bool{
		"/w/a b/(1)!": true, "/w/d\u00e9v \u2013 \u2019s": true,
		"/w/a\u0085b": false, "/w/a*b|c": false, "/w/a`b": false, "/w/a ": false, "/w/a\ue000": false,
	} {
		members := map[string]any{"mounts": []any{map[string]any{"type": "bind", "source": "/s", "target": path}}}
		if (permittedForms(members, true) == nil) != ok {
			t.Errorf("%q", path)
		}
	}
}
