package lifecycle

import (
	"encoding/json"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

func unproven(message string) error { return refuse(CodeVolumeNotProven, message) }

// dataLists reads data.retainedData and data.purged of an embedded result.
func dataLists(rec operation.OperationRecord) (retained, purged []string) {
	if rec.Result == nil || rec.Result.Data == nil {
		return nil, nil
	}
	raw, err := json.Marshal(rec.Result.Data)
	if err != nil {
		return nil, nil
	}
	var d struct {
		RetainedData []string `json:"retainedData"`
		Purged       []string `json:"purged"`
	}
	if json.Unmarshal(raw, &d) != nil {
		return nil, nil
	}
	return d.RetainedData, d.Purged
}

func hasAny(list []string, item string) bool { return hasString(list, item) }

// proveHome is LC-312: the proofs (a) to (g), then the read-only proofs (d)
// and (e) against the volume. Where the container and the volume are both
// absent only (a), (c), (f) and (g) are needed (LC-315). It returns a
// volume_not_proven refusal and runs no effect.
func (f *flow) proveHome() error {
	name := f.req.HomeVolume
	// (a), (f): the name is the one the pinned CLI derives, and the definition
	// declares the home mount as exactly one source of that form.
	if !homeVolumePattern.MatchString(name) || name != HomeVolumeName(f.root, f.config) {
		return unproven("The home volume is not the volume that this environment's identity names.")
	}
	count := 0
	for _, source := range f.def.MountSources {
		if strings.HasPrefix(source, "aibox-home-") {
			count++
			if source != "aibox-home-${devcontainerId}" {
				return unproven("The definition declares a home mount that is not aibox-home-${devcontainerId}.")
			}
		}
	}
	if count != 1 {
		return unproven("The definition does not declare exactly one home mount.")
	}
	// (c): creator proof from the records of this environment
	created := false
	for _, rec := range f.records {
		if rec.State != "succeeded" && rec.State != "no_change" {
			continue
		}
		switch rec.Operation {
		case contract.StartEnvironment, contract.RebuildEnvironment, contract.RemoveEnvironment:
		default:
			continue
		}
		if retained, _ := dataLists(rec); hasAny(retained, "volume:"+name) {
			created = true
		}
	}
	if !created {
		return unproven("No operation record of this environment shows that the volume belongs to it.")
	}
	// (g): no record of another environment lists the volume
	all, err := f.s.cfg.Store.List()
	if err != nil {
		return unproven("The operation records cannot be read.")
	}
	for _, rec := range all {
		if rec.ProjectRoot == f.root && rec.ConfigPath == f.config {
			continue
		}
		retained, purged := dataLists(rec)
		if hasAny(retained, "volume:"+name) || hasAny(purged, "volume:"+name) {
			return unproven("A record of another environment lists the volume.")
		}
	}
	return f.proveVolume(name, f.disc.Primary())
}

// proveVolume is (b), (d) and (e) of LC-312 and LC-356 against the live
// runtime. primary is the container that this operation removes, or nil.
func (f *flow) proveVolume(name string, primary *Container) error {
	vol, err := f.rt.InspectVolume(f.ctx, name)
	if err != nil {
		return unproven("The volume cannot be inspected.")
	}
	if vol == nil {
		if primary != nil {
			return unproven("The container's home volume does not exist.")
		}
		if f.m == nil {
			f.homeAbsent = true // the read before the lock (LC-315)
		}
		return nil // LC-315: nothing left to prove or remove
	}
	if vol.Driver != "local" || len(vol.Options) != 0 || len(vol.Labels) != 0 {
		return unproven("The volume is not a plain local volume without options or labels.")
	}
	if primary != nil {
		mounted := false
		for _, m := range primary.Mounts {
			if m.Type == "volume" && m.Name == name && (strings.HasPrefix(m.Destination, "/home/") || m.Destination == "/root" || strings.HasPrefix(m.Destination, "/root/")) {
				mounted = true
			}
		}
		if !mounted {
			return unproven("The environment's container does not mount the volume as a home directory.")
		}
	}
	refs, err := f.rt.VolumeReferences(f.ctx, name)
	if err != nil {
		return unproven("The containers that reference the volume cannot be listed.")
	}
	foundPrimary := false
	for _, id := range refs {
		if primary != nil && id == primary.ID {
			foundPrimary = true
			continue
		}
		return unproven("The home volume is referenced by a container that this operation does not remove; nothing was removed.")
	}
	if primary != nil && !foundPrimary {
		return unproven("The container listing does not contain the environment's container (LC-356).")
	}
	return nil
}

// purgeVolume is LC-313, LC-314 and LC-319 after the container effects are
// confirmed: the proofs (d) and (e) again, then `volume rm` of exactly the
// name, then `volume inspect`. It returns data.purged and the retained list
// without the purged volume.
func (f *flow) purgeVolume(retained []string) (purged, rest []string, res *contract.Result) {
	j := f.m.Journal
	name := f.req.HomeVolume
	resource := "volume:" + name
	rest = append([]string{}, retained...)
	vol, err := f.rt.InspectVolume(f.ctx, name)
	if f.ctx.Err() != nil {
		return nil, nil, f.interrupted(f.ctx.Err())
	}
	if err != nil {
		return nil, nil, f.partial(CodePostcondition, "The home volume cannot be inspected after the removal; volume rm was not run.")
	}
	if vol == nil {
		return []string{}, filterOut(rest, resource), nil
	}
	refs, err := f.rt.VolumeReferences(f.ctx, name)
	if f.ctx.Err() != nil {
		return nil, nil, f.interrupted(f.ctx.Err())
	}
	if err != nil || len(refs) > 0 || vol.Driver != "local" || len(vol.Options) != 0 || len(vol.Labels) != 0 {
		return nil, nil, f.partial(CodePostcondition, "The home volume is referenced by another container after the removal; volume rm was not run.")
	}
	if err := j.WriteAhead(resource, "purge"); err != nil {
		return nil, nil, f.stepError(err)
	}
	runErr := f.rt.RemoveVolume(f.ctx, name)
	if f.ctx.Err() != nil {
		return nil, nil, f.interrupted(f.ctx.Err())
	}
	after, err := f.rt.InspectVolume(f.ctx, name)
	switch {
	case err != nil:
		return nil, nil, f.partial(CodePostcondition, "The home volume cannot be inspected after volume rm.")
	case after != nil && runErr != nil:
		_ = j.Drop(resource, "purge")
		return nil, nil, f.partial(CodeChildFailed, childFailure("volume rm", runErr)+" The volume is still present.")
	case after != nil:
		return nil, nil, f.partial(CodePostcondition, "volume rm exited 0 but the volume is still present.")
	}
	if err := j.Confirm(resource, "", "purge", StepPurge); err != nil {
		return nil, nil, f.stepError(err)
	}
	return []string{resource}, filterOut(rest, resource), nil
}

func filterOut(list []string, item string) []string {
	out := []string{}
	for _, s := range list {
		if s != item {
			out = append(out, s)
		}
	}
	return out
}
