// Package reviewtest holds the helpers that the tests of workspace-review@v2 share: the paths and loaders of the frozen
// fixtures, a builder of the deterministic repositories of fixtures/diff/repos.json and the validation of a document
// against a frozen schema. Product code does not import it.
package reviewtest

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"

	"github.com/google/jsonschema-go/jsonschema"
	"github.com/projectious-work/aibox/internal/review"
)

// Spec returns the path of a file of docs/specs/workspace-review/v2.
func Spec(rel string) string {
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "..", "docs", "specs", "workspace-review", "v2", rel)
}

// RepoRoot is the root of the repository that holds this package.
func RepoRoot() string {
	_, file, _, _ := runtime.Caller(0)
	return filepath.Join(filepath.Dir(file), "..", "..", "..")
}

// Load reads a JSON file of the specification into v.
func Load(t testing.TB, rel string, v any) {
	t.Helper()
	data, err := os.ReadFile(Spec(rel))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, v); err != nil {
		t.Fatalf("%s: %v", rel, err)
	}
}

// Op is one operation of a repository of fixtures/diff/repos.json.
type Op struct {
	Op     string   `json:"op"`
	Path   string   `json:"path"`
	Text   string   `json:"text"`
	Prefix string   `json:"prefix"`
	Count  int      `json:"count"`
	B64    string   `json:"b64"`
	Mode   string   `json:"mode"`
	Args   []string `json:"args"`
	Check  *bool    `json:"check"`
	Key    string   `json:"key"`
	Value  string   `json:"value"`
}

// RepoSpec is one entry of fixtures/diff/repos.json.
type RepoSpec struct {
	Ops []Op `json:"ops"`
}

// Repos loads fixtures/diff/repos.json.
func Repos(t testing.TB) map[string]RepoSpec {
	t.Helper()
	var f struct {
		Repos map[string]RepoSpec `json:"repos"`
	}
	Load(t, "fixtures/diff/repos.json", &f)
	return f.Repos
}

// GitEnv is the isolated environment of the builder (the one of build_repo of the reference model).
func GitEnv(home string) []string {
	return []string{"PATH=/usr/bin:/bin:/usr/local/bin", "HOME=" + home, "GIT_CONFIG_NOSYSTEM=1", "GIT_CONFIG_GLOBAL=/dev/null", "LC_ALL=C",
		"GIT_AUTHOR_NAME=Fixture", "GIT_AUTHOR_EMAIL=fixture@example.invalid", "GIT_COMMITTER_NAME=Fixture", "GIT_COMMITTER_EMAIL=fixture@example.invalid",
		"GIT_AUTHOR_DATE=2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE=2026-01-01T00:00:00Z"}
}

// Git runs git in dir with the builder environment and returns its combined output.
func Git(t testing.TB, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-C", dir}, args...)...)
	cmd.Env = GitEnv(dir)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v: %v\n%s", args, err, out)
	}
	return string(out)
}

// BuildRepo builds a repository by the ops of the spec in root, replacing the placeholder marker by the given path.
func BuildRepo(t testing.TB, root string, spec RepoSpec, marker string) string {
	t.Helper()
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	run := func(check bool, args ...string) {
		cmd := exec.Command("git", append([]string{"-C", root}, args...)...)
		cmd.Env = GitEnv(root)
		out, err := cmd.CombinedOutput()
		if err != nil && check {
			t.Fatalf("git %v: %v\n%s", args, err, out)
		}
	}
	sub := func(s string) string { return strings.ReplaceAll(s, "<MARKER>", marker) }
	run(true, "init", "-q", "-b", "main")
	write := func(rel string, data []byte) {
		p := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, data, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for _, op := range spec.Ops {
		switch op.Op {
		case "write":
			write(op.Path, []byte(sub(op.Text)))
		case "write_lines":
			var b strings.Builder
			for n := 0; n < op.Count; n++ {
				b.WriteString(op.Prefix + strconv.Itoa(n) + "\n")
			}
			write(op.Path, []byte(b.String()))
		case "write_b64":
			data, err := base64.StdEncoding.DecodeString(op.B64)
			if err != nil {
				t.Fatal(err)
			}
			write(op.Path, data)
		case "chmod":
			mode, _ := strconv.ParseUint(op.Mode, 8, 32)
			if err := os.Chmod(filepath.Join(root, op.Path), os.FileMode(mode)); err != nil {
				t.Fatal(err)
			}
		case "git":
			args := make([]string, len(op.Args))
			for i, a := range op.Args {
				args[i] = sub(a)
			}
			run(op.Check == nil || *op.Check, args...)
		case "config":
			run(true, "config", op.Key, sub(op.Value))
		case "config_add":
			run(true, "config", "--add", op.Key, sub(op.Value))
		default:
			t.Fatalf("unknown op %q", op.Op)
		}
	}
	return root
}

// ValidateSchema validates a document against the schema file of the specification (schemas/NAME).
func ValidateSchema(t testing.TB, schema string, doc any) error {
	t.Helper()
	return ValidateSchemaFile(t, Spec("schemas/"+schema), doc)
}

// ValidateSchemaFile validates a document against a schema file of the repository.
func ValidateSchemaFile(t testing.TB, path string, doc any) error {
	t.Helper()
	schema := filepath.Base(path)
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var s jsonschema.Schema
	if err := json.Unmarshal(data, &s); err != nil {
		t.Fatal(err)
	}
	resolved, err := s.Resolve(nil)
	if err != nil {
		t.Fatalf("%s: %v", schema, err)
	}
	// round-trip through JSON so that the document holds the generic types of the validator
	raw, err := json.Marshal(doc)
	if err != nil {
		t.Fatal(err)
	}
	var generic any
	if err := json.Unmarshal(raw, &generic); err != nil {
		t.Fatal(err)
	}
	return resolved.Validate(generic)
}

// ValidateErrorObject validates an error object against schemas/review-error.schema.json. The schema forbids a URL
// userinfo that is not redacted with a negative lookahead, which the regular expressions of Go do not have; the keyword
// is therefore checked by review.HasURLUserinfo and removed from the schema before the rest is validated.
func ValidateErrorObject(t testing.TB, doc map[string]any) error {
	t.Helper()
	data, err := os.ReadFile(Spec("schemas/review-error.schema.json"))
	if err != nil {
		t.Fatal(err)
	}
	var generic map[string]any
	if err := json.Unmarshal(data, &generic); err != nil {
		t.Fatal(err)
	}
	delete(generic["properties"].(map[string]any)["message"].(map[string]any), "not")
	stripped, _ := json.Marshal(generic)
	tmp := filepath.Join(t.TempDir(), "review-error.schema.json")
	if err := os.WriteFile(tmp, stripped, 0o644); err != nil {
		t.Fatal(err)
	}
	if msg, _ := doc["message"].(string); review.HasURLUserinfo(msg) {
		return errors.New("the message holds a URL userinfo")
	}
	return ValidateSchemaFile(t, tmp, doc)
}
