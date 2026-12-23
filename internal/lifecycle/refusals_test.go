package lifecycle

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// LC-143: what aibox finds after it removed a member is partial with
// postcondition_failed, never a refusal.
func TestForeignWriterAfterTheRemovalIsPartial(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited")
	digest := f.digest()
	inner := f.box.hook
	f.box.hook = func(a []string) (string, string, int, bool) {
		if strings.HasPrefix(strings.Join(a, " "), "docker rm ") {
			f.box.add(&fakeContainer{ID: cid("d1"), Status: "running", Labels: map[string]string{},
				Mounts: []Mount{{Type: "bind", Source: f.root, Destination: "/w"}}})
		}
		return inner(a)
	}
	res := f.run(contract.RebuildEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	if len(*res.CompletedEffects) == 0 || !strings.Contains(res.Error.Message, cid("d1")) {
		t.Fatalf("%s", mustJSON(res))
	}
	checkErrorTable(t, f, res)
}

// errors.codes: internal_error is failed, also where a read of the check of a
// stopped container fails under the lock.
func TestUnreadableVolumeOfAStoppedContainerIsFailed(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited", Mount{Type: "volume", Name: "other", Destination: "/data"})
	f.box.fail["docker volume inspect other"] = 1
	digest := f.digest()
	res := f.run(contract.StartEnvironment, func(r *Request) { r.Yes, r.ExpectedInputDigest = true, digest })
	wantOutcome(t, res, contract.Failed, CodeInternal)
	checkErrorTable(t, f, res)
}

// LC-374: a container that is gone between the listing and its inspection
// counts as not running; any other failed inspection is a refusal. The engine
// answer alone proves it: no further call is made.
func TestContainerGoneBeforeItsInspection(t *testing.T) {
	gone := cid("d1")
	for stderr, want := range map[string]string{
		"Error: No such container: " + gone:                "",
		"error during connect: the daemon does not answer": CodeUnsupportedState,
	} {
		f := newSvc(t, "minimal")
		inner := f.box.hook
		f.box.hook = func(a []string) (string, string, int, bool) {
			switch line := strings.Join(a, " "); {
			case line == "docker ps --no-trunc --format {{.ID}}":
				return gone + "\n", "", 0, true
			case line == "docker inspect --type container "+gone:
				return "", stderr, 1, true
			case strings.Contains(line, "id="+gone) && want == "":
				return "", "unexpected argv", 125, true
			case strings.Contains(line, "id="+gone):
				return gone + "\n", "", 0, true
			}
			return inner(a)
		}
		res := f.run(contract.BuildEnvironment, nil)
		got := ""
		if res.Error != nil {
			got = res.Error.Code
		}
		if got != want {
			t.Errorf("%q: code %q, want %q: %s", stderr, got, want, mustJSON(res))
		}
	}
}

// LC-362, J-LC-44 step 5: a lock directory inside the project root is
// invalid_input, although the workspace mount holds it too (LC-366).
func TestLockDirectoryInsideTheRootIsInvalidInput(t *testing.T) {
	for _, op := range []contract.Operation{contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment} {
		f := newSvc(t, "minimal")
		f.cfg.LockDir = filepath.Join(f.root, "state", "locks")
		if err := os.MkdirAll(f.cfg.LockDir, 0o700); err != nil {
			t.Fatal(err)
		}
		f.svc = New(f.cfg)
		f.addContainer(cid("c1"), "exited")
		digest := f.digest()
		f.box.reset()
		res := f.run(op, func(r *Request) {
			r.Yes, r.ExpectedInputDigest = true, digest
			if op == contract.RebuildEnvironment {
				r.ResourceID = cid("c1")
			}
		})
		wantOutcome(t, res, contract.Failed, CodeInvalidInput)
		for _, c := range f.calls() {
			for _, verb := range []string{"read-configuration", "devcontainer up", "devcontainer build"} {
				if strings.Contains(c, verb) {
					t.Errorf("%s ran %q", op, c)
				}
			}
		}
	}
}

// expectedMounts: a volume that the accepted classification holds, the home
// volume among them, is allowed without a look at its driver.
func TestHomeVolumeIsNotInspectedByUpAndRebuild(t *testing.T) {
	f := newSvc(t, "minimal")
	noVolumeInspect := func() {
		t.Helper()
		for _, c := range f.calls() {
			if strings.HasPrefix(c, "docker volume inspect") {
				t.Errorf("unexpected call %q", c)
			}
		}
		f.box.reset()
	}
	res := f.run(contract.StartEnvironment, nil) // creates
	wantOutcome(t, res, contract.Succeeded, "")
	noVolumeInspect()
	// an engine reports the workspace bind, by which the member is a writer
	// without a look at its volumes (LC-370)
	created := f.box.containers[f.upID]
	created.Mounts = append(created.Mounts, Mount{Type: "bind", Source: f.root, Destination: "/workspaces/project"})
	f.box.containers[f.upID].Status = "exited"
	res = f.run(contract.StartEnvironment, nil) // starts
	wantOutcome(t, res, contract.Succeeded, "")
	noVolumeInspect()
	digest := f.digest()
	f.box.reset()
	old := f.upID
	f.upID = cid("c2")
	res = f.run(contract.RebuildEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, old, digest })
	wantOutcome(t, res, contract.Succeeded, "")
	noVolumeInspect()
}

// r45: where only the unpause failed, the built image is still a change.
func TestFailedUnpauseKeepsTheBuiltImageInChangedResources(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "running", Mount{Type: "bind", Source: f.root, Destination: "/w"})
	f.box.fail["docker unpause"] = 1
	digest := f.digest()
	res := f.run(contract.BuildEnvironment, func(r *Request) { r.Yes, r.ExpectedInputDigest = true, digest })
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	mustEqual(t, res.ChangedResources, []string{"image:" + imgNew})
}

// LC-143: what a partial rebuild removed and built is named as changed.
func TestPartialRebuildNamesWhatChanged(t *testing.T) {
	f := newSvc(t, "minimal")
	f.addContainer(cid("c1"), "exited")
	digest := f.digest()
	f.upCreates = false
	res := f.run(contract.RebuildEnvironment, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest })
	wantOutcome(t, res, contract.Partial, CodePostcondition)
	mustEqual(t, res.ChangedResources, []string{"container:" + cid("c1"), "image:" + imgNew})
}
