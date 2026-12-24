package lifecycle

import (
	"errors"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// writtenValues.imageUser (LC-390): the user of the image that the CLI writes.
func TestImageUserOfADockerfileAndAnImage(t *testing.T) {
	base := imageConfig{user: "base", env: []string{"FROMENV=fromenv"}}
	values := composeValues{env: map[string]string{"E": "env"}, files: []dotEnv{
		parseDotEnv([]byte("# c\nF=file\nQ='quoted'\nBAD=\"a\\nb\"\nTWICE=a\n")), parseDotEnv([]byte("TWICE=b\n")),
	}}
	text := func(s string) *string { return &s }
	const unknown = "?"
	for name, c := range map[string]struct {
		file, target, image string
		args                map[string]*string
		want                string
		calls               int
	}{
		"literal":                {file: "FROM x\nUSER node\n", want: "node"},
		"the last of the stage":  {file: "FROM x\nUSER a\nUSER b:c\n", want: "b:c"},
		"from the image":         {file: "FROM x\nRUN true\n", want: "base", calls: 1},
		"scratch":                {file: "FROM scratch\n", want: "root"},
		"a parent stage":         {file: "FROM x AS a\nUSER p\nFROM a\n", want: "p"},
		"the target":             {file: "FROM x AS a\nUSER p\nFROM x AS b\nUSER q\n", target: "a", want: "p"},
		"an unknown target":      {file: "FROM x\n", target: "a", want: unknown},
		"a variable target":      {file: "FROM x AS a\nUSER p\nFROM x\nUSER q\n", target: "${T:-a}", want: "p"},
		"a default":              {file: "FROM x\nARG U=d\nUSER $U\n", want: "d", calls: 1},
		"a build argument":       {file: "FROM x\nARG U=d\nUSER ${U}\n", args: map[string]*string{"U": text("${F}")}, want: "file", calls: 1},
		"an argument unset":      {file: "FROM x\nARG E\nUSER $E\n", args: map[string]*string{"E": nil}, want: "env", calls: 1},
		"a quoted .env value":    {file: "FROM x\nARG U\nUSER $U\n", args: map[string]*string{"U": text("$Q")}, want: "quoted", calls: 1},
		"a .env of another form": {file: "FROM x\nARG U\nUSER $U\n", args: map[string]*string{"U": text("$BAD")}, want: unknown},
		"the .env files differ":  {file: "FROM x\nARG U\nUSER $U\n", args: map[string]*string{"U": text("$TWICE")}, want: unknown},
		"unknown without a word": {file: "FROM x\nUSER $NOPE\n", want: unknown, calls: 1},
		"word for unset":         {file: "FROM scratch\nUSER ${NOPE:-w}\n", want: "w"},
		"ENV":                    {file: "FROM x\nENV A=e B=\"f\"\nENV C g\nARG D=$A$B$C\nUSER $D\n", want: unknown}, // the CLI reads the first pair of an ENV only
		"the image environment":  {file: "FROM x\nUSER $FROMENV\n", want: "fromenv", calls: 1},
		"before the first FROM":  {file: "ARG V=1\nARG U=u$V\nFROM x:$V\nARG U\nUSER $U\n", want: "u1", calls: 1},
		"another expression":     {file: "FROM x\nARG A=1\nUSER ${A#1}\n", want: unknown},
		"continuation":           {file: "FROM x\nUSER a \\\nb\n", want: unknown},
		"continuation elsewhere": {file: "FROM x\nRUN a \\\n  # c\n  USER evil\nENV Z=1 \\\n Y=2\nUSER ok\n", want: "ok"},
		"heredoc":                {file: "FROM x\nUSER ok\nRUN <<EOF\nUSER evil\nEOF\n", want: unknown}, // the CLI reads evil
		"heredoc open":           {file: "FROM x\nRUN <<EOF\nUSER evil\n", want: unknown},
		"escape directive":       {file: "# escape=`\nFROM x\nRUN a `\nUSER evil\nUSER ok\n", want: "ok"},
		"another frontend":       {file: "# syntax=evil/frontend\nFROM x\nUSER ok\n", want: unknown},
		"a later stage":          {file: "FROM b AS a\nFROM x AS b\n", target: "a", want: unknown},
		"its own label":          {file: "FROM nginx AS nginx\n", want: unknown},
		"an additional context":  {file: "FROM ctx\nUSER a\n", want: unknown},
		"an image":               {image: "img:${E}", want: "base", calls: 1},
		"an image of no form":    {image: "${BAD}", want: unknown},
	} {
		p := primaryService{build: c.file != "", args: c.args, file: []byte(c.file), contexts: map[string]bool{"ctx": true}}
		if c.target != "" {
			p.target = &c.target
		}
		if c.image != "" {
			p.image = &c.image
		}
		calls := 0
		got, err := p.imageUser(values, func(string) (imageConfig, error) { calls++; return base, nil })
		if err != nil {
			got = unknown
		}
		if got != c.want || c.calls != calls && c.want != unknown {
			t.Errorf("%s: %q after %d calls, want %q after %d", name, got, calls, c.want, c.calls)
		}
	}
	// the message names the reason, and no name or value
	for why, c := range map[string]struct {
		file, image string
		inline      bool
	}{
		whyExpression:  {file: "FROM x\nARG A=1\nUSER ${A#1}\n"},
		whyUnknownName: {file: "FROM scratch\nUSER $NOPE\n"},
		whyStageLoop:   {file: "FROM nginx AS nginx\n"},
		whyInline:      {file: "FROM x\n", inline: true},
		whyFrontend:    {file: "# syntax=evil/f\nFROM x\n"},
		whyContext:     {file: "FROM ctx\n"},
		whyJoined:      {file: "FROM x\nUSER a \\\nb\n"},
		whyEnvDiffer:   {image: "$TWICE"},
		whyEnvForm:     {image: "$BAD"},
		whyDockerfile:  {file: "RUN true\n"},
		whyNoReference: {image: "-x"},
	} {
		p := primaryService{build: c.file != "", file: []byte(c.file), inline: c.inline, contexts: map[string]bool{"ctx": true}}
		if c.image != "" {
			p.image = &c.image
		}
		_, err := p.imageUser(values, func(string) (imageConfig, error) { return base, nil })
		var unknown undetermined
		if !errors.As(err, &unknown) || string(unknown) != why {
			t.Errorf("%q: %v", why, err)
		}
	}
	broken := composeValues{files: []dotEnv{parseDotEnv([]byte("A=\"open\n"))}}
	if _, why := broken.evaluate("$B"); why != whyEnvBroken {
		t.Error(why)
	}
	failed := errors.New("no")
	for _, p := range []primaryService{{image: text("x")}, {build: true, file: []byte("FROM x\n")}, {build: true, file: []byte("FROM x\nUSER $A\n")}} {
		if _, err := p.imageUser(values, func(string) (imageConfig, error) { return imageConfig{}, failed }); !errors.Is(err, failed) {
			t.Error(err)
		}
	}
}

// LC-390 before build and up: the engine is asked, the image pulled where it
// is absent, and a user of another form refused.
func TestUserOfTheImageIsCheckedBeforeUp(t *testing.T) {
	for name, c := range map[string]struct {
		user           string
		present, pulls bool
		code           string
	}{
		"plain":       {"node", true, true, ""},
		"line break":  {"root\n    privileged: true", true, true, CodeUnsupportedDefinition},
		"pulled":      {"node", false, true, ""},
		"not pulled":  {"node", false, false, CodeChildFailed},
		"pulled, bad": {"a b", false, true, CodeUnsupportedDefinition},
	} {
		f := newSvc(t, "compose")
		f.define(ConfigRelPath, `{"dockerComposeFile":"compose.yaml","service":"app","workspaceFolder":"/w","features":{"./f":{}}}`)
		f.define(".devcontainer/compose.yaml", "services:\n  app:\n    image: img:${T:-1}\n    volumes: ['..:/w:ro']\n")
		f.define(".devcontainer/f/devcontainer-feature.json", `{"id":"f"}`)
		f.define(".devcontainer/devcontainer-lock.json", `{"features":{}}`)
		present, user := c.present, c.user
		inner := f.box.hook
		f.box.hook = func(a []string) (string, string, int, bool) {
			switch {
			case len(a) == 4 && a[1] == "image" && a[2] == "inspect" && a[3] == "img:1":
				if !present {
					return "[]", "Error: No such image", 1, true
				}
				out := mustJSON([]any{map[string]any{"Id": "sha256:" + strings.Repeat("a", 64), "Config": map[string]any{"User": user}}})
				return out, "", 0, true
			case len(a) == 3 && a[1] == "pull":
				if !c.pulls {
					return "", "denied", 1, true
				}
				present = true
				return "", "", 0, true
			}
			if inner != nil {
				return inner(a)
			}
			return "", "", 0, false
		}
		res := f.approved(contract.BuildEnvironment)
		if string(res.Outcome) == "succeeded" != (c.code == "") || c.code != "" && (res.Error == nil || res.Error.Code != c.code) {
			t.Error(name, mustJSON(res))
		}
		if f.called("docker pull img:1") == c.present || f.called("devcontainer build") != (c.code == "") {
			t.Error(name, f.calls())
		}
	}
}

// A variable has a value only where every place that defines it gives the same
// one, and a stage sees an ARG of the preamble only where it declares the name.
func TestImageUserNeedsOneValueOfAVariable(t *testing.T) {
	image := imageConfig{user: "imguser", env: []string{"E=envuser"}}
	arg := func(value string) map[string]*string { return map[string]*string{"USERNAME": &value} }
	for _, c := range []struct {
		file string
		args map[string]*string
		want string
	}{
		{"ARG E=global\nFROM x\nUSER $E\n", nil, ""},
		{"ARG U=global\nFROM x\nUSER $U\n", nil, ""},
		{"ARG E=global\nFROM x\nARG E\nUSER $E\n", nil, ""},
		{"FROM x\nARG E=other\nUSER $E\n", nil, ""},
		{"FROM x\nENV U=one\nARG U=two\nUSER $U\n", nil, ""},
		{"FROM x\nARG U=one\nENV U=two\nUSER $U\n", nil, ""},
		{"ARG U=a\nFROM x\nARG U=b\nUSER $U\n", nil, ""},
		{"FROM x\nARG TARGETARCH=dev\nUSER $TARGETARCH\n", nil, ""},
		{"FROM x\nENV U=one\nUSER $U\n", nil, "one"},
		{"FROM x\nARG E=envuser\nUSER $E\n", nil, "envuser"},
		{"FROM x\nUSER $E\n", nil, "envuser"},
		{"ARG USERNAME=vscode\nFROM x\nARG USERNAME\nUSER $USERNAME\n", nil, "vscode"},
		{"ARG USERNAME=vscode\nFROM x\nARG USERNAME\nUSER $USERNAME\n", arg("dev"), "dev"},
		{"FROM x\nARG USERNAME=vscode\nUSER $USERNAME\n", nil, "vscode"},
		{"FROM x\nARG USERNAME=vscode\nUSER $USERNAME\n", arg("dev"), "dev"},
		{"ARG USERNAME=vscode\nFROM x AS a\nARG USERNAME\nFROM a\nUSER ${USERNAME}\n", nil, ""},
		{"FROM x\nENV USERNAME=a\nUSER $USERNAME\n", arg("dev"), "a"},
		{"FROM x AS a\nARG U=one\nFROM a\nUSER $U\n", nil, ""},
		{"FROM x AS a\nENV U=one\nFROM a\nUSER $U\n", nil, "one"},
		{"FROM x\nENV U=a U=b\nUSER $U\n", nil, ""},
		{"FROM x\nUSER ${N:-word}\n", nil, "word"},
		{"FROM x\nENV A=x\nENV A=x B=$A\nUSER $B\n", nil, ""},
		{"FROM x\nENV A=x B=$A\nUSER $B\n", nil, ""},
		{"FROM x\nENV B=imguser\nENV A=imguser B=$A\nUSER $B\n", nil, ""},
		{"FROM x\nENV B=imguser\nENV A=imguser\nENV B=$A\nUSER $B\n", nil, "imguser"},
		{"FROM x AS a\nARG U=imguser\nFROM a\nARG U\nUSER $U\n", nil, ""},
		{"FROM x AS a\nARG U=imguser\nFROM a\nARG U=imguser\nUSER $U\n", nil, "imguser"},
		{"FROM x\nENV A=\nUSER $A\n", nil, ""},
		{"FROM x\nUSER u${N:+word}\n", nil, ""},
		{"FROM x\nUSER ${TARGETARCH:-app}\n", nil, ""},
		{"FROM x AS a\nONBUILD USER root\nFROM a\nUSER u\n", nil, ""},
		{"FROM x\nONBUILD USER root\nUSER u\n", nil, "u"},
	} {
		p := primaryService{build: true, file: []byte(c.file), args: c.args}
		got, err := p.imageUser(composeValues{}, func(string) (imageConfig, error) { return image, nil })
		if (err != nil) != (c.want == "") || got != c.want {
			t.Errorf("%q: %q %v", c.file, got, err)
		}
	}
}

// A base image whose triggers set ENV or USER gives no certain user.
func TestImageUserOfAnImageWithTriggers(t *testing.T) {
	for trigger, ok := range map[string]bool{"RUN true": true, "user root": false, "ENV U=x": false, "ARG U": false} {
		p := primaryService{build: true, file: []byte("FROM x\nRUN true\n")}
		_, err := p.imageUser(composeValues{}, func(string) (imageConfig, error) {
			return imageConfig{user: "u", onBuild: []string{trigger}}, nil
		})
		if (err == nil) != ok {
			t.Error(trigger, err)
		}
	}
}

// The refusal of an empty USER says what it means.
func TestImageUserEmptyIsNamed(t *testing.T) {
	p := primaryService{build: true, file: []byte("FROM x\nARG U=\nUSER $U\n")}
	_, err := p.imageUser(composeValues{}, func(string) (imageConfig, error) { return imageConfig{user: "app"}, nil })
	if err == nil || !strings.Contains(err.Error(), "an empty USER means root") || strings.Contains(err.Error(), "heredoc") ||
		!strings.Contains(err.Error(), "(line 3)") {
		t.Fatal(err)
	}
}
