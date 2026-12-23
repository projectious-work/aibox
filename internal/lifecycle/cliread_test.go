package lifecycle

import (
	"encoding/json"
	"os"
	"runtime"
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
	// workspace as the pinned CLI derives it
	root := flags["--workspace-folder"]
	sub := substitution{env: map[string]string{"HOME": "/h"}, root: root}
	_, compose := configuration["dockerComposeFile"]
	folder := "/workspaces/" + filepathBase(root)
	if compose {
		folder = "/"
	}
	if written, ok := configuration["workspaceFolder"].(string); ok {
		folder = sub.apply(written)
	}
	sub.container = folder
	workspace := map[string]any{"workspaceFolder": folder}
	if mount, ok := configuration["workspaceMount"]; ok {
		workspace["workspaceMount"] = sub.value(mount)
	} else if !compose {
		workspace["workspaceMount"] = defaultWorkspaceMount(root, runtime.GOOS)
	}
	if stated, _ := answer["workspace"].(map[string]any); stated["workspaceMount"] == nil {
		answer["workspace"] = workspace
	}
	if _, stated := answer["configuration"]; !stated {
		if converted, ok := convertOldMembers(configuration); ok {
			configuration = converted
		}
		answer["configuration"] = sub.value(configuration)
	}
	out, _ := json.Marshal(answer)
	return string(out)
}

// LC-361 and LC-382: every delegated up compares what the CLI reads, also the
// start of an existing container.
func TestTheStartOfAnExistingContainerIsCompared(t *testing.T) {
	for name, configuration := range map[string]string{
		"differs":          `{"image":"x","runArgs":["--privileged"]}`,
		"extra member":     `{"image":"x","postCreateCommand":"true"}`,
		"empty list":       `{"image":"x","runArgs":[]}`,
		"no configuration": `null`,
		"same":             `{"image":"x","configFilePath":{"path":"/x"}}`,
	} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, `{"image":"x"}`)
		f.addContainer(cid("c1"), "exited")
		inner := f.box.hook
		f.box.hook = func(a []string) (string, string, int, bool) {
			if len(a) > 1 && a[1] == "read-configuration" {
				mount, _ := json.Marshal(defaultWorkspaceMount(f.root, runtime.GOOS))
				return `{"configuration":` + configuration + `,"workspace":{"workspaceFolder":"/workspaces/` +
					filepathBase(f.root) + `","workspaceMount":` + string(mount) + `}}`, "", 0, true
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
		case "no configuration":
			wantOutcome(t, res, contract.Failed, CodeChildFailed)
		case "same":
			wantOutcome(t, res, contract.Succeeded, "")
		default:
			wantOutcome(t, res, contract.Refused, CodeSensitiveRefused)
		}
		if f.called("devcontainer up") != (name == "same") || !f.called("devcontainer read-configuration") {
			t.Error(name, f.calls())
		}
	}
}

// Where the workspace mount alone differs, the refusal names it (LC-382).
func TestOnlyTheWorkspaceMountDiffers(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x"}`)
	f.addContainer(cid("c1"), "exited")
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 1 && a[1] == "read-configuration" {
			return `{"configuration":{"image":"x"},"workspace":{"workspaceFolder":"/workspaces/` +
				filepathBase(f.root) + `","workspaceMount":"type=bind,source=/,target=/w"}}`, "", 0, true
		}
		return inner(a)
	}
	res := f.approved(contract.StartEnvironment)
	wantOutcome(t, res, contract.Refused, CodeSensitiveRefused)
	if !strings.Contains(res.Error.Message, "workspace.workspaceMount") || f.called("devcontainer up") {
		t.Fatal(mustJSON(res), f.calls())
	}
}

// The whole configuration and the workspace are compared (LC-382): what the
// CLI returns is taken as returned, only the document is converted and
// substituted.
func TestTheWholeConfigurationIsCompared(t *testing.T) {
	const document = `{"image":"x","containerEnv":{"${localEnv:HOME}":"${localEnv:HOME} ${localEnv:P}"},"a":{"b":[1,"${containerWorkspaceFolderBasename}",{"c":null}]},"devPort":1,"settings":{"s":1},"extensions":["e"]}`
	read := func() map[string]any {
		var out map[string]any
		if err := json.Unmarshal([]byte(`{"image":"x","containerEnv":{"${localEnv:HOME}":"/h ${localEnv:HOME}"},"a":{"b":[1,"r",{"c":null}]},
			"customizations":{"vscode":{"devPort":1,"settings":{"s":1},"extensions":["e"]}},"configFilePath":{}}`), &out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	folder, mount := "/workspaces/r", "type=bind,source=/p/r,target=/workspaces/r"
	for name, c := range map[string]struct {
		change func(map[string]any, *cliAnswer)
		want   string
	}{
		"":                  {func(map[string]any, *cliAnswer) {}, ""},
		"a member more":     {func(m map[string]any, _ *cliAnswer) { m["runArgs"] = []any{} }, "configuration.runArgs"},
		"a member less":     {func(m map[string]any, _ *cliAnswer) { delete(m, "image") }, "configuration.image"},
		"a value deep down": {func(m map[string]any, _ *cliAnswer) { asList(asMap(m["a"])["b"])[2].(map[string]any)["c"] = false }, "configuration.a"},
		"a key deep down":   {func(m map[string]any, _ *cliAnswer) { asList(asMap(m["a"])["b"])[2].(map[string]any)["d"] = nil }, "configuration.a"},
		"the folder":        {func(_ map[string]any, a *cliAnswer) { other := "/w"; a.Workspace.Folder = &other }, "workspace.workspaceFolder"},
		"the mount":         {func(_ map[string]any, a *cliAnswer) { a.Workspace.Mount = "type=bind,source=/,target=/w" }, "workspace.workspaceMount"},
		"no mount":          {func(_ map[string]any, a *cliAnswer) { a.Workspace.Mount = nil }, "workspace.workspaceMount"},
	} {
		f := &flow{def: &Definition{Root: "/p/r", native: map[string]any{}, sub: substitution{env: map[string]string{"HOME": "/h", "P": "${localEnv:HOME}"}, root: "/p/r"}}}
		if err := jsonc.Unmarshal([]byte(document), &f.def.native); err != nil {
			t.Fatal(err)
		}
		answer := cliAnswer{Configuration: read()}
		at := folder
		answer.Workspace.Folder, answer.Workspace.Mount = &at, mount
		c.change(answer.Configuration, &answer)
		if got := f.readOtherwise(answer, "linux"); got != c.want {
			t.Errorf("%s: want %q, got %q", name, c.want, got)
		}
	}
	for want, c := range map[string]struct{ root, host string }{
		"type=bind,source=/p/r,target=/workspaces/r,consistency=consistent": {"/p/r", "darwin"},
		`type=bind,"source=/p,q/r",target=/workspaces/r`:                    {"/p,q/r", "linux"},
		`type=bind,"source=/p/r,s","target=/workspaces/r,s"`:                {"/p/r,s", "linux"},
	} {
		if got := defaultWorkspaceMount(c.root, c.host); got != want {
			t.Error(got, want)
		}
	}
}
