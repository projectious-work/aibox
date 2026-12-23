package lifecycle

import (
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"
)

type recordedAnswer struct {
	Name       string            `json:"name"`
	Dockerfile string            `json:"dockerfile"`
	Args       map[string]string `json:"args"`
	Target     *string           `json:"target"`
	Images     map[string]struct {
		User string   `json:"user"`
		Env  []string `json:"env"`
	} `json:"images"`
	Exit     int     `json:"exit"`
	User     *string `json:"user"`
	Base     *string `json:"base"`
	Features *bool   `json:"features"` // absent for a case with a Feature
}

// recorded are the answers of the pinned CLI that testdata/cli-image-user/record.py wrote.
func recorded(t *testing.T) []recordedAnswer {
	t.Helper()
	raw, err := os.ReadFile("testdata/cli-image-user/answers.json")
	if err != nil {
		t.Fatal(err)
	}
	var file struct {
		CLI   string           `json:"cli"`
		Cases []recordedAnswer `json:"cases"`
	}
	if err := json.Unmarshal(raw, &file); err != nil {
		t.Fatal(err)
	}
	if file.CLI != "@devcontainers/cli "+DevcontainerVersion || len(file.Cases) == 0 {
		t.Fatalf("recorded with %q, %d cases; record again with the pinned CLI", file.CLI, len(file.Cases))
	}
	return file.Cases
}

func (c recordedAnswer) service() (*primaryService, func(string) (imageConfig, error)) {
	p := &primaryService{build: true, dockerfile: "Dockerfile", file: []byte(c.Dockerfile), target: c.Target, args: map[string]*string{}}
	for name, value := range c.Args {
		p.args[name] = &value
	}
	return p, func(reference string) (imageConfig, error) {
		image, ok := c.Images[reference]
		if !ok {
			return imageConfig{}, errors.New("no such image " + reference)
		}
		return imageConfig{user: image.User, env: image.Env}, nil
	}
}

// The port of the CLI's reading answers as the CLI did, wherever the CLI
// answered and the port does not say that it cannot tell.
func TestImageUserReadingOfTheCLI(t *testing.T) {
	for _, c := range recorded(t) {
		// without a Feature the CLI writes no image user
		if c.Exit != 0 || c.Features != nil || unreadable([]byte(c.Dockerfile)) != "" {
			continue
		}
		p, inspect := c.service()
		reading, _ := parseCLI(p.file)
		reading.arg = func(name string) (string, bool, string) {
			value, given := c.Args[name]
			return value, given, ""
		}
		target := ""
		if c.Target != nil {
			target = *c.Target
		}
		got, err := reading.user(target, inspect)
		var unknown undetermined
		if errors.As(err, &unknown) {
			continue
		}
		if err != nil || c.User == nil || got != *c.User {
			t.Errorf("%s: the port reads %q, %v; the CLI wrote %v", c.Name, got, err, deref(c.User))
		}
	}
}

func deref(s *string) string {
	if s == nil {
		return "<none>"
	}
	return *s
}

// LC-390: a user is taken only where the CLI writes the same one, so that no
// value that the CLI takes from a heredoc, a continuation or another place
// reaches the file that it generates.
func TestImageUserIsTheOneThatTheCLIWrites(t *testing.T) {
	ordinary := map[string]bool{}
	for _, name := range strings.Fields(`plain lower-case indented crlf numbers no-user platform comment
		image-env parent-stage-env parent-stage-user two-stages arg-as-image arg-default
		arg-given global-arg-given env-over-arg env-space-form env-quoted default-operator default-operator-set
		alternate-operator target-first syntax python-heredoc-earlier-stage`) {
		ordinary[name] = true
	}
	for _, c := range recorded(t) {
		if c.Features != nil {
			continue // the CLI writes no image user
		}
		p, inspect := c.service()
		user, err := p.imageUser(composeValues{}, inspect)
		taken := err == nil && formUser.MatchString(user)
		if taken {
			if user == "" {
				user = "root"
			}
			if c.Exit == 0 && (c.User == nil || *c.User != user) {
				t.Errorf("%s: takes %q, the CLI wrote %q", c.Name, user, deref(c.User))
			}
		}
		if ordinary[c.Name] {
			delete(ordinary, c.Name)
			if !taken || c.Exit != 0 {
				t.Errorf("%s: an ordinary Dockerfile: user %q, %v, exit of the CLI %d", c.Name, user, err, c.Exit)
			}
		}
		// a user or a FROM that only one of the two readings sees
		if taken && (strings.Contains(c.Name, "heredoc-user") || strings.HasSuffix(c.Name, "-from") ||
			strings.Contains(c.Name, "from-")) {
			t.Errorf("%s: taken %q", c.Name, user)
		}
		if strings.HasPrefix(c.Name, "hidden-") {
			if taken || c.User == nil || !strings.Contains(*c.User, "\n") {
				t.Errorf("%s: taken %v; the CLI wrote %q", c.Name, taken, deref(c.User))
			}
		}
	}
	if len(ordinary) > 0 {
		t.Errorf("not recorded: %v", ordinary)
	}
}

// The fixture of writtenValues.imageUser: what the CLI wrote, and the decision.
func TestImageUserFixture(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/environment-lifecycle/v5/fixtures/cli-generated/image-user.json")
	if err != nil {
		t.Fatal(err)
	}
	var file struct {
		Cases []struct {
			ID string `json:"id"`
			recordedAnswer
			Written *string `json:"writtenUser"`
			Expect  string  `json:"expect"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(raw, &file); err != nil {
		t.Fatal(err)
	}
	if len(file.Cases) == 0 {
		t.Fatal("the fixture holds no case")
	}
	for _, c := range file.Cases {
		t.Run(c.ID, func(t *testing.T) {
			p, inspect := c.service()
			user, err := p.imageUser(composeValues{}, inspect)
			taken := err == nil && formUser.MatchString(user)
			if taken != (c.Expect == "accepted") {
				t.Fatalf("user %q, %v, want %s", user, err, c.Expect)
			}
			if user == "" {
				user = "root"
			}
			if taken && (c.Written == nil || user != *c.Written) {
				t.Fatalf("takes %q, the CLI wrote %q", user, deref(c.Written))
			}
		})
	}
}

// A refusal for a character or by the reading of the CLI names its line.
func TestImageUserRefusalNamesTheLine(t *testing.T) {
	config := func(string) (imageConfig, error) { return imageConfig{user: "img", env: []string{"X=x"}}, nil }
	for file, line := range map[string]string{
		"FROM base\nUSER app\n# x\rUSER $X\n":                  "(line 3)",
		"FROM base\nUSER app\nRUN <<EOF\nUSER $X\nEOF\n":       "(line 4)",
		"FROM base\nENV node=a\nUSER node\nUSER $node\n":       "(line 4)",
		"FROM base\n\nUSER ${TARGETARCH:-app}\n":               "(line 3)",
		"FROM base\n\nARG toString=app\nUSER $toString\n":      "(line 4)",
		"FROM base\nUSER app\n\nRUN <<EOF\nFROM other\nEOF\n":  "(line 5)",
		"FROM base AS a\nUSER app\nFROM base AS __proto__\n\n": "(line 3)",
	} {
		p := &primaryService{build: true, file: []byte(file)}
		if _, err := p.imageUser(composeValues{}, config); err == nil || !strings.Contains(err.Error(), line) {
			t.Errorf("%q: %v, want %s", file, err, line)
		}
	}
}

// LC-389: where aibox accepts the stage of a recorded case, what the CLI wrote
// for it has the permitted form; every case here has its twin without Features.
func TestImageUserStageNameOfTheCLI(t *testing.T) {
	refused := map[string]bool{}
	for _, c := range recorded(t) {
		p, _ := c.service()
		why := p.baseStage(composeValues{}, p.file)
		refused[c.Name] = why != ""
		if why == "" && c.Base != nil && !formTarget.MatchString(*c.Base) {
			t.Errorf("%s: accepted, the CLI writes %q", c.Name, *c.Base)
		}
	}
	for name, want := range map[string]bool{"plain": false, "stage-name": false, "stage-name-next-line": true,
		"stage-name-brace": true, "stage-name-not-ascii": true, "stage-name-in-heredoc": true,
		"heredoc-from": true, "heredoc-from-labelled": true} {
		for _, name := range []string{name, name + "-without-features"} {
			if got, ok := refused[name]; !ok || got != want {
				t.Errorf("%s: recorded %v, refused %v, want %v", name, ok, got, want)
			}
		}
	}
}
