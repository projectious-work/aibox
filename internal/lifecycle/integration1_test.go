package lifecycle

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/process"
)

// Tests of the integration-run-1 fixes (P1 to P11 and D1 to D8 of the
// triage; see docs/dev-notes/V1-08-environment-lifecycle.md).

func TestPausedContainerIsUnsupportedState(t *testing.T) { // P1, LC-049
	for name, op := range map[string]contract.Operation{"stop": contract.StopEnvironment, "remove": contract.RemoveEnvironment, "rebuild": contract.RebuildEnvironment} {
		f := newSvc(t, "minimal")
		f.addContainer(cid("c1"), "paused")
		digest := f.digest()
		f.box.reset()
		res := f.run(op, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest })
		if res.Outcome != contract.Refused || res.Error == nil || res.Error.Code != CodeUnsupportedState {
			t.Fatalf("%s: %s", name, mustJSON(res))
		}
		for _, c := range f.calls() {
			if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") || strings.HasPrefix(c, "devcontainer") {
				t.Fatalf("%s: effect %s", name, c)
			}
		}
	}
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "paused")
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeUnsupportedState)
}

func TestUnresolvableExecutableIsNotAuthorized(t *testing.T) { // P2, LC-080
	f := newSvc(t, "minimal")
	good := f.cfg.Resolve
	cfg := f.cfg
	cfg.Resolve = func(path, root string, search process.Search) (process.ExecutableIdentity, error) {
		if path == fakeCLI {
			return process.ExecutableIdentity{}, errors.New("inside the project")
		}
		return good(path, root, search)
	}
	f.svc = New(cfg)
	f.box.reset()
	res := f.run(contract.BuildEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeNotAuthorized)
	if res.ExitCode() != 3 || len(f.box.callLines()) != 0 || len(res.Evidence) != 0 {
		t.Fatalf("exit %d calls %v %s", res.ExitCode(), f.box.callLines(), mustJSON(res))
	}
}

func TestStaleDigestIsRefusedBeforeTheProbe(t *testing.T) { // P3, LC-071
	f := newSvc(t, "minimal")
	f.box.reset()
	res := f.run(contract.StartEnvironment, func(r *Request) { r.ExpectedInputDigest = digestA })
	wantOutcome(t, res, contract.Refused, CodeInputChanged)
	if len(f.box.callLines()) != 0 {
		t.Fatalf("calls before the digest check: %v", f.box.callLines())
	}
	res = f.run(contract.InspectEnvironment, func(r *Request) { r.ExpectedInputDigest = digestA })
	wantOutcome(t, res, contract.Refused, CodeInputChanged)
	if len(f.box.callLines()) != 0 {
		t.Fatalf("calls before the digest check: %v", f.box.callLines())
	}
}

func TestSourcePathEvidenceKeepsTheOriginalText(t *testing.T) { // P4, LC-357
	f := newSvc(t, "minimal")
	res := f.run(contract.InspectEnvironment, func(r *Request) { r.SourceProject = "./sub/.." })
	if len(res.Evidence) != 1 || res.Evidence[0] != "source-path:./sub/.." {
		t.Fatalf("%v", res.Evidence)
	}
	res = f.run(contract.InspectEnvironment, func(r *Request) { r.SourceProject = f.root })
	if len(res.Evidence) != 0 {
		t.Fatalf("%v", res.Evidence)
	}
}

func TestUpDecidesUnderTheLockWhenTheContainerAppeared(t *testing.T) { // P5, D7(b), LC-133
	f := newSvc(t, "minimal")
	listings := 0
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 2 && a[1] == "ps" && strings.Contains(strings.Join(a, " "), "label=devcontainer.local_folder") {
			listings++
			if listings == 2 { // the lock was waited for: another up created the container
				f.addContainer(cid("c1"), "running", f.homeMount())
			}
		}
		return f.hook(a)
	}
	f.box.reset()
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.NoChange, "")
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "devcontainer up") {
			t.Fatalf("up ran: %s", c)
		}
	}
}

func TestOperationCancelledEventForAPartialCancellation(t *testing.T) { // P6, LC-202
	g := newSvc(t, "minimal")
	ctx, cancel := context.WithCancel(context.Background())
	g.box.hook = func(a []string) (string, string, int, bool) {
		if a[0] == "devcontainer" && len(a) > 1 && a[1] == "up" {
			g.addContainer(cid("c1"), "running", g.homeMount())
			cancel()
			return "", "", 0, true
		}
		return g.hook(a)
	}
	res := g.svc.Execute(ctx, g.req(contract.StartEnvironment, nil))
	wantOutcome(t, res, contract.Partial, CodeCancelled)
	names := g.events.names()
	found := false
	for _, n := range names {
		found = found || n == "operation.cancelled"
	}
	if !found || names[len(names)-1] != "operation.finished" {
		t.Fatalf("%v", names)
	}
}

func TestPreUpCheckInspectsEveryContainer(t *testing.T) { // P9, LC-350
	def, spec := composeEnv(t)
	f := newFakeBox()
	rt := newTestRuntime(f, def.Root, def.ConfigPath)
	foreign := composeLabels(def, "app", map[string]string{LabelLocalFolder: "/OTHER/ROOT", LabelConfigFile: "/OTHER/ROOT/.devcontainer/devcontainer.json"})
	f.add(&fakeContainer{ID: hexID("1"), Status: "running", Labels: foreign})
	f.add(&fakeContainer{ID: hexID("2"), Status: "running", Labels: foreign})
	_, err := rt.PreUpCheck(context.Background(), spec)
	if code, _, _, _, _ := RefusalFor(err); code != CodeAmbiguous {
		t.Fatalf("%v", err)
	}
	inspects := 0
	for _, c := range f.callLines() {
		if strings.HasPrefix(c, "docker inspect") {
			inspects++
		}
	}
	if inspects != 2 {
		t.Fatalf("inspected %d containers: %v", inspects, f.callLines())
	}
}

func TestFailedStepAfterConfirmedEffectsIsPartial(t *testing.T) { // P10, LC-143, LC-160, LC-161
	// rebuild: the up fails after stop and rm
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	digest := f.digest()
	f.upExit = 1
	res := f.run(contract.RebuildEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodeChildFailed)
	var actions []string
	for _, e := range *res.CompletedEffects {
		actions = append(actions, e.Action)
	}
	mustEqual(t, actions, []string{"build", "stop", "remove"})
	if len(*res.UnknownEffects) != 1 || (*res.UnknownEffects)[0].Action != "up" {
		t.Fatalf("%s", mustJSON(res))
	}
	// remove: the rm fails after the confirmed stop
	g := newSvc(t, "minimal")
	g.addContainer(cid("c1"), "running", g.homeMount())
	d := g.digest()
	g.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) == 3 && a[1] == "rm" {
			return "", "no", 1, true
		}
		return g.hook(a)
	}
	res = g.run(contract.RemoveEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), d })
	wantOutcome(t, res, contract.Partial, CodeChildFailed)
	mustEqual(t, *res.CompletedEffects, []contract.Effect{{Resource: "container:" + cid("c1"), Action: "stop", Status: "confirmed"}})
	mustEqual(t, *res.UnknownEffects, []contract.Effect{})
}

func TestPolicyDigestInInputDigestIgnoresGrants(t *testing.T) { // D1
	f := newSvc(t, "minimal")
	before := f.digest()
	f.policy.Grants = append(f.policy.Grants, grantFor(f, contract.StopEnvironment, before, cid("c1")))
	if after := f.digest(); after != before {
		t.Fatalf("a grant changed the input digest: %s != %s", before, after)
	}
	f.policy.Operations = append(f.policy.Operations, "read_logs")
	if changed := f.digest(); changed == before {
		t.Fatal("another policy member did not change the input digest")
	}
	// the whole-file digest stays the record's policyDigest (LC-086)
	if f.policy.InputBinding() == f.policy.Digest {
		t.Fatal("the binding must not be the file digest")
	}
}

func TestPurgeAgainReadsNoVolumeUnderTheLock(t *testing.T) { // D3
	f := newSvc(t, "minimal")
	name := HomeVolumeName(f.root, f.config)
	f.box.volumes[name] = true
	f.addContainer(cid("c1"), "exited", f.homeMount())
	f.record(contract.StartEnvironment, "succeeded", map[string]any{"retainedData": []string{"volume:" + name}})
	digest := f.digest()
	purge := func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), digest, true, name
	}
	wantOutcome(t, f.run(contract.RemoveEnvironment, purge), contract.Succeeded, "")
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, purge)
	wantOutcome(t, res, contract.NoChange, "")
	var got []string
	for _, c := range f.calls() {
		got = append(got, strings.ReplaceAll(c, name, "NAME"))
	}
	// before the lock: ps and one volume inspect; under the lock: ps only
	mustEqual(t, got, []string{"docker ps -a -N --filter LBL=" + f.root, "docker volume inspect NAME", "docker ps -a -N --filter LBL=" + f.root})
}

func TestDefinitionRefusalCarriesTheInputDigest(t *testing.T) { // D5
	f := newSvc(t, "privileged")
	f.box.reset()
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeSensitiveRefused)
	if res.InputDigest == "" || len(res.Evidence) != 0 || len(f.box.callLines()) != 0 {
		t.Fatalf("calls %v %s", f.box.callLines(), mustJSON(res))
	}
	if !digestPattern.MatchString(res.InputDigest) {
		t.Fatalf("%q", res.InputDigest)
	}
}

func TestStopExitOneWithTheContainerGone(t *testing.T) { // D6, partialMatrix
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running")
	digest := f.digest()
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 3 && a[1] == "stop" {
			delete(f.box.containers, cid("c1"))
			return "", "x", 1, true
		}
		return f.hook(a)
	}
	res := f.run(contract.StopEnvironment, func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodeChildFailed)
	mustEqual(t, *res.CompletedEffects, []contract.Effect{})
	mustEqual(t, *res.UnknownEffects, []contract.Effect{{Resource: "container:" + cid("c1"), Action: "stop", Status: "unknown"}})
}

func TestRemoveAbsentWithAnotherContainerIsIdentityChanged(t *testing.T) { // D7(a), LC-122
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	digest := f.digest()
	yes := func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest }
	wantOutcome(t, f.run(contract.RemoveEnvironment, yes), contract.Succeeded, "")
	// a container with the same labels and a new ID appears
	f.addContainer(cid("c2"), "running", f.homeMount())
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.Refused, CodeIdentityChanged)
	for _, c := range f.calls() {
		if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") {
			t.Fatalf("effect %s", c)
		}
	}
	// a foreign container that the pre-lock listing did not show appears only
	// at the revalidation under the lock
	delete(f.box.containers, cid("c2"))
	listings := 0
	f.box.hook = func(a []string) (string, string, int, bool) {
		if len(a) > 2 && a[1] == "ps" && strings.Contains(strings.Join(a, " "), "label=devcontainer.local_folder") {
			listings++
			if listings == 2 {
				f.addContainer(cid("c2"), "running", f.homeMount())
			}
		}
		return f.hook(a)
	}
	res = f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.Refused, CodeIdentityChanged)
}

func TestAbsentContainerViewComesFromTheProvingRecord(t *testing.T) { // D8
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", f.homeMount())
	digest := f.digest()
	yes := func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest }
	first := f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, first, contract.Succeeded, "")
	f.box.reset()
	res := f.run(contract.RemoveEnvironment, yes)
	wantOutcome(t, res, contract.NoChange, "")
	view := dataMap(t, res)["resources"].([]any)[0].(map[string]any)
	if view["imageId"] != "sha256:"+strings.Repeat("e", 64) || view["state"] != "absent" {
		t.Fatalf("%v", view)
	}
	if names, _ := view["names"].([]any); len(names) != 1 || names[0] != "/lc-minimal" {
		t.Fatalf("%v", view)
	}
	_ = os.Remove
	_ = filepath.Join
}

func TestReplayMakesNoChildCall(t *testing.T) { // P12, LC-107
	f := newSvc(t, "minimal")
	req := f.req(contract.BuildEnvironment, nil)
	first := f.svc.Execute(context.Background(), req)
	wantOutcome(t, first, contract.Succeeded, "")
	f.box.reset()
	again := f.svc.Execute(context.Background(), req)
	wantOutcome(t, again, contract.Succeeded, "")
	if calls := f.box.callLines(); len(calls) != 0 {
		t.Fatalf("calls for a replayed request: %v", calls)
	}
	if !hasString(again.Warnings, warningReplayed) {
		t.Fatalf("%v", again.Warnings)
	}
	// the same ID with other content is still request_id_reused
	other := req
	other.NoCache = true
	f.box.reset()
	wantOutcome(t, f.svc.Execute(context.Background(), other), contract.Refused, CodeRequestIDReused)
	if len(f.box.callLines()) != 0 {
		t.Fatalf("%v", f.box.callLines())
	}
}

func TestSourcePathEvidenceDropsOnlyDotElements(t *testing.T) { // P13, D12
	f := newSvc(t, "minimal")
	for given, want := range map[string]bool{".": false, "./": false, "./.": false, "./sub/..": true, "../x": true} {
		res := f.run(contract.InspectEnvironment, func(r *Request) {
			r.SourceProject, r.SourceBase, r.ProjectRoot = given, f.root, f.root
		})
		if got := len(res.Evidence) == 1 && res.Evidence[0] == "source-path:"+given; got != want {
			t.Fatalf("%q: evidence %v", given, res.Evidence)
		}
	}
}

func TestCancelledUpNamesTheCreatedContainer(t *testing.T) { // P14, LC-182, r13
	g := newSvc(t, "minimal")
	ctx, cancel := context.WithCancel(context.Background())
	g.box.hook = func(a []string) (string, string, int, bool) {
		if a[0] == "devcontainer" && len(a) > 1 && a[1] == "up" {
			g.addContainer(cid("c1"), "running", g.homeMount())
			cancel()
			return "", "", 0, true
		}
		return g.hook(a)
	}
	res := g.svc.Execute(ctx, g.req(contract.StartEnvironment, nil))
	wantOutcome(t, res, contract.Partial, CodeCancelled)
	if res.Target == nil || res.Target.ResourceID != cid("c1") {
		t.Fatalf("%s", mustJSON(res))
	}
}

func TestComposeParseRefusalCarriesTheInputDigest(t *testing.T) { // P15, D5, r38
	f := newSvc(t, "compose-name-interpolated")
	f.box.reset()
	res := f.run(contract.StartEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
	if !digestPattern.MatchString(res.InputDigest) || len(res.Evidence) != 0 || len(f.box.callLines()) != 0 {
		t.Fatalf("calls %v %s", f.box.callLines(), mustJSON(res))
	}
}

// Verification round 1, P-B1: the top-level volumes, secrets and configs are
// merged across the Compose files before the services are classified.
func composeGate(t *testing.T, files map[string]string, order ...string) (*Definition, string, Gate) {
	t.Helper()
	root := composeRoot(t, files, order...)
	def, code := loadCode(t, root)
	if def == nil {
		return nil, code, Gate{}
	}
	gate, err := def.Gate(Protected{})
	if err != nil {
		t.Fatal(err)
	}
	return def, "", gate
}

func TestTopLevelVolumeInAnotherFileIsClassified(t *testing.T) {
	for name, files := range map[string]map[string]string{
		"definition in the second file": {
			".devcontainer/compose.yaml":       appBase + "    volumes: ['data:/d']\n",
			".devcontainer/compose.local.yaml": "volumes:\n  data:\n    driver_opts: {type: none, o: bind, device: /}\n",
		},
		"definition in the first file": {
			".devcontainer/compose.yaml":       appBase + "volumes:\n  data:\n    driver_opts: {type: none, o: bind, device: /}\n",
			".devcontainer/compose.local.yaml": "services:\n  app:\n    volumes: ['data:/d']\n",
		},
		"external volume": {
			".devcontainer/compose.yaml": appBase + "    volumes: ['data:/d']\nvolumes:\n  data:\n    external: true\n    name: aibox-home-other\n",
		},
	} {
		def, code, gate := composeGate(t, files, "compose.yaml", "compose.local.yaml")
		if name == "external volume" {
			def, code, gate = composeGate(t, files, "compose.yaml")
		}
		if def == nil || !gate.NeedsApproval || !strings.Contains(strings.Join(def.ClassificationStrings(), " "), "named_volume_mount:sensitive") {
			t.Fatalf("%s: %v %s %+v", name, def, code, gate)
		}
	}
}

func TestSecretInAnotherFileIsClassified(t *testing.T) {
	def, code, gate := composeGate(t, map[string]string{
		".devcontainer/compose.yaml":       appBase + "    secrets: [s]\n",
		".devcontainer/compose.local.yaml": "secrets:\n  s:\n    file: /etc/shadow\n",
	}, "compose.yaml", "compose.local.yaml")
	if def == nil || !gate.NeedsApproval || !strings.Contains(strings.Join(def.ClassificationStrings(), " "), "bind_mount:sensitive") {
		t.Fatalf("%v %s %+v", def, code, gate)
	}
}

func TestUnresolvedTopLevelReferenceIsRefused(t *testing.T) {
	for name, y := range map[string]string{
		"secret": appBase + "    secrets: [s]\n",
		"config": appBase + "    configs: [c]\n",
		"volume": appBase + "    volumes: ['data:/d']\n",
	} {
		_, code, _ := composeGate(t, map[string]string{".devcontainer/compose.yaml": y}, "compose.yaml")
		if code != CodeUnsupportedDefinition {
			t.Fatalf("%s: %q", name, code)
		}
	}
}

func TestPolicyParentSymlinkIsResolved(t *testing.T) { // P-N1, LC-080
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	shared := filepath.Join(base, "shared")
	real := filepath.Join(shared, "cfg")
	for _, d := range []string{shared, real} {
		if err := os.Mkdir(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	link := filepath.Join(base, "link")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	data := `{"schemaVersion":"aibox.operator-policy/v1","principal":"p","allowedRoots":[],"executables":{"devcontainer":"/a","runtime":"/b"},"runtimeContexts":[],"operations":[],"grants":[]}`
	if err := os.WriteFile(filepath.Join(real, "policy.json"), []byte(data), 0o600); err != nil {
		t.Fatal(err)
	}
	via := filepath.Join(link, "policy.json")
	// the real ancestors are checked: a group-writable real parent is refused
	if err := os.Chmod(shared, 0o777); err != nil {
		t.Fatal(err)
	}
	_, err = LoadPolicy(via, "p")
	if err == nil || !strings.Contains(err.Error(), "parent directory") {
		t.Fatalf("a writable real ancestor behind a link: %v", err)
	}
}

func writePolicyText(t *testing.T, text string) string {
	t.Helper()
	dir, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "policy.json")
	if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

// B1 of environment-lifecycle@v2: the binding digest is SHA-256 of the JCS
// (RFC 8785) bytes of the policy as parsed, without grants.
func TestPolicyBindingIsJCS(t *testing.T) {
	// the path holds U+2028 and the control character U+0001, a quote and a
	// backslash; members are written out of order and with a grant
	text := `{"grants":[],"operations":["build_environment"],"schemaVersion":"aibox.operator-policy/v1","principal":"p",` +
		`"runtimeContexts":[],"executables":{"runtime":"/b","devcontainer":"/a"},` +
		`"allowedRoots":["/a b\u0001c\"d\\e\u007f<>&\n"]}`
	policy, err := LoadPolicy(writePolicyText(t, text), "p")
	if err != nil {
		t.Fatal(err)
	}
	want := `{"allowedRoots":["/a` + " " + `b\u0001c\"d\\e` + "\u007f" + `<>&\n"],"executables":{"devcontainer":"/a","runtime":"/b"},` +
		`"operations":["build_environment"],"principal":"p","runtimeContexts":[],"schemaVersion":"aibox.operator-policy/v1"}`
	sum := sha256.Sum256([]byte(want))
	if got := "sha256:" + hex.EncodeToString(sum[:]); policy.InputBinding() != got {
		t.Fatalf("binding %s, want %s", policy.InputBinding(), got)
	}
	// the typed document gives the same digest (a Policy built in code)
	typed := &Policy{PolicyDocument: policy.PolicyDocument, Digest: policy.Digest}
	if typed.InputBinding() != policy.InputBinding() {
		t.Fatal("the typed document hashes differently")
	}
	// JCS details: UTF-16 key order and the string escapes
	got, err := jcs(map[string]any{"\U0001F600": true, "ﬁ": nil, "a\tb": "\x1f\b\f\r"})
	if err != nil {
		t.Fatal(err)
	}
	if string(got) != "{\"a\\tb\":\"\\u001f\\b\\f\\r\",\"\U0001F600\":true,\"ﬁ\":null}" {
		t.Fatalf("%s", got)
	}
	for in, want := range map[float64]string{1: "1", 0.5: "0.5", 1e21: "1e+21", 1e-7: "1e-7", 123456789: "123456789", -2.5: "-2.5"} {
		if got := jcsNumber(in); got != want {
			t.Fatalf("%v: %s", in, got)
		}
	}
}

func TestPolicyRefusesWhatATypedDecoderWouldRepair(t *testing.T) {
	base := func(extra string) string {
		return `{"schemaVersion":"aibox.operator-policy/v1","principal":"p","allowedRoots":["/r"],"executables":{"devcontainer":"/a","runtime":"/b"},` +
			`"runtimeContexts":[],"operations":[],"grants":[]` + extra + `}`
	}
	if _, err := LoadPolicy(writePolicyText(t, base("")), "p"); err != nil {
		t.Fatal(err)
	}
	for name, text := range map[string]string{
		"duplicate member":      strings.Replace(base(""), `"principal":"p",`, `"principal":"p","principal":"p",`, 1),
		"member differing case": base(`,"Principal":"p"`),
		"nested duplicate":      strings.Replace(base(""), `"runtime":"/b"`, `"runtime":"/b","runtime":"/c"`, 1),
		"invalid UTF-8":         strings.Replace(base(""), `"/r"`, "\"/r\xff\"", 1),
	} {
		if _, err := LoadPolicy(writePolicyText(t, text), "p"); err == nil {
			t.Fatalf("%s was accepted", name)
		}
	}
}

func TestComposeVolumeNameIsSensitive(t *testing.T) { // B3
	def, code, gate := composeGate(t, map[string]string{
		".devcontainer/compose.yaml": appBase + "    volumes: ['data:/d']\nvolumes:\n  data:\n    name: some-other-volume\n",
	}, "compose.yaml")
	if def == nil || !gate.NeedsApproval || !strings.Contains(strings.Join(def.ClassificationStrings(), " "), "named_volume_mount:sensitive") {
		t.Fatalf("%v %s %+v", def, code, gate)
	}
}

func TestForeignHomeVolumeIsSensitive(t *testing.T) { // B3
	foreign := "aibox-home-" + strings.Repeat("a", 52)
	// Compose: another environment's home volume as a source
	def, code, gate := composeGate(t, map[string]string{
		".devcontainer/compose.yaml": appBase + "    volumes: ['" + foreign + ":/h']\nvolumes:\n  " + foreign + ":\n",
	}, "compose.yaml")
	if def == nil || !gate.NeedsApproval {
		t.Fatalf("compose %v %s %+v", def, code, gate)
	}
	// every native volume source: mounts (both syntaxes), runArgs -v, --volume
	// and --mount, and workspaceMount; the real entry is sensitive (P-R2-2)
	for name, members := range map[string]string{
		"mounts string":  `"mounts": ["source=` + foreign + `,target=/h,type=volume"]`,
		"mounts object":  `"mounts": [{"type":"volume","source":"` + foreign + `","target":"/h"}]`,
		"runArgs -v":     `"mounts": [], "runArgs": ["-v", "` + foreign + `:/h"]`,
		"runArgs volume": `"mounts": [], "runArgs": ["--volume=` + foreign + `:/h"]`,
		"runArgs mount":  `"mounts": [], "runArgs": ["--mount", "type=volume,source=` + foreign + `,target=/h"]`,
		"workspaceMount": `"mounts": [], "workspaceMount": "type=volume,source=` + foreign + `,target=/workspaces/x"`,
	} {
		f := newSvc(t, "minimal")
		cfg, _ := os.ReadFile(f.config)
		text := strings.Replace(string(cfg), `"mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]`, members, 1)
		if text == string(cfg) {
			t.Fatal("the mounts line of the example changed")
		}
		if err := os.WriteFile(f.config, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
		d, err := LoadDefinition(f.root, nil)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		gate, err := d.Gate(Protected{})
		if err != nil || !gate.NeedsApproval {
			t.Fatalf("%s: %v %v %+v", name, d.ClassificationStrings(), err, gate)
		}
		mustEqual(t, d.ClassificationStrings(), []string{"named_volume_mount:sensitive"})
		for _, e := range d.Classification {
			if e.Target == "/mnt" {
				t.Fatalf("%s: a synthesized entry", name)
			}
		}
	}
	// the same form with the own home volume is ordinary
	f0 := newSvc(t, "minimal")
	cfg0, _ := os.ReadFile(f0.config)
	own0 := strings.Replace(string(cfg0), `"mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]`, `"mounts": [], "runArgs": ["-v", "`+HomeVolumeName(f0.root, f0.config)+`:/h"]`, 1)
	if err := os.WriteFile(f0.config, []byte(own0), 0o644); err != nil {
		t.Fatal(err)
	}
	d0, err := LoadDefinition(f0.root, nil)
	if err != nil {
		t.Fatal(err)
	}
	mustEqual(t, d0.ClassificationStrings(), []string{"named_volume_mount:ordinary"})
	// the environment's own computed home volume is ordinary, in Compose and natively
	f := newSvc(t, "minimal")
	own := HomeVolumeName(f.root, f.config)
	if foreignHomeVolume(own, f.root) || foreignHomeVolume("aibox-home-lc", f.root) || !foreignHomeVolume(foreign, f.root) {
		t.Fatal("foreignHomeVolume")
	}
}

func TestStatusOfARefusedDefinitionIsRefused(t *testing.T) { // F-N3
	f := newSvc(t, "compose-name-interpolated")
	res := f.run(contract.InspectEnvironment, nil)
	wantOutcome(t, res, contract.Refused, CodeUnsupportedDefinition)
}

func TestPolicyRefusesLoneSurrogatesAndInexactNames(t *testing.T) { // R2-B2, P-R2-1
	good := `{"schemaVersion":"aibox.operator-policy/v1","principal":"p","allowedRoots":["/r"],"executables":{"devcontainer":"/a","runtime":"/b"},"runtimeContexts":[],"operations":[],"grants":[]}`
	if _, err := LoadPolicy(writePolicyText(t, good), "p"); err != nil {
		t.Fatal(err)
	}
	// a valid pair is fine; an escaped backslash before u is not an escape
	for name, text := range map[string]string{
		"pair":           strings.Replace(good, `"/r"`, `"/r😀"`, 1),
		"escaped u text": strings.Replace(good, `"/r"`, `"/r\\ud800"`, 1),
	} {
		if _, err := LoadPolicy(writePolicyText(t, text), "p"); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
	}
	for name, text := range map[string]string{
		"lone high":              strings.Replace(good, `"/r"`, `"/r\ud800"`, 1),
		"lone low":               strings.Replace(good, `"/r"`, `"/r\udc00x"`, 1),
		"high then other escape": strings.Replace(good, `"/r"`, `"/r\ud800A"`, 1),
		"in a member name":       strings.Replace(good, `"principal"`, `"princip\ud800al"`, 1),
		"upper case name":        strings.Replace(good, `"principal"`, `"PRINCIPAL"`, 1),
		"long s name":            strings.Replace(good, `"schemaVersion"`, `"ſchemaVersion"`, 1),
		"nested case name":       strings.Replace(good, `"devcontainer"`, `"Devcontainer"`, 1),
		"unknown name":           strings.Replace(good, `"grants":[]`, `"grants":[],"extra":1`, 1),
	} {
		if _, err := LoadPolicy(writePolicyText(t, text), "p"); err == nil {
			t.Fatalf("%s was accepted", name)
		}
	}
}

const specPolicy = "../../docs/specs/environment-lifecycle/v5/fixtures/policy"

// The vector of the spec: the binding digest of a policy with U+2028, U+0001
// and a tab in a path (EL-1).
func TestPolicyBindingVector(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join(specPolicy, "binding-digest.vector.json"))
	if err != nil {
		t.Fatal(err)
	}
	var vector struct {
		Policy        json.RawMessage `json:"policy"`
		JCSHex        string          `json:"jcsHex"`
		BindingDigest string          `json:"bindingDigest"`
	}
	if err := json.Unmarshal(raw, &vector); err != nil {
		t.Fatal(err)
	}
	policy, err := LoadPolicy(writePolicyText(t, string(vector.Policy)), "operator")
	if err != nil {
		t.Fatal(err)
	}
	if got := policy.InputBinding(); got != vector.BindingDigest {
		t.Fatalf("binding %s, want %s", got, vector.BindingDigest)
	}
	parsed, err := parsePolicyValue(vector.Policy)
	if err != nil {
		t.Fatal(err)
	}
	object := parsed.(map[string]any)
	delete(object, "grants")
	canonical, err := jcs(object)
	if err != nil || hex.EncodeToString(canonical) != vector.JCSHex {
		t.Fatalf("%s %v", canonical, err)
	}
	// the typed document gives the same digest
	typed := &Policy{PolicyDocument: policy.PolicyDocument, Digest: policy.Digest}
	if typed.InputBinding() != vector.BindingDigest {
		t.Fatal("the typed document hashes differently")
	}
}

// Every case of invalid.json whose rule a bare load can check is refused.
func TestInvalidPolicyFixturesAreRefused(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join(specPolicy, "invalid.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name     string          `json:"name"`
		Rule     string          `json:"rule"`
		Document json.RawMessage `json:"document"`
		FileMode string          `json:"fileMode"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	// the cases that a bare load (path, principal) cannot decide: they need the
	// project, the request or the operator's fakes
	needsRequest := map[string]bool{"podman-kind-accepted-by-schema": true, "root-outside-allowed-roots": true,
		"operation-not-listed": true, "unknown-runtime-context": true, "inside-the-project": true,
		"executable-inside-the-project": true, "owned-by-another-user": true}
	checked := 0
	for _, c := range cases {
		if needsRequest[c.Name] {
			continue
		}
		path := writePolicyText(t, string(c.Document))
		if c.FileMode != "" {
			mode, err := strconv.ParseUint(c.FileMode, 8, 32)
			if err != nil {
				t.Fatal(err)
			}
			if err := os.Chmod(path, os.FileMode(mode)); err != nil {
				t.Fatal(err)
			}
		}
		if _, err := LoadPolicy(path, "operator"); err == nil {
			t.Errorf("%s (%s) was loaded", c.Name, c.Rule)
		}
		checked++
	}
	if checked < 13 {
		t.Fatalf("only %d cases checked", checked)
	}
	// the valid fixture still loads
	valid, err := os.ReadFile(filepath.Join(specPolicy, "operator-policy.valid.json"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := LoadPolicy(writePolicyText(t, string(valid)), "operator"); err != nil {
		t.Fatalf("valid fixture: %v", err)
	}
}
