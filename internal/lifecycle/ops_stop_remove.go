package lifecycle

import (
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// target is the set of containers that an operation acts on, proven under the
// lock (LC-008, LC-140, LC-355).
type target struct {
	// containers are the owned containers, the primary first.
	containers []*Container
	// primaryAbsent is true where the primary does not exist; containers then
	// holds the recorded members that still exist (Compose, LC-355).
	primaryAbsent bool
}

// resolve checks the request's ID against the discovery under the lock.
// A refusal here leaves a refused record (LC-103).
func (f *flow) resolve() (*target, *contract.Result) {
	primary := f.disc.Primary()
	if primary != nil {
		if primary.ID != f.req.ResourceID {
			return nil, f.fail(CodeIdentityChanged, contract.Refused, "The container named by the request is not the container that carries the labels of this workspace; nothing was changed.")
		}
		f.targetID = primary.ID
		return &target{containers: ownedContainers(f.disc)}, nil
	}
	t := &target{primaryAbsent: true}
	if f.def.Compose != nil {
		for _, member := range LatestMembers(f.records) {
			if member.ID == f.req.ResourceID || member.Role != "sidecar" {
				continue
			}
			c, err := f.rt.Recheck(f.ctx, f.envSpec, member.ID, false)
			if err == nil {
				t.containers = append(t.containers, c)
			}
		}
	}
	return t, nil
}

func stateOverride(changed map[string]string) func(*Container) string {
	return func(c *Container) string {
		if s, ok := changed[c.ID]; ok {
			return s
		}
		return c.State
	}
}

// doStop is LC-137, LC-140 and LC-341.
func (f *flow) doStop() *contract.Result {
	t, res := f.resolve()
	if res != nil {
		return res
	}
	if len(t.containers) == 0 {
		return f.fail(CodeIdentityChanged, contract.Refused, "No container of this environment exists; nothing was stopped (LC-140).")
	}
	primary := f.disc.Primary()
	previous := StateStopped
	changed := map[string]string{}
	var ids []string
	for _, c := range t.containers {
		if !c.Running {
			continue
		}
		if res := f.stopMember(c); res != nil {
			return res
		}
		changed[c.ID] = StateStopped
		ids = append(ids, "container:"+c.ID)
	}
	if len(ids) > 0 {
		previous = StateRunning
	}
	data := stopData{
		Resources:     environmentResources(f.disc, stateOverride(changed), false),
		RetainedData:  f.retainedFor(t.containers, true),
		PreviousState: previous,
		Compose:       f.composeView(f.disc, stateOverride(changed)),
	}
	if primary == nil {
		data.Resources = recordedViews(t.containers, stateOverride(changed))
	}
	outcome := contract.Succeeded
	if len(ids) == 0 {
		outcome = contract.NoChange
	}
	f.m.Journal.SetResources(f.recordResources(f.disc))
	return f.ok(outcome, data, ids)
}

func recordedViews(containers []*Container, stateOf func(*Container) string) []ResourceView {
	out := []ResourceView{}
	for _, c := range containers {
		out = append(out, containerView(c, "sidecar", true, stateOf(c)))
	}
	return out
}

// removeAll stops every running container and removes every container, in the
// order of LC-342, and returns the IDs of the removed containers.
func (f *flow) removeAll(containers []*Container) (removed []string, res *contract.Result) {
	for _, c := range containers {
		if c.Running {
			if res := f.stopMember(c); res != nil {
				return removed, res
			}
		}
	}
	for _, c := range containers {
		if res := f.removeMember(c); res != nil {
			return removed, res
		}
		removed = append(removed, c.ID)
	}
	return removed, nil
}

// doRemove is LC-138, LC-139, LC-141, LC-310 to LC-315 and LC-342.
func (f *flow) doRemove() *contract.Result {
	t, res := f.resolve()
	if res != nil {
		return res
	}
	if f.req.PurgeHome {
		if err := f.proveHome(); err != nil {
			return f.fromError(err)
		}
	}
	primary := f.disc.Primary()
	if primary == nil {
		return f.removeAbsent(t)
	}
	previous := primary.State
	gone := map[string]string{}
	for _, c := range t.containers {
		gone[c.ID] = StateAbsent
	}
	removed, res := f.removeAll(t.containers)
	if res != nil {
		return res
	}
	retained := f.retainedFor(t.containers, true)
	changed := make([]string, 0, len(removed)+1)
	for _, id := range removed {
		changed = append(changed, "container:"+id)
	}
	purged := []string{}
	if f.req.PurgeHome {
		var res *contract.Result
		purged, retained, res = f.purgeVolume(retained)
		if res != nil {
			return res
		}
		for _, p := range purged {
			changed = append(changed, p)
		}
	}
	data := removeData{
		Resources:     environmentResources(f.disc, stateOverride(gone), false),
		RetainedData:  retained,
		PreviousState: previous,
		Purged:        purged,
		Compose:       f.composeView(f.disc, stateOverride(gone)),
	}
	f.m.Journal.SetResources(f.recordResources(f.disc))
	return f.ok(contract.Succeeded, data, changed)
}

// removeAbsent is the case of LC-139, LC-315, LC-342 and LC-355: the primary
// does not exist. Recorded members that still exist are removed; where none
// is left, `no_change` needs the proof of an earlier record.
func (f *flow) removeAbsent(t *target) *contract.Result {
	purged := []string{}
	changed := []string{}
	if len(t.containers) == 0 && !RemovedByRecord(f.records, f.req.ResourceID) {
		return f.fail(CodeIdentityChanged, contract.Refused, "The container named by the request does not exist and no record proves that aibox removed it.")
	}
	f.targetID = f.req.ResourceID
	retained := []string{}
	if len(t.containers) > 0 {
		retained = f.retainedFor(t.containers, true)
		removed, res := f.removeAll(t.containers)
		if res != nil {
			return res
		}
		for _, id := range removed {
			changed = append(changed, "container:"+id)
		}
	}
	if f.req.PurgeHome {
		vol, err := f.rt.InspectVolume(f.ctx, f.req.HomeVolume)
		if err != nil {
			return f.stepError(err)
		}
		if vol != nil {
			var res *contract.Result
			purged, retained, res = f.purgeVolume(retained)
			if res != nil {
				return res
			}
			changed = append(changed, purged...)
		}
	}
	outcome := contract.NoChange
	if len(changed) > 0 {
		outcome = contract.Succeeded
	}
	data := removeData{Resources: absentViews(f.records, f.req.ResourceID), RetainedData: retained, PreviousState: StateAbsent, Purged: purged}
	return f.ok(outcome, data, changed)
}

// absentViews lists the recorded containers of the environment as absent, the
// requested primary first (LC-342, LC-355).
func absentViews(records []operation.OperationRecord, id string) []ResourceView {
	out := []ResourceView{{Kind: "container", ID: id, Role: "primary", State: StateAbsent, Owned: true}}
	for _, member := range LatestMembers(records) {
		if member.ID != id {
			out = append(out, ResourceView{Kind: "container", ID: member.ID, Role: "sidecar", State: StateAbsent, Owned: true})
		}
	}
	return out
}
