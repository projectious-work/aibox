package lifecycle

import (
	"encoding/json"
	"os"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/jsonc"
)

// withConfiguration adds to an answer of a fake read-configuration what the
// pinned CLI reports as configuration, where the fake states none: the file
// that it was given, its variables substituted.
func withConfiguration(argv []string, stdout string) string {
	var answer map[string]any
	if json.Unmarshal([]byte(stdout), &answer) != nil || answer == nil {
		return stdout
	}
	if _, ok := answer["configuration"]; ok {
		return stdout
	}
	flags := map[string]string{}
	for i := 0; i+1 < len(argv); i++ {
		if strings.HasPrefix(argv[i], "--") {
			flags[argv[i]] = argv[i+1]
		}
	}
	path := flags["--config"]
	if override := flags["--override-config"]; override != "" {
		path = override
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return stdout
	}
	var configuration map[string]any
	if jsonc.Unmarshal(data, &configuration) != nil {
		return stdout
	}
	folder, _ := asMap(answer["workspace"])["workspaceFolder"].(string)
	sub := substitution{env: map[string]string{"HOME": "/h"}, root: flags["--workspace-folder"], container: folder}
	answer["configuration"] = sub.value(configuration)
	out, _ := json.Marshal(answer)
	return string(out)
}

// LC-361 and LC-382: every delegated up compares what the CLI reads, also the
// start of an existing container.
func TestTheStartOfAnExistingContainerIsCompared(t *testing.T) {
	for name, answer := range map[string]string{
		"differs":          `{"configuration":{"image":"x","runArgs":["--privileged"]},"workspace":{"workspaceFolder":"/w"}}`,
		"no configuration": `{"configuration":null,"workspace":{"workspaceFolder":"/w"}}`,
		"same":             `{"configuration":{"image":"x","runArgs":[]},"workspace":{"workspaceFolder":"/w"}}`,
	} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, `{"image":"x"}`)
		f.addContainer(cid("c1"), "exited")
		inner := f.box.hook
		f.box.hook = func(a []string) (string, string, int, bool) {
			if len(a) > 1 && a[1] == "read-configuration" {
				return answer, "", 0, true
			}
			return inner(a)
		}
		res := f.approved(contract.StartEnvironment)
		for _, call := range f.calls() {
			if strings.Contains(call, "read-configuration") && (strings.Contains(call, "--include-merged-configuration") || strings.Contains(call, "--override-config")) {
				t.Error(name, call)
			}
		}
		switch name {
		case "differs":
			wantOutcome(t, res, contract.Refused, CodeSensitiveRefused)
		case "no configuration":
			wantOutcome(t, res, contract.Failed, CodeChildFailed)
		default:
			wantOutcome(t, res, contract.Succeeded, "")
		}
		if f.called("devcontainer up") != (name == "same") || !f.called("devcontainer read-configuration") {
			t.Error(name, f.calls())
		}
	}
}

// The members of metadata.configurationComparison: what the CLI returns is
// taken as returned, only the document is substituted.
func TestComparedMembers(t *testing.T) {
	const image = `"image":"x","containerEnv":{"${localEnv:HOME}":"${localEnv:HOME} ${localEnv:P}"},"remoteUser":"u","overrideCommand":false,"context":".","dockerFile":"D","build":{"target":"t"}`
	for name, read := range map[string]map[string]any{
		"":                {},
		"image":           {"image": "y"},
		"containerEnv":    {"containerEnv": map[string]any{"${localEnv:HOME}": "/h /h"}},
		"remoteUser":      {"remoteUser": "root"},
		"overrideCommand": {"overrideCommand": true},
		"context":         {"context": ".."},
		"dockerFile":      {"dockerFile": "E"},
		"build":           {"build": map[string]any{"target": "u"}},
		"workspaceFolder": {"workspaceFolder": "/w"},
	} {
		f := &flow{def: &Definition{native: map[string]any{}, sub: substitution{env: map[string]string{"HOME": "/h", "P": "${localEnv:HOME}"}, root: "/r"}}}
		if err := jsonc.Unmarshal([]byte("{"+image+"}"), &f.def.native); err != nil {
			t.Fatal(err)
		}
		configuration := map[string]any{"image": "x", "containerEnv": map[string]any{"${localEnv:HOME}": "/h ${localEnv:HOME}"},
			"remoteUser": "u", "overrideCommand": false, "context": ".", "dockerFile": "D", "build": map[string]any{"target": "t"},
			"runArgs": []any{}, "features": map[string]any{}, "privileged": true}
		for key, value := range read {
			configuration[key] = value
		}
		if got := f.readOtherwise(configuration, nil, "/w"); got != name {
			t.Errorf("want %q, got %q", name, got)
		}
	}
	f := &flow{def: &Definition{native: map[string]any{"workspaceFolder": "/a${containerWorkspaceFolder}"}}}
	if got := f.readOtherwise(map[string]any{"workspaceFolder": "/a/w"}, nil, "/w"); got != "workspaceFolder" {
		t.Error(got)
	}
}
