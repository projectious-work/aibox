package lifecycle

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

const specFixtures = "../../docs/specs/environment-lifecycle/v4/fixtures/definitions"

type expectedCase struct {
	Name   string `json:"name"`
	Source string `json:"source"`
	// Environment is what the row runs with; <hostDir>/credential is a file.
	Environment map[string]string `json:"environment"`
	Status      struct {
		Classification []string `json:"classification"`
		HostHooks      []string `json:"hostHooks"`
		ComposeBased   bool     `json:"composeBased"`
		Outcome        string   `json:"outcome"`
		Code           string   `json:"code"`
	} `json:"status"`
	Build struct {
		Code *string `json:"code"`
	} `json:"build"`
}

func copyTree(t *testing.T, from, to string) {
	t.Helper()
	err := filepath.Walk(from, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(from, path)
		target := filepath.Join(to, rel)
		if info.IsDir() {
			return os.MkdirAll(target, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(target, data, 0o644)
	})
	if err != nil {
		t.Fatal(err)
	}
}

// outcome runs the definition through the load and the gates of a build.
func outcome(root string, environ []string) (def *Definition, code string) {
	def, err := LoadDefinitionEnv(root, nil, environ)
	if err != nil {
		var r *refusal
		if errors.As(err, &r) {
			return nil, r.code
		}
		return nil, "internal_error"
	}
	gate, err := def.Gate(Protected{})
	if err != nil {
		var r *refusal
		errors.As(err, &r)
		return def, r.code
	}
	if def.HasFeatures && !def.HasLockfile {
		return def, "lockfile_missing"
	}
	if gate.NeedsApproval {
		return def, "not_authorized"
	}
	return def, ""
}

// The refusal of a value names the variables that are not passed on, and no
// value (LC-389).
func TestRefusalNamesTheVariableThatIsNotPassedOn(t *testing.T) {
	environ := ChildEnvironment("/usr/bin/docker", "/h", []string{"SECRET_FILE=/srv/secret-value"}, false)
	for name, c := range map[string]struct{ members, want string }{
		"mounts":           {`"mounts":["type=bind,source=${localEnv:SECRET_FILE},target=/x"]`, "the variable SECRET_FILE, which is not passed on"},
		"runArgs":          {`"runArgs":["--mount","type=bind,source=${env:SECRET_FILE},target=/x"]`, "the variable SECRET_FILE, which is"},
		"two":              {`"mounts":["type=bind,source=${localEnv:B}${localEnv:A},target=/x"]`, "the variables A, B, which are"},
		"with a default":   {`"containerUser":"${localEnv:WHO:a b}"`, "the variable WHO, which is"},
		"a passed one":     {`"mounts":["type=bind,source=${localEnv:HOME}/a b:c,target=/x"]`, ""},
		"not in the value": {`"remoteUser":"a b","remoteEnv":{"A":"${localEnv:OTHER}"}`, ""},
	} {
		root := t.TempDir()
		if err := os.MkdirAll(filepath.Join(root, ".devcontainer"), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, ConfigRelPath), []byte(`{"image":"x",`+c.members+`}`), 0o644); err != nil {
			t.Fatal(err)
		}
		def, err := LoadDefinitionEnv(root, nil, environ)
		if err != nil {
			t.Fatal(name, err)
		}
		refused := def.permitted()
		if refused == nil {
			t.Fatal(name, "not refused")
		}
		message := refused.message
		if strings.Contains(message, "secret-value") || c.want != "" && !strings.Contains(message, c.want) ||
			c.want == "" && strings.Contains(message, "variable") {
			t.Errorf("%s: %s", name, message)
		}
	}
}

func TestDefinitionFixtures(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join(specFixtures, "expected.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []expectedCase
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		if !strings.HasPrefix(c.Source, "fixtures/definitions/") {
			continue
		}
		t.Run(c.Name, func(t *testing.T) {
			root := t.TempDir()
			copyTree(t, filepath.Join(specFixtures, strings.TrimPrefix(c.Source, "fixtures/definitions/")), root)
			hostDir := t.TempDir()
			if err := os.WriteFile(filepath.Join(hostDir, "credential"), []byte("synthetic\n"), 0o600); err != nil {
				t.Fatal(err)
			}
			// the child environment, as the product builds it (LC-018)
			home, environ := "/h", []string{}
			for name, value := range c.Environment {
				value = strings.ReplaceAll(value, "<hostDir>", hostDir)
				if name == "HOME" {
					home = value
				}
				environ = append(environ, name+"="+value)
			}
			environ = ChildEnvironment("/usr/bin/docker", home, environ, false)
			def, code := outcome(root, environ)
			wantCode, wantClass, wantHooks := "", c.Status.Classification, c.Status.HostHooks
			if c.Build.Code != nil {
				wantCode = *c.Build.Code
			}
			if code != wantCode {
				t.Fatalf("code %q, want %q", code, wantCode)
			}
			if def == nil {
				// refused while loading: status answers refused with the same code (F-N3)
				if c.Status.Outcome != "refused" || c.Status.Code != wantCode {
					t.Fatalf("status %q %q for a refused load %q", c.Status.Outcome, c.Status.Code, wantCode)
				}
				return
			}
			// the golden order is the order of the classification (service, kind, target)
			got := def.ClassificationStrings()
			if !reflect.DeepEqual(got, wantClass) && !(len(got) == 0 && len(wantClass) == 0) {
				t.Fatalf("classification %v, want %v", got, wantClass)
			}
			if hooks := def.HostHooks; !(len(hooks) == 0 && len(wantHooks) == 0) && !reflect.DeepEqual(hooks, wantHooks) {
				t.Fatalf("host hooks %v, want %v", hooks, wantHooks)
			}
			if (def.Compose != nil) != c.Status.ComposeBased {
				t.Fatalf("composeBased %v", def.Compose != nil)
			}
		})
	}
}
