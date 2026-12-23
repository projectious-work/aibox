package lifecycle

import (
	"github.com/projectious-work/aibox/internal/contract"
)

// doRebuild is LC-142 to LC-144 and LC-343: the preflight build, then the
// removal of the exact old container (every member for Compose), then `up`.
// It is not an atomic image swap, and it never purges a volume.
func (f *flow) doRebuild() *contract.Result {
	j := f.m.Journal
	t, res := f.resolve()
	if res != nil {
		return res
	}
	if t.primaryAbsent {
		return f.fail(CodeIdentityChanged, contract.Refused, "The container named by the request does not exist; creating an environment from nothing is up.")
	}
	if res := f.reauthorize(); res != nil {
		return res
	}
	primary := f.disc.Primary()
	old := ownedContainers(f.disc)
	if f.def.Compose == nil {
		old = f.disc.Candidates
	}
	if err := f.freeze(true); err != nil {
		return f.stepError(err)
	}
	if res := f.revalidate(); res != nil {
		return res
	}
	if res := f.compareRead(); res != nil {
		return res
	}
	if res := f.readConfiguration(); res != nil {
		return res
	}
	if res := f.checkImageUser(); res != nil {
		return res
	}
	before, err := f.rt.ImageIDs(f.ctx)
	if err != nil {
		return f.stepError(err)
	}
	f.imagesBefore = before
	// LC-375 before the write-ahead: a refusal leaves no unknown effect
	if res := f.revalidate(); res != nil {
		return res
	}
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
		res := f.buildFailed("devcontainer build (preflight)", runErr, before)
		if res.Outcome == contract.Failed {
			res.Error.Message = childFailure("devcontainer build (preflight)", runErr) + " The old container was not touched."
		}
		return res
	}
	images, res := f.inspectImages(out.ImageNames)
	if res != nil {
		return res
	}
	if len(images) == 0 {
		return f.partial(CodePostcondition, "The preflight build exited 0 but reported no image that can be inspected; the old container was not touched.")
	}
	f.builtImages = newIDs(before, imageIDsOf(images))
	if err := j.Confirm("image:unresolved", "image:"+images[0].ID, "build", StepPreflight); err != nil {
		return f.stepError(err)
	}
	retained := f.retainedFor(old, true)
	if res := f.stopRunning(old); res != nil {
		return res
	}
	if res := f.unchangedAfterStop(); res != nil {
		return res
	}
	removed, res := f.removeStopped(old)
	if res != nil {
		return res
	}
	f.disc, f.loose = &Discovery{}, nil
	if err := f.freeze(false); err != nil {
		return f.stepError(err)
	}
	if res := f.revalidate(); res != nil {
		return res
	}
	disc, res := f.runUp(nil, f.req.NoCache)
	if res != nil {
		return res
	}
	newID := disc.Primary().ID
	f.targetID = newID
	changed := []string{"container:" + newID}
	for _, id := range removed {
		changed = append(changed, "container:"+id)
	}
	for _, id := range newIDs(before, imageIDsOf(images)) {
		changed = append(changed, "image:"+id)
	}
	containers := ownedContainers(disc)
	for _, c := range containers {
		if c != disc.Primary() && !c.Running {
			f.warnings = appendOnce(f.warnings, "member_not_running")
		}
	}
	data := rebuildData{
		Resources:          rebuildResources(disc, images),
		RetainedData:       retained,
		PreviousResourceID: primary.ID,
		PreflightImages:    images,
		Compose:            f.composeView(disc, nil),
	}
	f.m.Journal.SetResources(f.recordResources(disc))
	return f.ok(contract.Succeeded, data, changed)
}

// rebuildResources are the new environment and the images that the preflight
// built (the artifacts of this operation).
func rebuildResources(disc *Discovery, images []ResourceView) []ResourceView {
	out := environmentResources(disc, nil, false)
	for _, img := range images {
		out = append(out, imageArtifact(img.ID))
	}
	return out
}
