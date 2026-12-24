package lifecycle

import (
	"testing"

	"github.com/projectious-work/aibox/internal/jsonc"
)

// LC-389: the closed forms of writtenValues.
func TestPermittedForms(t *testing.T) {
	for member, ok := range map[string]bool{
		`"containerUser":""`: true, `"containerUser":"vscode:1000"`: true, `"remoteUser":null`: true,
		`"containerUser":"root\n    privileged: true"`: false, `"remoteUser":1`: false, `"remoteUser":"-u"`: false,
		`"containerEnv":{"A_b.c-d":"x y $z"}`: true, `"containerEnv":{"a'b":"x"}`: false, `"containerEnv":{"a":"x\u2028"}`: false,
		`"containerEnv":{"a":1}`: false, `"containerEnv":[]`: false,
		`"capAdd":["SYS_PTRACE"]`: true, `"capAdd":["a b"]`: false, `"capAdd":"SYS_PTRACE"`: false,
		`"securityOpt":["seccomp=unconfined","label:user:x"]`: true, `"securityOpt":["a b"]`: false,
		`"runArgs":["--init"]`: true, `"runArgs":["a\nb"]`: false, `"runArgs":["--mount","type=bind,source=a,target=/b"]`: false,
		`"runArgs":["--mount=type=volume,source=v1,target=/b"]`: true,
		`"appPort":[3000,"1:2"]`:                                true, `"appPort":"1\n"`: false,
		`"entrypoint":"/usr/local/share/docker-init.sh"`: true, `"entrypoint":"a\"]"`: false, `"entrypoints":["$x"]`: false,
		`"workspaceFolder":"/w"`: true, `"workspaceFolder":"w"`: false,
		`"workspaceMount":""`: true, `"workspaceMount":"type=bind,source=/a b,target=/w,consistency=cached,readonly"`: true,
		`"mounts":["source=cache-x,target=/c,type=volume"]`: true, `"mounts":["type=tmpfs,target=/t,tmpfs-size=1"]`: true,
		`"mounts":[{"type":"volume","source":"c1","target":"/c","external":true}]`: true,
		`"mounts":["type=bind,source=/a,target=/b=c"]`:                             false, `"mounts":["type=bind,source=/a,source=/b,target=/c"]`: false,
		`"mounts":["type=bind,source=/a,src=/b,target=/c"]`: false, `"mounts":["type=bind,source=/a,target=/c:ro"]`: false,
		`"mounts":["type=volume,source=c,target=/c"]`: false, `"mounts":["type=volume,source=x/../y,target=/c"]`: false,
		`"mounts":["type=bind,target=/c"]`: false, `"mounts":["type=tmpfs,source=vv,target=/c"]`: false,
		`"mounts":["type=bind,source=/a,target=/c,volume-opt=x"]`: false, `"mounts":["type=bind,source=/a,target=$T"]`: false,
		`"mounts":["type=bind,source=/a ,target=/c"]`: false, `"mounts":["type=bind,source=/a,target=/c,"]`: false,
		`"mounts":[{"type":"bind","source":"/a","target":"/c","readOnly":true}]`: false, `"mounts":[1]`: false,
	} {
		var members map[string]any
		if err := jsonc.Unmarshal([]byte("{"+member+"}"), &members); err != nil {
			t.Fatal(member, err)
		}
		if refused := permittedForms(members, false); ok != (refused == nil) {
			t.Error(member, refused)
		}
	}
	for _, readonly := range []string{"readonly", "ro", "readonly=true"} {
		members := map[string]any{"mounts": []any{"type=bind,source=/a,target=/c," + readonly}}
		if permittedForms(members, false) != nil || permittedForms(members, true) == nil {
			t.Error(readonly)
		}
	}
}

// LC-389 for the values of the Compose files and of a local Feature.
func TestPermittedComposeAndFeatureValues(t *testing.T) {
	const app = "services:\n  app:\n    image: x\n"
	for name, c := range map[string]struct {
		compose string
		ok      bool
	}{
		"plain":               {app, true},
		"version":             {"x-a:\n  version: 20.10.1 # x\r\n" + app, true},
		"version on top":      {"version: \"3.8\"\n" + app, true},
		"version on top, bad": {"version: 'a b'\n" + app, false},
		"version in text":     {"x-note: |\n  version: '\n" + app, false},
		"image variable":      {"services:\n  app:\n    image: x:${T}\n", true},
		"target unknown":      {app + "    build: {context: ., target: \"${NOPE}\"}\n", false},
		"target default":      {app + "    build: {context: ., target: \"${NOPE:-dev}\"}\n", true},
		"target":              {app + "    build: {context: ., target: \"a\\nb\"}\n", false},
		"args":                {app + "    build: {context: ., args: {A: \"a\\nb\"}}\n", false},
		"args list":           {app + "    build: {context: ., args: [\"A=a\\nb\"]}\n", false},
	} {
		files := map[string]string{".devcontainer/a.yml": c.compose, ".devcontainer/Dockerfile": "FROM x\n"}
		_, compose, _, refused := composeProject(t, files, "a.yml")
		if refused != nil || compose == nil {
			t.Error(name, refused)
			continue
		}
		if c.ok != (compose.unwritable == nil) {
			t.Error(name, compose.unwritable)
		}
	}
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x","features":{"./f":{}},"mounts":[{"type":"volume","source":"c-${devcontainerId}","target":"${containerWorkspaceFolder}/c"}]}`)
	for entrypoint, ok := range map[string]bool{"/x.sh": true, `\"]`: false} {
		f.define(".devcontainer/f/devcontainer-feature.json", `{"id":"f","entrypoint":"`+entrypoint+`"}`)
		definition, err := LoadDefinition(f.root, nil)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := definition.Gate(Protected{}); ok != (err == nil) {
			t.Error(entrypoint, err)
		}
	}
}
