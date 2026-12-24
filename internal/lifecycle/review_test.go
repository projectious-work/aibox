package lifecycle

import (
	"context"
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
	declared := `{"image":"` + image + `","mounts":["type=volume,source=cache,target=/c"],"initializeCommand":"echo ${localWorkspaceFolderBasename}"}`
	same := func() map[string]any {
		return map[string]any{"image": image, "mounts": []any{"type=volume,source=cache,target=/c"}, "initializeCommand": "echo project"}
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

// --yes counts for the summary that was written: where the primary stops
// before the lock the run is refused and the next one succeeds (LC-383). A
// grant with allowHostHooks allows the hook.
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
		var shown []Summary
		given := func(r *Request) {
			r.Initiator, r.ExpectedInputDigest, r.Yes = initiator, digest, initiator == InitiatorCLI
			r.Show = func(s Summary) { shown = append(shown, s) }
		}
		res := f.run(contract.StartEnvironment, given)
		if initiator == InitiatorCLI {
			wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
			if f.called("devcontainer up") || len(shown) != 1 || !strings.Contains(mustJSON(shown), "HOOK-RAN") {
				t.Fatal(f.calls(), mustJSON(shown))
			}
			f.run(contract.StartEnvironment, given)
		}
		if !f.called("devcontainer up") {
			t.Errorf("%s: up did not run", initiator)
		}
	}
}

// The state of a sidecar is no part of what was confirmed, and of the primary
// only whether it runs.
func TestSummaryDigest(t *testing.T) {
	digest := func(primary, sidecar string) string {
		p := &Container{ID: cid("c1"), Status: primary, State: MapState(primary), Labels: map[string]string{}}
		f := &flow{def: &Definition{}, disc: &Discovery{Candidates: []*Container{p}, Members: []*Container{{ID: cid("c2"), State: sidecar}}}}
		return f.summaryDigest(Summary{})
	}
	if f := digest("running", "running"); f != digest("paused", "exited") || f == digest("exited", "running") {
		t.Fatal("the digest does not follow approval.summary.digest")
	}
}

// A container that a killed build left paused ran before the lock as it does
// under it, so that the confirmation counts (approval.summary.digest, TR-025).
func TestRebuildAfterAKilledBuildLeftAMemberPaused(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "paused")
	digest := f.digest()
	h := header("lc-killed", contract.BuildEnvironment)
	h.ProjectRoot, h.ConfigPath, h.InputDigest = f.root, f.config, digest
	j, err := OpenJournal(f.store, h, newClock().now)
	if err != nil {
		t.Fatal(err)
	}
	for _, step := range []error{j.Authorize(), j.Pausing(cid("c1")), j.Delegating()} {
		if step != nil {
			t.Fatal(step)
		}
	}
	res := f.run(contract.RebuildEnvironment, func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest
		r.Show = func(Summary) {}
	})
	if res.Outcome != contract.Succeeded {
		t.Fatal(mustJSON(res), f.calls())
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

// LC-385 (review finding 6): resolved names the registry and repository of the
// key and the digest of integrity.
func TestLockfileResolvedHasToNameTheFeature(t *testing.T) {
	const key, digest = "Ghcr.io/o/f:1", "sha256:1111111111111111111111111111111111111111111111111111111111111111"
	const good = "ghcr.io/o/f@" + digest
	lock := func(members string) string { return `{"features":{"` + key + `":{` + members + `}}}` }
	entry := func(resolved string) string {
		return lock(`"resolved":"` + resolved + `","integrity":"` + digest + `"`)
	}
	for name, lockfile := range map[string]string{
		"local folder":  entry("./x@" + digest),
		"other repo":    entry("ghcr.io/o/g@" + digest),
		"other digest":  entry("ghcr.io/o/f@sha256:2222222222222222222222222222222222222222222222222222222222222222"),
		"with tag":      entry("ghcr.io/o/f:1@" + digest),
		"no resolved":   lock(`"integrity":"` + digest + `"`),
		"other case":    lock(`"resolved":"./x@` + digest + `","Resolved":"` + good + `","integrity":"` + digest + `"`),
		"for a tarball": `{"features":{"https://e.example/f.tgz":{"resolved":"` + good + `","integrity":"` + digest + `"}}}`,
	} {
		for _, frozen := range []bool{true, false} {
			f := newSvc(t, "minimal")
			features := `{"` + key + `":{}}`
			if strings.Contains(name, "tarball") {
				features = `{"https://e.example/f.tgz":{}}`
			}
			f.define(ConfigRelPath, `{"image":"x","features":`+features+`}`)
			f.define(".devcontainer/devcontainer-lock.json", lockfile)
			res := f.run(contract.BuildEnvironment, func(r *Request) { r.FrozenLockfile = frozen })
			wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
			if f.called("devcontainer read") || f.called("devcontainer build") || !strings.Contains(res.Error.Message, "Feature") {
				t.Errorf("%s: %s", name, res.Error.Message)
			}
		}
	}
}

func TestRegistryFeatureHasToAppearAsSuch(t *testing.T) {
	const key, digest = "ghcr.io/o/f:1", "sha256:1111111111111111111111111111111111111111111111111111111111111111"
	for kind, ok := range map[string]bool{"oci": true, "file-path": false, "": false} {
		f := newSvc(t, "minimal")
		f.define(ConfigRelPath, `{"image":"x","features":{"`+key+`":{}}}`)
		f.define(".devcontainer/devcontainer-lock.json", `{"features":{"`+key+`":{"resolved":"ghcr.io/o/f@`+digest+`","integrity":"`+digest+`"}}}`)
		sets := []any{}
		if kind != "" {
			sets = append(sets, map[string]any{"computedDigest": digest,
				"sourceInformation": map[string]any{"type": kind, "userFeatureId": "ghcr.io/o/f@" + digest}})
		}
		inner := f.box.hook
		f.box.hook = func(a []string) (string, string, int, bool) {
			if len(a) > 1 && a[1] == "read-configuration" {
				data, _ := json.Marshal(map[string]any{"mergedConfiguration": map[string]any{}, "workspace": map[string]any{"workspaceFolder": "/w"},
					"featuresConfiguration": map[string]any{"featureSets": sets}})
				return string(data), "", 0, true
			}
			return inner(a)
		}
		res := f.run(contract.StartEnvironment, nil)
		if ok != (res.Error == nil) || !ok && f.called("devcontainer up") {
			t.Errorf("%q: %s", kind, mustJSON(res))
		}
	}
}

// LC-386: a client cannot turn the lockfile off.
func TestUnfrozenLockfileIsRefusedOverMCP(t *testing.T) {
	for _, op := range []contract.Operation{contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment} {
		f := newSvc(t, "minimal")
		digest, resource := f.digest(), ""
		if op == contract.RebuildEnvironment {
			resource = f.addContainer(cid("c1"), "running").ID
		}
		f.policy.Grants = []Grant{grantFor(f, op, digest, resource)}
		f.box.reset()
		res := f.run(op, func(r *Request) {
			r.Initiator, r.ExpectedInputDigest, r.ResourceID, r.FrozenLockfile = InitiatorMCP, digest, resource, false
			r.AcknowledgeDisruption = op == contract.RebuildEnvironment
		})
		wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
		if _, err := f.store.Read(res.RequestID); err == nil || f.called("devcontainer") {
			t.Error(op, "left a record or ran the CLI")
		}
	}
}

// load reads the definition of the fixture without a child process.
func (f *svcFixture) load() (*Definition, error) {
	return LoadDefinition(f.root, nil)
}

// LC-370 (review finding 8): a member writes the root through a volume whose
// driver options bind it, also where the definition names no option.
func TestMemberWithAVolumeThatBindsTheRootIsAWriter(t *testing.T) {
	f := newSvc(t, "minimal")
	c := f.addContainer(cid("c1"), "running")
	c.Mounts = []Mount{{Type: "volume", Name: "v", Destination: "/v", ReadWrite: true}}
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if strings.Join(a, " ") == "docker volume inspect v" {
			return `[{"Name":"v","Driver":"local","Options":{"o":"bind","type":"none","device":"` + f.root + `"}}]`, "", 0, true
		}
		return inner(a)
	}
	f.approved(contract.BuildEnvironment)
	if !f.called("docker pause") {
		t.Fatal("not paused:", f.calls())
	}
}

// LC-368 (review finding 10): a proven sidecar without a primary is an
// environment that exists.
func TestLooseMemberIsAnExistingEnvironment(t *testing.T) {
	for _, sidecar := range []bool{true, false} {
		f := newSvc(t, "compose")
		f.define(ConfigRelPath, `{"dockerComposeFile":"compose.yaml","service":"app","workspaceFolder":"/w"}`)
		f.define(".devcontainer/compose.yaml", "services:\n  app:\n    image: x\n  db:\n    image: x\n")
		if sidecar {
			labels := f.composeContainer(cid("c2"), "db", "exited", false, f.project()).Labels
			labels["com.docker.compose.project.config_files"] = f.root + "/.devcontainer/compose.yaml"
			// a record of an older aibox holds it: no delegatedCall (LC-378)
			staleRecordAt(f.t, f.store, f.root, f.config, "old", contract.StartEnvironment, "executing",
				nil, []contract.Effect{effect("container:"+cid("c2"), "stop", "confirmed")}, nil)
		}
		f.box.reset()
		res := f.run(contract.StartEnvironment, func(r *Request) { r.NoInput = true })
		if asked := res.Error != nil && res.Error.Code == CodeNotAuthorized; asked != sidecar || sidecar && f.called("devcontainer up") {
			t.Errorf("sidecar %v: %s", sidecar, mustJSON(res))
		}
	}
}

// LC-364 (review finding 11): the check after up runs however up ends, also
// without a primary container.
func TestContainersOfAFailedOrCancelledUpAreChecked(t *testing.T) {
	for _, end := range []string{"failed", "cancelled", "sidecar"} {
		name := "minimal"
		if end == "sidecar" {
			name = "compose"
		}
		f := newSvc(t, name)
		if end == "sidecar" {
			f.define(ConfigRelPath, `{"dockerComposeFile":"compose.yaml","service":"app","workspaceFolder":"/w"}`)
			f.define(".devcontainer/compose.yaml", "services:\n  app:\n    image: x\n  db:\n    image: x\n")
		}
		ctx, cancel := context.WithCancel(context.Background())
		inner := f.box.hook
		f.box.hook = func(a []string) (string, string, int, bool) {
			if len(a) < 2 || a[0] != "devcontainer" || a[1] != "up" {
				return inner(a)
			}
			var c *fakeContainer
			if end == "sidecar" {
				c = f.composeContainer(cid("c2"), "db", "running", false, f.project())
				c.Labels["com.docker.compose.project.config_files"] = f.root + "/.devcontainer/compose.yaml"
			} else {
				c = f.addContainer(cid("c1"), "running")
			}
			c.Host.Privileged = true
			if end == "cancelled" {
				cancel()
			}
			return `{"outcome":"error"}`, "up failed", 1, true
		}
		res := f.svc.Execute(ctx, f.req(contract.StartEnvironment, nil))
		cancel()
		if res.Outcome != contract.Partial || res.Error.Code != CodePostcondition || !f.called("docker stop") {
			t.Errorf("%s: %s %v", end, mustJSON(res), f.calls())
		}
	}
}

// Review minor 1: the rebuild that writes the lockfile says how to go on.
func TestRebuildThatWritesTheLockfileNamesTheWayRound(t *testing.T) {
	f := newSvc(t, "minimal")
	c := f.addContainer(cid("c1"), "running")
	f.define(".devcontainer/devcontainer-lock.json", `{"features":{}}`)
	digest := f.digest()
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 1 && a[1] == "build" {
			f.define(".devcontainer/devcontainer-lock.json", "{\"features\":{}}\n")
		}
		return inner(a)
	}
	res := f.run(contract.RebuildEnvironment, func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.FrozenLockfile = true, c.ID, digest, false
	})
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	if !strings.Contains(res.Error.Message, "aibox build --no-frozen-lockfile") || f.called("docker rm") {
		t.Fatal(res.Error.Message, f.calls())
	}
}

// Review minor 3: a service name in a refusal is shown with visible escapes.
func TestServiceNamesInRefusalsAreEscaped(t *testing.T) {
	f := newSvc(t, "compose")
	f.define(ConfigRelPath, `{"dockerComposeFile":"compose.yaml","service":"app","workspaceFolder":"/w"}`)
	f.define(".devcontainer/compose.yaml", "services:\n  app:\n    image: x\n  \"d\\u202eb\":\n    image: x\n    privileged: true\n")
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeSensitiveRefused)
	if strings.ContainsRune(res.Error.Message, '\u202e') || !strings.Contains(res.Error.Message, `\u{202E}`) {
		t.Fatalf("%q", res.Error.Message)
	}
}

// Review minor 4: the notice does not say unpaused where one stayed paused.
func TestThawNoticeSaysWhatStayedPaused(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", Mount{Type: "bind", Source: f.root, Destination: "/w"})
	var notices []string
	f.svc.cfg.Notice = func(line string) { notices = append(notices, line) }
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 1 && a[1] == "unpause" {
			return "", "no", 1, true
		}
		return inner(a)
	}
	f.approved(contract.BuildEnvironment)
	if len(notices) != 2 || strings.Contains(notices[1], "unpaused the containers") || !strings.Contains(notices[1], cid("c1")) {
		t.Fatal(notices)
	}
}

// The settled v4: braces of a short volume, the basename of /, the hook length
// for up and rebuild only, and the message of LC-383.
func TestShortVolumeBracesAndRootBasename(t *testing.T) {
	for value, ok := range map[string]bool{"./d${x}:/d:ro": true, "../data:/d${x}": true, "./d${x:-y}:/d": false, "./a:/b${": false} {
		if got := composeSplitsAt(value, strings.Split(value, ":")); got != ok {
			t.Error(value, got)
		}
	}
	got := substitution{root: "/", container: "/"}.apply("a${containerWorkspaceFolderBasename}b${localWorkspaceFolderBasename}c")
	if got != "abc" {
		t.Error(got)
	}
}

func TestOverlongHostCommandStopsOnlyUpAndRebuild(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":"`+strings.Repeat("a", 16385)+`"}`)
	wantOutcome(t, f.run(contract.InspectEnvironment, nil), contract.Succeeded, "")
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":["`+strings.Repeat("a", 16384)+`"]}`)
	f.approved(contract.StartEnvironment)
	if !f.called("devcontainer up") {
		t.Error("16384 bytes did not run")
	}
}

func TestRefusalUnderTheLockNamesTheChangeAndTheCommand(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":"true"}`)
	container := f.addContainer(cid("c1"), "running")
	f.exitsBeforeTheLock(container)
	res := f.run(contract.StartEnvironment, func(r *Request) {
		r.NoInput, r.Arguments = true, []string{"up", "--project", "a b"}
	})
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	for _, want := range []string{cid("c1"), "running before the lock", "stopped under it", "initializeCommand",
		"Run: aibox up --project 'a b'", "--yes --expected-input-digest " + res.InputDigest} {
		if !strings.Contains(res.Error.Message, want) {
			t.Error("lacks", want, "in", res.Error.Message)
		}
	}
}

// v4 review M3: a typed confirmation counts for the summary that was shown.
func TestTypedConfirmationCountsForWhatWasShown(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x","initializeCommand":"touch HOOK-RAN","mounts":["type=bind,source=/srv,target=/srv"]}`)
	container := f.addContainer(cid("c1"), "running")
	f.exitsBeforeTheLock(container)
	confirm := &echo{}
	res := f.run(contract.StartEnvironment, func(r *Request) { r.Confirm = confirm })
	if confirm.asked != 1 || strings.Contains(mustJSON(confirm.summary), "HOOK-RAN") {
		t.Fatal("asked", confirm.asked, mustJSON(confirm.summary))
	}
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	if f.called("devcontainer up") {
		t.Fatal("up ran")
	}
}

// echo types what is asked for.
type echo struct {
	asked   int
	summary Summary
}

func (e *echo) Confirm(summary Summary, want string) bool {
	e.asked, e.summary = e.asked+1, summary
	return true
}

// Of a name that stands twice the last one counts, for the CLI and for aibox:
// every `features` member of the private copy is pinned.
func TestThePinnedCopyPinsEveryFeaturesMember(t *testing.T) {
	const key, pinned = "ghcr.io/o/f:1", "ghcr.io/o/f@sha256:1111111111111111111111111111111111111111111111111111111111111111"
	copied, _, err := pinnedCopy([]byte(`{"features":{"`+key+`":{}},"image":"x","features":{"`+key+`":{}}}`),
		map[string]lockEntry{key: {Resolved: pinned}})
	if err != nil || strings.Count(string(copied), pinned) != 2 {
		t.Fatal(err, string(copied))
	}
}

// LC-385: the short names that the CLI maps, and the other names that it reads
// in another way.
func TestShortFeatureNames(t *testing.T) {
	for key, want := range map[string]string{
		"git": "", "golang": "", "ghcr.io/o/f:1": "", "localhost:5000/f": "", "registry.example/o/r/f": "",
		"gradle": "ghcr.io/devcontainers/features/java", "maven": "ghcr.io/devcontainers/features/java",
		"jupyterlab": "ghcr.io/devcontainers/features/python", "owner/repo/f": "ghcr.io/owner/repo/f", "git:1": "<registry>/<namespace>/git:1",
	} {
		if got := otherName(key); got != want {
			t.Error(key, got)
		}
	}
	for key, want := range map[string]string{"golang": "ghcr.io/devcontainers/features/go", "common": "ghcr.io/devcontainers/features/common-utils",
		"git": "ghcr.io/devcontainers/features/git", "Ghcr.io/O/F:1": "ghcr.io/o/f"} {
		if got := registryRepository(key); got != want {
			t.Error(key, got)
		}
	}
}

// LC-103: a value of the merged configuration that has not the form of LC-389
// is refused under the lock and leaves the record refused.
func TestUnwritableMergedValueLeavesARefusedRecord(t *testing.T) {
	f := newSvc(t, "minimal")
	f.define(ConfigRelPath, `{"image":"x"}`)
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 2 && a[1] == "read-configuration" && a[2] == "--include-merged-configuration" {
			return `{"mergedConfiguration":{"containerUser":"root\n    privileged: true"},"workspace":{"workspaceFolder":"/w"}}`, "", 0, true
		}
		if inner != nil {
			return inner(a)
		}
		return "", "", 0, false
	}
	res := f.approved(contract.StartEnvironment)
	wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
	record, err := f.store.Read(res.RequestID)
	if err != nil || record.State != "refused" || f.called("devcontainer up") {
		t.Fatal(record.State, err, f.calls())
	}
}
