package lifecycle

import (
	"sort"

	"github.com/projectious-work/aibox/internal/contract"
)

func (f *flow) buildOptions(noCache bool) BuildOptions {
	return BuildOptions{NoCache: noCache, FrozenLockfile: f.req.FrozenLockfile, Compose: f.def.Compose != nil}
}

// doBuild is LC-130 and LC-131: the delegated build, then `image inspect` of
// every reported image. It never touches a container.
func (f *flow) doBuild() *contract.Result {
	j := f.m.Journal
	if res := f.listProject(); res != nil {
		return res
	}
	if res := f.reauthorize(); res != nil {
		return res
	}
	if err := f.freeze(true); err != nil {
		return f.stepError(err)
	}
	if res := f.revalidate(); res != nil {
		return res
	}
	before, err := f.rt.ImageIDs(f.ctx)
	if err != nil {
		return f.stepError(err)
	}
	f.imagesBefore = before
	if err := j.WriteAhead("image:unresolved", "build"); err != nil {
		return f.stepError(err)
	}
	if err := j.Delegating(); err != nil {
		return f.stepError(err)
	}
	out, runErr := f.rt.Build(f.ctx, f.buildOptions(f.req.NoCache))
	f.thaw()
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	if runErr != nil {
		return f.buildFailed("devcontainer build", runErr, before)
	}
	images, res := f.inspectImages(out.ImageNames)
	if res != nil {
		return res
	}
	if len(images) == 0 {
		return f.partial(CodePostcondition, "devcontainer build exited 0 but reported no image that can be inspected.")
	}
	f.builtImages = newIDs(before, imageIDsOf(images))
	if err := j.Confirm("image:unresolved", "image:"+images[0].ID, "build", StepBuild); err != nil {
		return f.stepError(err)
	}
	var changed []string
	for _, id := range f.builtImages {
		changed = append(changed, "image:"+id)
	}
	return f.ok(contract.Succeeded, buildData{Images: images}, changed)
}

func imageIDsOf(images []ResourceView) []string {
	var ids []string
	for _, v := range images {
		ids = append(ids, v.ID)
	}
	return ids
}

// buildFailed is LC-015 for a build: failed where no new image is observed,
// partial where one is or the listing cannot be read.
func (f *flow) buildFailed(tool string, runErr error, before []string) *contract.Result {
	after, err := f.rt.ImageIDs(f.ctx)
	if err == nil {
		f.builtImages = newIDs(before, after)
	}
	if err == nil && len(f.builtImages) == 0 {
		if err := f.m.Journal.Drop("image:unresolved", "build"); err != nil {
			return f.stepError(err)
		}
		return f.fail(CodeChildFailed, contract.Failed, childFailure(tool, runErr)+" See the operation record "+f.req.RequestID+" and the events of this request.")
	}
	return f.partial(CodeChildFailed, childFailure(tool, runErr)+" An image may have been built.")
}

// inspectImages runs `image inspect` for every reference and groups the
// references by image ID, sorted by ID (LC-130).
func (f *flow) inspectImages(names []string) ([]ResourceView, *contract.Result) {
	byID := map[string]*ResourceView{}
	for _, name := range names {
		img, err := f.rt.InspectImage(f.ctx, name)
		if f.ctx.Err() != nil {
			return nil, f.interrupted(f.ctx.Err())
		}
		if err != nil || img == nil {
			continue
		}
		v, ok := byID[img.ID]
		if !ok {
			v = &ResourceView{Kind: "image", ID: img.ID, Role: "artifact", State: "built", Owned: false, Architecture: img.Architecture, OS: img.OS}
			byID[img.ID] = v
		}
		v.Names = append(v.Names, name)
	}
	out := make([]ResourceView, 0, len(byID))
	for _, v := range byID {
		sort.Strings(v.Names)
		out = append(out, *v)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out, nil
}

// runUp runs the delegated `up` for a creation (existing nil) or the start of
// an existing container, and confirms the postcondition by a new discovery
// (LC-132, LC-134, LC-162).
func (f *flow) runUp(existing *Container, noCache bool) (*Discovery, *contract.Result) {
	j := f.m.Journal
	resource := "container:unresolved"
	if existing != nil {
		resource = "container:" + existing.ID
	}
	if err := j.WriteAhead(resource, "up"); err != nil {
		return nil, f.stepError(err)
	}
	if err := j.Delegating(); err != nil {
		return nil, f.stepError(err)
	}
	out, runErr := f.rt.Up(f.ctx, f.buildOptions(noCache))
	if f.ctx.Err() != nil {
		return nil, f.interrupted(f.ctx.Err())
	}
	disc, err := f.rt.Discover(f.ctx, f.envSpec)
	if err != nil {
		if f.ctx.Err() != nil {
			return nil, f.interrupted(f.ctx.Err())
		}
		return nil, f.partial(CodePostcondition, "The environment cannot be discovered after up.")
	}
	primary := disc.Primary()
	occurred := primary != nil && (existing == nil || primary.Running)
	if primary != nil {
		if res := f.checkStarted(resource, disc); res != nil {
			return nil, res
		}
	}
	if runErr != nil {
		if !occurred && len(disc.Candidates) == 0 || existing != nil && primary != nil && !primary.Running {
			message := childFailure("devcontainer up", runErr) + " See the operation record " + f.req.RequestID + "."
			if completed, _ := j.Effects(); len(completed) > 0 {
				// earlier steps of this operation took effect (a rebuild after
				// stop and rm): the up stays unknown (LC-143, LC-160).
				return nil, f.partial(CodeChildFailed, message)
			}
			if err := j.Drop(resource, "up"); err != nil {
				return nil, f.stepError(err)
			}
			return nil, f.fail(CodeChildFailed, contract.Failed, message)
		}
		if primary != nil {
			if err := j.Confirm(resource, "container:"+primary.ID, "up", StepUp); err != nil {
				return nil, f.stepError(err)
			}
		}
		return nil, f.partial(CodeChildFailed, childFailure("devcontainer up", runErr))
	}
	switch {
	case primary == nil:
		return nil, f.partial(CodePostcondition, "devcontainer up exited 0 but no container with the labels of this workspace was found.")
	case len(disc.Candidates) != 1:
		return nil, f.partial(CodePostcondition, "devcontainer up exited 0 but the environment is not exactly one container.")
	}
	if err := j.Confirm(resource, "container:"+primary.ID, "up", StepUp); err != nil {
		return nil, f.stepError(err)
	}
	if !primary.Running || existing != nil && primary.ID != existing.ID || out.ContainerID != "" && out.ContainerID != primary.ID {
		return nil, f.partial(CodePostcondition, "devcontainer up exited 0 but the container is not the running container that up reported.")
	}
	return disc, nil
}

// listProject is LC-350 and LC-376: for a Compose environment without a
// primary, the members are found in the project listing.
func (f *flow) listProject() *contract.Result {
	if f.def.Compose == nil || f.disc.Primary() != nil {
		return nil
	}
	loose, err := f.rt.PreUpCheck(f.ctx, f.envSpec)
	if err != nil {
		return f.fromError(err)
	}
	f.loose = loose
	return nil
}

// checkStarted is LC-364 and LC-367: after up every member is inspected, and
// where one holds what is not allowed every running member is stopped and kept.
func (f *flow) checkStarted(resource string, disc *Discovery) *contract.Result {
	members := ownedContainers(disc)
	if f.def.Compose == nil {
		members = disc.Candidates
	}
	want := f.expectedMounts(f.containerFolder)
	problem := ""
	for _, c := range members {
		property, target, err := f.memberViolation(f.ctx, c, members, want)
		if f.ctx.Err() != nil {
			return f.interrupted(f.ctx.Err())
		}
		switch {
		case err != nil && target == "":
			problem = "a volume of a container cannot be inspected"
		case property != "":
			problem = "a container holds " + property + ", which aibox does not allow"
		case target != "":
			problem = "a container holds a mount at " + target + " that the definition does not allow"
		}
		if problem != "" {
			break
		}
	}
	if problem == "" {
		return nil
	}
	if primary := disc.Primary(); primary != nil {
		f.targetID = primary.ID
		if err := f.m.Journal.Confirm(resource, "container:"+primary.ID, "up", StepUp); err != nil {
			return f.stepError(err)
		}
	}
	for _, c := range members {
		if c.Running {
			if res := f.stopMember(c); res != nil {
				return res
			}
		}
	}
	return f.partial(CodePostcondition, "After up "+problem+". The containers are stopped and kept.")
}

// startResult builds the result of up from the discovery that proved it.
func (f *flow) startResult(outcome contract.Outcome, disc *Discovery, changed []string, rebuild *RebuildView) *contract.Result {
	primary := disc.Primary()
	f.targetID = primary.ID
	containers := ownedContainers(disc)
	for _, c := range containers {
		if c.Labels[LabelComposeSvc] != "" && !c.Running && c != primary {
			f.warnings = appendOnce(f.warnings, "member_not_running")
		}
	}
	data := startData{
		Resources:    environmentResources(disc, nil, true),
		RetainedData: f.retainedFor(containers, false),
		Rebuild:      rebuild,
		Compose:      f.composeView(disc, nil),
	}
	f.m.Journal.SetResources(f.recordResources(disc))
	return f.ok(outcome, data, changed)
}

// creationInput is LC-136 for the container.
func (f *flow) creationInput(id string) (string, bool) { return CreationInput(f.records, id) }

// doUp is LC-132 to LC-135 and LC-340.
func (f *flow) doUp() *contract.Result {
	if res := f.listProject(); res != nil {
		return res
	}
	primary := f.disc.Primary()
	if res := f.reauthorize(); res != nil {
		return res
	}
	if res := f.refuseUnknownState(f.members()); res != nil {
		return res
	}
	if primary != nil && primary.Running {
		recorded, known := f.creationInput(primary.ID)
		switch {
		case known && recorded != f.digest:
			return f.startResult(contract.RebuildRequired, f.disc, nil, &RebuildView{Reason: "input_changed_since_create", RecordedInputDigest: recorded, CurrentInputDigest: f.digest})
		case !known:
			f.warnings = appendOnce(f.warnings, "input_binding_unproven")
		}
		return f.startResult(contract.NoChange, f.disc, nil, nil)
	}
	if err := f.runningWriter(); err != nil {
		return f.fromError(err)
	}
	if err := f.checkStopped(); err != nil {
		return f.fromError(err)
	}
	if err := f.freeze(false); err != nil {
		return f.stepError(err)
	}
	if res := f.revalidate(); res != nil {
		return res
	}
	if primary == nil {
		if res := f.readConfiguration(); res != nil {
			return res
		}
		if res := f.revalidate(); res != nil {
			return res
		}
	}
	disc, res := f.runUp(primary, false)
	if res != nil {
		return res
	}
	id := disc.Primary().ID
	changed := []string{"container:" + id}
	if primary != nil {
		if recorded, known := f.creationInput(id); known && recorded != f.digest {
			return f.startResult(contract.RebuildRequired, disc, changed, &RebuildView{Reason: "input_changed_since_create", RecordedInputDigest: recorded, CurrentInputDigest: f.digest})
		} else if !known {
			f.warnings = appendOnce(f.warnings, "input_binding_unproven")
		}
	}
	return f.startResult(contract.Succeeded, disc, changed, nil)
}
