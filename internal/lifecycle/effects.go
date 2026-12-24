package lifecycle

import (
	"context"
	"errors"
	"fmt"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// partial is the result of an operation that confirmed an effect, or cannot
// exclude one, and did not reach its postcondition (LC-160): the effects are
// those of the record.
func (f *flow) partial(code, message string) *contract.Result {
	completed, unknown := f.m.Journal.Effects()
	f.targetFromUp(completed)
	res := f.fail(code, contract.Partial, message)
	res.CompletedEffects, res.UnknownEffects = &completed, &unknown
	return res
}

// targetFromUp names the container of a confirmed `up` as the target of a
// result that did not reach its postcondition (LC-182, golden r13).
func (f *flow) targetFromUp(completed []contract.Effect) {
	if f.targetID != "" {
		return
	}
	for _, e := range completed {
		if id, ok := cutPrefix(e.Resource, "container:"); ok && e.Action == "up" && e.Status == "confirmed" && id != "unresolved" {
			f.targetID = id
		}
	}
}

// failedOrPartial is the result of a failed step: failed only where the record
// holds no confirmed effect of this operation (LC-015, LC-160, LC-161), else
// partial with the effects of the record.
func (f *flow) failedOrPartial(code, message string) *contract.Result {
	if completed, _ := f.m.Journal.Effects(); len(completed) > 0 {
		return f.partial(code, message)
	}
	return f.fail(code, contract.Failed, message)
}

// refusedOrPartial is failedOrPartial for a code that refuses under the lock
// (LC-103): refused, with a record in that state, where no effect is confirmed.
func (f *flow) refusedOrPartial(code, message string) *contract.Result {
	if completed, _ := f.m.Journal.Effects(); len(completed) > 0 {
		return f.partial(code, message)
	}
	return f.fail(code, contract.Refused, message)
}

// childFailure describes a child that did not succeed.
func childFailure(tool string, err error) string {
	var exit *ExitError
	if errors.As(err, &exit) {
		return fmt.Sprintf("%s exited with status %d.", tool, exit.Code)
	}
	return tool + " could not be run."
}

// saveFailed maps a record that cannot be saved in the middle of an operation
// (LC-105): partial after an effect, a failure before it.
func (f *flow) saveFailed() *contract.Result {
	completed, unknown := f.m.Journal.Effects()
	if len(completed) == 0 && len(unknown) == 0 {
		return f.fail(CodeRecordUnavailable, contract.Refused, "The operation record cannot be saved.")
	}
	return f.partial(CodeRecordUnavailable, "The operation record cannot be saved; inspect the runtime by hand.")
}

// stepError maps an error of a read or a record step that is not a child
// failure.
func (f *flow) stepError(err error) *contract.Result {
	var save *SaveError
	if errors.As(err, &save) {
		return f.saveFailed()
	}
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	if _, _, message, _, ok := RefusalFor(err); ok {
		// LC-143: what is refused after a confirmed effect is partial
		if completed, _ := f.m.Journal.Effects(); len(completed) > 0 {
			return f.partial(CodePostcondition, "After the effects of this operation, "+message+".")
		}
		return f.fromError(err)
	}
	completed, unknown := f.m.Journal.Effects()
	if len(completed) > 0 || len(unknown) > 0 {
		return f.partial(CodeInternal, "An internal error stopped the operation after an effect.")
	}
	return f.fail(CodeInternal, contract.Failed, "An internal error stopped the operation.")
}

// interrupted is the end of an operation whose context ended (OPC-100 to
// OPC-104, LC-161): every unknown effect is inspected read-only under the
// inspection limit; the operation is cancelled or timed_out only where every
// candidate is proved absent, and partial otherwise.
func (f *flow) interrupted(cause error) *contract.Result {
	j := f.m.Journal
	completed, unknown := j.Effects()
	if len(unknown) == 0 {
		code, outcome := CodeCancelled, contract.Cancelled
		message := "The operation was cancelled; no effect was recorded."
		if errors.Is(cause, context.DeadlineExceeded) {
			code, outcome, message = CodeTimeout, contract.TimedOut, "The time limit passed; no effect was recorded."
		}
		if len(completed) > 0 {
			res := f.partial(code, "The operation ended after an effect; inspect the operation record.")
			return res
		}
		return f.fail(code, outcome, message)
	}
	foundID := ""
	report := operation.InspectInterruption(cause, unknown, func(ctx context.Context, e contract.Effect) (bool, error) {
		occurred, id, err := f.observeEffect(ctx, e)
		if id != "" {
			foundID = id
		}
		return occurred, err
	})
	if report.Outcome == contract.Partial {
		for _, e := range report.CompletedEffects {
			target := ""
			if e.Resource == "container:unresolved" && foundID != "" {
				target = "container:" + foundID
			}
			_ = j.Confirm(e.Resource, target, e.Action, f.stepFor(e.Action))
		}
		now, rest := j.Effects()
		f.targetFromUp(now)
		res := f.fail(report.Error.Code, contract.Partial, report.Error.Message)
		res.CompletedEffects, res.UnknownEffects = &now, &rest
		return res
	}
	for _, e := range unknown {
		_ = j.Drop(e.Resource, e.Action)
	}
	return f.fail(report.Error.Code, report.Outcome, report.Error.Message)
}

func (f *flow) stepFor(action string) string {
	switch action {
	case "build":
		if f.op == contract.RebuildEnvironment {
			return StepPreflight
		}
		return StepBuild
	case "up":
		return StepUp
	case "stop":
		return StepStop
	case "remove":
		return StepRemove
	case "purge":
		return StepPurge
	}
	return StepInspected
}

// observeEffect reads whether the postcondition of one unknown effect holds
// (LC-353); id is the container found for a creation.
func (f *flow) observeEffect(ctx context.Context, e contract.Effect) (occurred bool, id string, err error) {
	switch e.Action {
	case "up":
		if rid, ok := cutPrefix(e.Resource, "container:"); ok && rid != "unresolved" {
			if f.afterUp != nil {
				for _, c := range f.afterUp.members {
					if c.ID == rid {
						return c.Running, rid, nil
					}
				}
			}
			c, ierr := f.rt.Inspect(ctx, rid)
			if ierr != nil {
				return false, "", ierr
			}
			return c.Running, rid, nil
		}
		var disc *Discovery
		if f.afterUp != nil {
			disc = f.afterUp.disc
		} else {
			var derr error
			if disc, derr = f.rt.Discover(ctx, f.envSpec); derr != nil {
				return false, "", derr
			}
		}
		if len(disc.Candidates) > 1 {
			return false, "", errors.New("several candidates")
		}
		if p := disc.Primary(); p != nil {
			return true, p.ID, nil
		}
		return false, "", nil
	case "stop":
		rid, _ := cutPrefix(e.Resource, "container:")
		c, ierr := f.rt.Inspect(ctx, rid)
		if errors.Is(ierr, ErrNotFound) {
			return true, "", nil
		}
		if ierr != nil {
			return false, "", ierr
		}
		return !c.Running, "", nil
	case "remove":
		rid, _ := cutPrefix(e.Resource, "container:")
		exists, xerr := f.rt.Exists(ctx, rid)
		return !exists, "", xerr
	case "purge":
		name, _ := cutPrefix(e.Resource, "volume:")
		v, verr := f.rt.InspectVolume(ctx, name)
		return v == nil, "", verr
	case "build":
		after, ierr := f.rt.ImageIDs(ctx)
		if ierr != nil {
			return false, "", ierr
		}
		f.builtImages = newIDs(f.imagesBefore, after)
		return len(f.builtImages) > 0, "", nil
	}
	return false, "", errors.New("unknown effect")
}

func cutPrefix(s, prefix string) (string, bool) {
	if len(s) >= len(prefix) && s[:len(prefix)] == prefix {
		return s[len(prefix):], true
	}
	return s, false
}

// newIDs are the IDs of after that are not in before.
func newIDs(before, after []string) []string {
	seen := map[string]bool{}
	for _, id := range before {
		seen[id] = true
	}
	var out []string
	for _, id := range after {
		if !seen[id] {
			out = append(out, id)
		}
	}
	return out
}

// stopMember stops one running container by ID and confirms the postcondition
// by inspection (LC-137, LC-162, LC-163). It returns nil where the container is
// stopped afterwards, else the result of the failure.
func (f *flow) stopMember(c *Container) *contract.Result {
	j := f.m.Journal
	resource := "container:" + c.ID
	if err := j.WriteAhead(resource, "stop"); err != nil {
		return f.stepError(err)
	}
	runErr := f.rt.Stop(f.ctx, c.ID)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	after, inspectErr := f.rt.Inspect(f.ctx, c.ID)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	switch {
	case inspectErr == nil && after.Running:
		// still in its previous state
		if runErr != nil {
			if err := j.Drop(resource, "stop"); err != nil {
				return f.stepError(err)
			}
			return f.failedOrPartial(CodeChildFailed, childFailure("stop", runErr))
		}
		return f.partial(CodePostcondition, "stop exited 0 but the container is still running.")
	case inspectErr != nil && !errors.Is(inspectErr, ErrNotFound):
		return f.partial(CodePostcondition, "The state of the container after stop cannot be read.")
	}
	if errors.Is(inspectErr, ErrNotFound) && runErr != nil {
		// A vanished container does not show that this stop caused it: the
		// effect stays unknown (reading D6, partialMatrix).
		return f.partial(CodeChildFailed, childFailure("stop", runErr)+" The container is gone.")
	}
	// stopped or gone: the effect is observed
	if err := j.Confirm(resource, "", "stop", StepStop); err != nil {
		return f.stepError(err)
	}
	if errors.Is(inspectErr, ErrNotFound) {
		return f.partial(CodePostcondition, "The container is gone after stop; it was removed by something else.")
	}
	if runErr != nil {
		return f.partial(CodeChildFailed, childFailure("stop", runErr)+" The container is stopped.")
	}
	return nil
}

// removeMember runs `rm <ID>` for a stopped container and confirms by
// `ps -a --filter id=<ID>` (LC-138).
func (f *flow) removeMember(c *Container) *contract.Result {
	j := f.m.Journal
	resource := "container:" + c.ID
	if err := j.WriteAhead(resource, "remove"); err != nil {
		return f.stepError(err)
	}
	runErr := f.rt.Remove(f.ctx, c.ID)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	exists, err := f.rt.Exists(f.ctx, c.ID)
	if f.ctx.Err() != nil {
		return f.interrupted(f.ctx.Err())
	}
	switch {
	case err != nil:
		return f.partial(CodePostcondition, "The container cannot be listed after rm.")
	case exists && runErr != nil:
		if err := j.Drop(resource, "remove"); err != nil {
			return f.stepError(err)
		}
		return f.failedOrPartial(CodeChildFailed, childFailure("rm", runErr))
	case exists:
		return f.partial(CodePostcondition, "rm exited 0 but the container still exists.")
	}
	if err := j.Confirm(resource, "", "remove", StepRemove); err != nil {
		return f.stepError(err)
	}
	if runErr != nil {
		return f.partial(CodeChildFailed, childFailure("rm", runErr)+" The container is gone.")
	}
	return nil
}
