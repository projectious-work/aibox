package lifecycle

import (
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// LC-355, scenario s26: with the primary absent, stop and remove accept the ID
// of the recorded primary only; with any other ID, or no record, nothing is
// changed.
func TestAbsentPrimaryAcceptsOnlyTheRecordedPrimary(t *testing.T) {
	for _, recorded := range []bool{true, false} {
		for _, id := range []string{cid("d9"), cid("c2"), cid("c1")} {
			for _, op := range []contract.Operation{contract.StopEnvironment, contract.RemoveEnvironment} {
				f := newSvc(t, "compose")
				f.composeContainer(cid("c2"), "db", "running", false, f.project())
				digest := f.digest()
				if recorded {
					j, err := OpenJournal(f.store, func() Header {
						h := header("lc-rec-s26", contract.StartEnvironment)
						h.ProjectRoot, h.ConfigPath = f.root, f.config
						return h
					}(), newClock().now)
					if err != nil {
						t.Fatal(err)
					}
					if err := j.Authorize(); err != nil {
						t.Fatal(err)
					}
					j.SetResources([]operation.Resource{
						{Kind: "container", ID: cid("c1"), Role: "primary", State: StateRunning, Owned: true},
						{Kind: "container", ID: cid("c2"), Role: "sidecar", State: StateRunning, Owned: true},
					})
					if err := j.Finish(resultFor("lc-rec-s26", contract.StartEnvironment, contract.Succeeded)); err != nil {
						t.Fatal(err)
					}
				}
				f.box.reset()
				res := f.run(op, func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, id, digest })
				if recorded && id == cid("c1") { // s26, the accepted case
					wantOutcome(t, res, contract.Succeeded, "")
					continue
				}
				if res.Outcome != contract.Refused || res.Error.Code != CodeIdentityChanged {
					t.Errorf("record %v, %s %s: %s", recorded, op, id[:2], mustJSON(res))
				}
				for _, c := range f.calls() {
					if strings.HasPrefix(c, "docker stop") || strings.HasPrefix(c, "docker rm") {
						t.Errorf("record %v, %s %s: mutating call %q", recorded, op, id[:2], c)
					}
				}
			}
		}
	}
}
