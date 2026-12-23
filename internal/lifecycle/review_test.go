package lifecycle

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// The findings of the independent review of V1-21, one group of cases each.

// define writes a file of the project.
func (f *svcFixture) define(name, content string) {
	f.t.Helper()
	path := filepath.Join(f.root, filepath.FromSlash(name))
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
		f.t.Fatal(err)
	}
}

// approved runs a request with --yes and the current digest.
func (f *svcFixture) approved(op contract.Operation, mutate ...func(*Request)) *contract.Result {
	f.t.Helper()
	digest := f.digest()
	f.box.reset()
	return f.run(op, func(r *Request) {
		r.Yes, r.ExpectedInputDigest = true, digest
		for _, m := range mutate {
			m(r)
		}
	})
}

// called reports whether a call held the text.
func (f *svcFixture) called(text string) bool {
	for _, c := range f.calls() {
		if strings.Contains(c, text) {
			return true
		}
	}
	return false
}

// reads makes the fake CLI answer read-configuration with this configuration.
func (f *svcFixture) reads(configuration map[string]any) {
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 1 && a[1] == "read-configuration" {
			data, _ := json.Marshal(map[string]any{"configuration": configuration, "mergedConfiguration": map[string]any{},
				"workspace": map[string]any{"workspaceFolder": "/workspaces/project"}})
			return string(data), "", 0, true
		}
		return inner(a)
	}
}

// Finding 1, the second line: what the CLI reads has to be what was classified.
func TestConfigurationThatTheCLIReadsOtherwiseIsRefused(t *testing.T) {
	const image = "registry.example/base@sha256:0000000000000000000000000000000000000000000000000000000000000000"
	declared := `{"image":"` + image + `","mounts":["type=volume,source=c,target=/c"],"initializeCommand":"echo ${localWorkspaceFolderBasename}"}`
	same := func() map[string]any {
		return map[string]any{"image": image, "mounts": []any{"type=volume,source=c,target=/c"}, "initializeCommand": "echo project"}
	}
	for name, change := range map[string]any{
		"initializeCommand": "touch HOOK-RAN", "runArgs": []any{"--privileged"}, "mounts": nil,
		"features": map[string]any{"./f": map[string]any{}}, "runServices": []any{"db"}, "dockerComposeFile": "other.yaml",
		"workspaceMount": "type=bind,source=/,target=/w", "": nil,
	} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, declared)
		configuration := same()
		if name != "" {
			configuration[name] = change
		}
		f.reads(configuration)
		res := f.approved(contract.StartEnvironment)
		if name == "" {
			wantOutcome(t, res, contract.Succeeded, "")
			continue
		}
		if res.Error == nil || res.Error.Code != CodeSensitiveRefused || f.called("devcontainer up") {
			t.Errorf("%s: %s", name, mustJSON(res))
		}
	}
}

// Finding 1: a hook behind a carriage return in a line comment.
func TestTextAfterACarriageReturnInACommentIsRefused(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, "{\"image\":\"x\" // note\r, \"initializeCommand\":\"touch HOOK-RAN\"\n}")
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Failed, CodeInvalidInput)
	if f.called("devcontainer") || !strings.Contains(res.Error.Message, "differently") {
		t.Fatal(mustJSON(res))
	}
}
