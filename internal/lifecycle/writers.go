package lifecycle

import (
	"context"
	"errors"
	"slices"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

// unpauseLimit bounds each unpause with its inspection (LC-183).
const unpauseLimit = 10 * time.Second

// overlaps reports whether a host path is the root, a parent of it or a path
// inside it.
func overlaps(root, path string) bool {
	path = resolvedPath(path)
	return within(root, path) || within(path, root)
}

// memberWrites reports whether a member holds a writable mount of the root, of
// a parent of it or of a path inside it, as the engine reports it (LC-370): a
// bind mount, or else a volume whose driver options bind such a path, also
// where the definition names the volume without options.
func (f *flow) memberWrites(ctx context.Context, c *Container) (bool, error) {
	var volumes []string
	for _, m := range c.Mounts {
		switch {
		case !m.ReadWrite:
		case m.Type == "bind" && overlaps(f.root, m.Source):
			return true, nil
		case m.Type == "volume":
			volumes = append(volumes, m.Name)
		}
	}
	for _, name := range volumes {
		if device := f.def.volumeNames()[name]; device != "" && overlaps(f.root, device) {
			return true, nil
		}
	}
	for _, name := range volumes {
		_, options, err := f.rt.VolumeOptions(ctx, name)
		if errors.Is(err, ErrNotFound) {
			continue // a volume that does not exist binds nothing
		}
		if err != nil {
			return false, err
		}
		if device := options["device"]; device != "" && overlaps(f.root, enginePath(device)) {
			return true, nil
		}
	}
	return false, nil
}

// foreignWriter is LC-374 for a running container that is not a member.
func (f *flow) foreignWriter(ctx context.Context, id string) (bool, error) {
	c, err := f.rt.inspect(ctx, id, true)
	if errors.Is(err, ErrNotFound) {
		return false, nil // gone: not running
	}
	if err != nil {
		return false, err
	}
	writes := false
	for _, m := range c.Mounts {
		switch m.Type {
		case "bind":
			writes = writes || m.ReadWrite && overlaps(f.root, m.Source)
		case "volume":
			_, options, err := f.rt.VolumeOptions(ctx, m.Name)
			if err != nil {
				return false, err
			}
			device := options["device"]
			writes = writes || m.ReadWrite && device != "" && overlaps(f.root, enginePath(device))
		}
	}
	return writes && (c.Running || c.Paused), nil
}

// members are the containers of this environment: the primary and the
// sidecars, every candidate of a native environment, and for a Compose
// environment without a primary those of its project listing (LC-376).
func (f *flow) members() []*Container {
	if f.disc == nil {
		return nil
	}
	if f.def.Compose == nil {
		return append([]*Container{}, f.disc.Candidates...)
	}
	if f.disc.Primary() == nil {
		return f.loose
	}
	return ownedContainers(f.disc)
}

// freeze is LC-370 and LC-374: it refuses a writer that is not a member and,
// where pause is set, pauses every running member that can write the root. The
// refusal leaves nothing paused unless an unpause failed, which the result of
// the operation then says.
func (f *flow) freeze(pause bool) error {
	members := f.members()
	ids, err := f.rt.RunningList(f.ctx)
	if err != nil {
		if f.ctx.Err() != nil {
			return f.ctx.Err()
		}
		return refuse(CodeUnsupportedState, "the list of running containers cannot be read")
	}
	for _, id := range ids {
		if slices.ContainsFunc(members, func(c *Container) bool { return c.ID == id }) {
			continue
		}
		writes, err := f.foreignWriter(f.ctx, id)
		if f.ctx.Err() != nil {
			return f.ctx.Err()
		}
		if err != nil {
			return refuse(CodeUnsupportedState, "a running container cannot be inspected: "+id)
		}
		if writes {
			return refuse(CodeUnsupportedState, "a running container that is not part of this environment can write the project: "+id+
				". Stop it with `"+f.tools.Runtime+" stop "+id+"` and repeat the command.")
		}
	}
	if !pause {
		return nil
	}
	var chosen []*Container
	for _, c := range members {
		if !c.Running || c.Paused {
			continue
		}
		writes, err := f.memberWrites(f.ctx, c)
		if f.ctx.Err() != nil {
			return f.ctx.Err()
		}
		if err != nil {
			return refuse(CodeUnsupportedState, "a volume of a running container cannot be inspected: "+c.ID)
		}
		if writes {
			chosen = append(chosen, c)
		}
	}
	if len(chosen) == 0 {
		return nil
	}
	f.notice("aibox: pausing the running containers that can write the project; the workspace is frozen while aibox builds")
	for _, c := range chosen {
		if err := f.m.Journal.Pausing(c.ID); err != nil {
			f.thaw()
			return err
		}
		f.paused = append(f.paused, c.ID)
		pauseErr := f.rt.Pause(f.ctx, c.ID)
		seen, err := f.rt.Inspect(f.ctx, c.ID)
		if f.ctx.Err() != nil {
			f.thaw()
			return f.ctx.Err()
		}
		if pauseErr != nil || err != nil || !seen.Paused {
			f.thaw()
			return refuse(CodeUnsupportedState, "a container that can write the project cannot be paused: "+c.ID)
		}
	}
	return nil
}

// thaw unpauses exactly the containers that this operation paused, in the same
// order, each with its own time limit. What cannot be unpaused stays in
// f.stuck and in the record.
func (f *flow) thaw() {
	if len(f.paused) == 0 {
		return
	}
	for _, id := range f.paused {
		ctx, cancel := context.WithTimeout(context.WithoutCancel(f.ctx), unpauseLimit)
		_ = f.rt.Unpause(ctx, id)
		c, err := f.rt.Inspect(ctx, id)
		cancel()
		switch {
		case errors.Is(err, ErrNotFound), err == nil && !c.Paused:
			if f.m.Journal.Unpaused(id) == nil {
				continue
			}
		}
		f.stuck = append(f.stuck, id)
	}
	f.paused = nil
	if len(f.stuck) > 0 {
		f.notice("aibox: these containers that aibox paused stay paused: " + strings.Join(f.stuck, ", "))
		return
	}
	f.notice("aibox: unpaused the containers that aibox paused")
}

// reconcileUnpause is the unpause of LC-372 for a container of a stale record.
func (f *flow) reconcileUnpause(ctx context.Context, id string) error {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), unpauseLimit)
	defer cancel()
	c, err := f.rt.Inspect(ctx, id)
	if errors.Is(err, ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	if !c.Paused {
		return nil
	}
	spec := f.envSpec
	mine := IsCandidate(c, spec.Root, spec.ConfigPath) || spec.Compose != nil && spec.Compose.MemberLabels(c.Labels)
	if !mine {
		return errors.New("the paused container does not carry the labels of this environment")
	}
	_ = f.rt.Unpause(ctx, id)
	c, err = f.rt.Inspect(ctx, id)
	if errors.Is(err, ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	if c.Paused {
		return errors.New("the container cannot be unpaused")
	}
	if f.unpausedStale == nil {
		f.unpausedStale = map[string]bool{}
	}
	f.unpausedStale[id] = true
	return nil
}

// stuckResult replaces the result of an operation that left a container
// paused: partial with postcondition_failed, and the record stays open
// (LC-372).
func (f *flow) stuckResult(res *contract.Result) *contract.Result {
	message := "A container that aibox paused cannot be unpaused."
	for _, id := range f.stuck {
		message += " Unpause " + id + " with `" + f.tools.Runtime + " unpause " + id + "`."
	}
	if res.Error != nil {
		message += " The operation ended with " + res.Error.Code + "."
	}
	completed, unknown := f.m.Journal.Effects()
	out := f.fail(CodePostcondition, contract.Partial, message)
	out.CompletedEffects, out.UnknownEffects = &completed, &unknown
	// what the operation itself changed stays a change (golden r45)
	out.ChangedResources = res.ChangedResources
	return out
}

func (f *flow) notice(line string) {
	if f.s.cfg.Notice != nil {
		f.s.cfg.Notice(line)
	}
}
