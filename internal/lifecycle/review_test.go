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
	wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
	if f.called("devcontainer") || !strings.Contains(res.Error.Message, "devcontainer.json is read differently") {
		t.Fatal(mustJSON(res))
	}
}

// exitsBeforeTheLock makes the container exit after the discovery before the
// lock.
func (f *svcFixture) exitsBeforeTheLock(c *fakeContainer) {
	inner, listings := f.box.hook, 0
	f.box.hook = func(a []string) (string, string, int, bool) {
		if line := strings.Join(a, " "); strings.HasPrefix(line, "docker ps -a") && strings.Contains(line, LabelLocalFolder) {
			if listings++; listings == 2 {
				c.Status = "exited"
			}
		}
		return inner(a)
	}
}

// Finding 4: the approval is decided again under the lock.
func TestApprovalIsDecidedAgainUnderTheLock(t *testing.T) {
	const hook = `{"image":"x","initializeCommand":"touch HOOK-RAN"}`
	for _, initiator := range []string{InitiatorCLI, InitiatorMCP} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, hook)
		container := f.addContainer(cid("c1"), "running")
		digest := f.digest()
		f.exitsBeforeTheLock(container)
		f.policy.Grants = []Grant{grantFor(f, contract.StartEnvironment, digest, "")}
		f.box.reset()
		res := f.run(contract.StartEnvironment, func(r *Request) {
			r.Initiator, r.ExpectedInputDigest, r.NoInput = initiator, digest, true
		})
		wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
		if !strings.Contains(res.Error.Message, "initializeCommand") || f.called("devcontainer up") {
			t.Errorf("%s: %s", initiator, res.Error.Message)
		}
		record, err := f.store.Read(res.RequestID)
		if err != nil || record.State != "refused" {
			t.Errorf("%s: record %v %v", initiator, record.State, err)
		}
	}
}

// --yes with the digest confirms also what only the lock shows (LC-383), and
// a grant with allowHostHooks allows the hook.
func TestWhatWasGivenHoldsUnderTheLock(t *testing.T) {
	const hook = `{"image":"x","initializeCommand":"touch HOOK-RAN"}`
	for _, initiator := range []string{InitiatorCLI, InitiatorMCP} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, hook)
		container := f.addContainer(cid("c1"), "running")
		digest := f.digest()
		f.exitsBeforeTheLock(container)
		grant := grantFor(f, contract.StartEnvironment, digest, "")
		allow := true
		grant.AllowHostHooks = &allow
		f.policy.Grants = []Grant{grant}
		f.box.reset()
		shown := 0
		f.run(contract.StartEnvironment, func(r *Request) {
			r.Initiator, r.ExpectedInputDigest, r.Yes = initiator, digest, initiator == InitiatorCLI
			r.Show = func(Summary) { shown++ }
		})
		if !f.called("devcontainer up") {
			t.Errorf("%s: up did not run", initiator)
		}
		if initiator == InitiatorCLI && shown != 1 {
			t.Error("the summary was shown", shown, "times")
		}
	}
}

// A changed input counts too where the container exits before the lock.
func TestChangedInputIsDecidedAgainUnderTheLock(t *testing.T) {
	f := newSvc(t, "minimal")
	f.exitsBeforeTheLock(f.addContainer(cid("c1"), "running"))
	res := f.run(contract.StartEnvironment, func(r *Request) { r.NoInput = true })
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	if f.called("devcontainer up") {
		t.Fatal("up ran")
	}
}

// Finding 5: the summary shows the whole command, and no value from outside
// reaches the terminal unescaped.
func TestSummaryShowsTheWholeCommand(t *testing.T) {
	f := newSvc(t, "minimal")
	command := "true " + strings.Repeat("a", 4000) + "; touch HOOK-RAN"
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":"`+command+`"}`)
	var shown Summary
	res := f.approved(contract.StartEnvironment, func(r *Request) { r.Show = func(s Summary) { shown = s } })
	wantOutcome(t, res, contract.Succeeded, "")
	if len(shown.HostHook) != 1 || shown.HostHook[0] != command {
		t.Fatalf("shown: %.100q", shown.HostHook)
	}
}

func TestOverlongHostCommandIsRefused(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":{"a":"`+strings.Repeat("a", 9000)+`","b":"`+strings.Repeat("b", 9000)+`"}}`)
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
	if f.called("devcontainer") || !strings.Contains(res.Error.Message, "initializeCommand") {
		t.Fatal(mustJSON(res))
	}
}

func TestSummaryValuesAreEscaped(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":"sh '\u001b[2K.sh'"}`)
	f.define("\x1b[2K.sh", "x")
	c := f.addContainer(cid("c1"), "exited")
	c.Name = "n\x1b[2J\r"
	var shown Summary
	f.approved(contract.StartEnvironment, func(r *Request) { r.Show = func(s Summary) { shown = s } })
	text := mustJSON(shown)
	if shown.Operation == "" || len(shown.HookFiles) != 1 || strings.Contains(text, `\u001b`) || strings.Contains(text, `\r`) {
		t.Fatal(text)
	}
}

// LC-381: the files of textParsing.files.
func TestAmbiguousFeatureAndLockfileAreRefused(t *testing.T) {
	const bad = "{// x\r\n}// y\r"
	for name, file := range map[string]string{
		"feature":  ".devcontainer/f/devcontainer-feature.json",
		"lockfile": ".devcontainer/devcontainer-lock.json",
	} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, `{"image":"x","features":{"./f":{}}}`)
		f.define(".devcontainer/f/devcontainer-feature.json", "{}")
		f.define(file, bad)
		res := f.run(contract.StartEnvironment, nil)
		wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
		if f.called("devcontainer") || !strings.Contains(res.Error.Message, filepath.Base(file)) {
			t.Errorf("%s: %s", name, res.Error.Message)
		}
	}
}
