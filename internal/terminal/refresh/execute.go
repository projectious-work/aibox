package refresh

import (
	"errors"
	"os"
	"path/filepath"
	"sort"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/localstore"
	"github.com/projectious-work/aibox/internal/terminal/render"
)

// Effect resources and changed files are relative to $XDG_CONFIG_HOME with the prefix file: (interfaces.json files.base,
// TW-190; SD-05 of the dev note: the fixtures that show another base are read as defective).
const (
	resCurrent = "file:aibox/generated/current"
	resReload  = "tmux:reload"
	resReset   = "tmux:reset"
)

func resGeneration(id string) string { return "file:aibox/generated/" + id }

// done saves the terminal state and returns the result.
func (u *run) done(result contract.Result, via bool) contract.Result {
	u.finished = true
	if err := u.j.Finish(result, via); err != nil {
		return u.saveFailed()
	}
	result.Evidence = []string{"operation-record:" + u.req.RequestID}
	return result
}

// saveFailed is TW-230 after the first change: partial with the effects.
func (u *run) saveFailed() contract.Result {
	rec := u.j.Record()
	res := u.res
	res.Outcome = contract.Partial
	res.Error = errRecordUnavailable("the local operation record cannot be saved; the effects so far are listed")
	completed, unknown := rec.CompletedEffects, rec.UnknownEffects
	res.CompletedEffects, res.UnknownEffects = &completed, &unknown
	res.Target, res.InputDigest = nil, ""
	return res
}

func (u *run) refused(e *contract.Error) contract.Result {
	res := u.res
	res.Outcome, res.Error = contract.Refused, e
	res.Target, res.InputDigest = nil, ""
	return u.done(res, false)
}

func (u *run) failedResult(e *contract.Error) contract.Result {
	res := u.res
	res.Outcome, res.Error = contract.Failed, e
	res.Target, res.InputDigest = nil, ""
	return u.done(res, false)
}

func (u *run) success(outcome contract.Outcome, files []string, restart bool, warnings []string) contract.Result {
	res := u.res
	res.Outcome = outcome
	if files == nil {
		files = []string{}
	}
	sort.Strings(files)
	res.Data = Data{ChangedFiles: files, SessionRestartRequired: restart, RebuildRequired: u.parts != nil && u.parts.rebuild}
	for _, w := range warnings {
		res.AddWarning(w)
	}
	return u.done(res, outcome == contract.Succeeded)
}

func (u *run) execute(resolved *settings.Resolved, intent render.Intent, gen render.Generation) contract.Result {
	s := u.s
	ctx := u.ctx
	var warnings []string
	if u.l.symlinkedParent {
		warnings = append(warnings, "symlinked_parent")
	}
	if u.req.Scope == "all" && !u.parts.themeRendered {
		warnings = append(warnings, "theme_deferred") // TW-199: only where the theme part was not rendered
	}
	if u.parts.previewSkipped {
		warnings = append(warnings, "preview_part_skipped") // TW-292; the reason goes to the log (rule: not in the result)
		u.s.note("refresh.preview_part_skipped", map[string]string{"reason": u.parts.previewReason})
	}
	if err := u.j.Advance("authorized", localstore.StepAuthorized); err != nil {
		return u.saveFailedBeforeChange()
	}
	afterStep(localstore.StepAuthorized)

	prevID, err := currentID(u.l.generated, u.l.current)
	if err != nil {
		return u.refused(notOwnedError(err))
	}
	include := s.IncludeLine()
	// The intent is rendered in memory: an equal generation changes nothing.
	if prevID == gen.ID {
		if _, err := verifyGeneration(u.l.generated, gen.ID); err == nil {
			active := starterActive(u.l, include)
			if !active {
				warnings = append(warnings, "managed_integration_inactive")
			}
			return u.success(contract.NoChange, nil, false, warnings)
		}
	}
	existing := false
	if _, serr := os.Lstat(filepath.Join(u.l.generated, gen.ID)); serr == nil {
		if _, err := verifyGeneration(u.l.generated, gen.ID); err != nil {
			return u.refused(notOwnedError(err))
		}
		existing = true
	}

	if ctx.Err() != nil {
		return u.res
	}
	srv := s.probe(ctx)
	if err := u.j.Advance("executing", ""); err != nil {
		return u.saveFailedBeforeChange()
	}
	afterStep("executing")
	cleanLeftovers(u.l.generated)

	newFiles := map[string][]byte{}
	for _, f := range gen.Files {
		newFiles[f.Path] = f.Data
	}
	var prevKeymap, prevConf, prevPalette []byte
	if prevID != "" {
		prevPalette, _ = readBounded(filepath.Join(u.l.generated, prevID), "tmux/palette.conf")
		prevKeymap, _ = readBounded(filepath.Join(u.l.generated, prevID), "tmux/keymap.json")
		prevConf, _ = readBounded(filepath.Join(u.l.generated, prevID), "tmux/tmux.conf")
	}
	restart := s.sessionRestartRequired(ctx, srv, intent.Session, gen.Layout, prevID, u.l, newFiles)

	if ctx.Err() != nil {
		return u.res
	}
	var changed []string
	rel := func(parts ...string) string {
		return filepath.ToSlash(filepath.Join(append([]string{"aibox", "generated"}, parts...)...))
	}
	genDir := filepath.Join(u.l.generated, gen.ID)
	if !existing {
		staging, err := stage(u.l.generated, gen)
		if err != nil {
			return u.executionFailed(contract.InvalidInput("the generation cannot be staged"), nil)
		}
		if srv.running {
			if err := s.validateCandidate(ctx, filepath.Join(staging, "tmux", "tmux.conf")); err != nil {
				_ = removeTree(staging)
				return u.executionFailed(contract.InvalidInput(err.Error()), nil)
			}
		}
		if err := promote(staging, genDir); err != nil {
			_ = removeTree(staging)
			var n *notOwned
			if errors.As(err, &n) {
				return u.executionFailed(errNotOwned(n.msg), nil)
			}
			return u.executionFailed(contract.InvalidInput("the generation cannot be placed"), nil)
		}
		for _, f := range gen.Files {
			changed = append(changed, "file:"+rel(gen.ID, f.Path))
		}
		changed = append(changed, "file:"+rel(gen.ID, "manifest.json"))
	} else if srv.running {
		if err := s.validateCandidate(ctx, filepath.Join(genDir, "tmux", "tmux.conf")); err != nil {
			return u.executionFailed(contract.InvalidInput(err.Error()), nil)
		}
	}
	if err := u.j.Confirm(resGeneration(gen.ID), "render", localstore.StepStaged); err != nil {
		return u.saveFailed()
	}
	afterStep(localstore.StepStaged)

	created, active, serr := ensureStarter(u.l, include)
	if serr != nil {
		active = false
	}
	if created {
		changed = append(changed, "file:tmux/tmux.conf")
	}
	if !active {
		warnings = append(warnings, "managed_integration_inactive")
	}

	if ctx.Err() != nil {
		return u.res
	}
	if err := u.j.Expect(resCurrent, "select"); err != nil {
		return u.saveFailed()
	}
	if err := selectGeneration(u.l, gen.ID); err != nil {
		return u.selectFailed()
	}
	changed = append(changed, "file:aibox/generated/current")
	if err := u.j.Confirm(resCurrent, "select", localstore.StepSelected); err != nil {
		return u.saveFailed()
	}
	afterStep(localstore.StepSelected)

	if ctx.Err() != nil {
		return u.res
	}
	if srv.running {
		newConf := filepath.Join(u.l.current, "tmux", "tmux.conf")
		steps, serr := render.ReloadSteps(prevKeymap, prevConf, prevPalette, newConf)
		if serr != nil {
			return u.rollback(prevID, gen, srv, "the reload steps cannot be computed")
		}
		reset, load := steps[:len(steps)-1], steps[len(steps)-1:]
		if err := u.j.Expect(resReset, "reset"); err != nil {
			return u.saveFailed()
		}
		if err := s.sourceSteps(ctx, reset, true); err != nil {
			return u.rollback(prevID, gen, srv, err.Error())
		}
		if err := u.j.Confirm(resReset, "reset", localstore.StepReset); err != nil {
			return u.saveFailed()
		}
		afterStep(localstore.StepReset)
		if err := u.j.Expect(resReload, "reload"); err != nil {
			return u.saveFailed()
		}
		if err := seamReloadFailure(); err != nil {
			return u.rollback(prevID, gen, srv, err.Error())
		}
		if err := s.sourceSteps(ctx, load, false); err != nil {
			return u.rollback(prevID, gen, srv, err.Error())
		}
		if err := u.j.Confirm(resReload, "reload", localstore.StepReloaded); err != nil {
			return u.saveFailed()
		}
		afterStep(localstore.StepReloaded)
	} else {
		warnings = append(warnings, "reload_skipped_no_server")
	}
	// The previous generation stays until the reload has succeeded or none was needed.
	keep := []string{gen.ID}
	if prevID != "" {
		keep = append(keep, prevID)
	}
	pruneGenerations(u.l.generated, keep...)
	return u.success(contract.Succeeded, changed, restart, warnings)
}

func starterActive(l layout, include string) bool {
	data, err := os.ReadFile(l.starter)
	return err == nil && containsLine(string(data), include)
}

func (u *run) saveFailedBeforeChange() contract.Result {
	res := u.res
	res.Target, res.InputDigest = nil, ""
	res.Outcome = contract.Refused
	res.Error = errRecordUnavailable("the local operation record cannot be saved; nothing was changed")
	return res
}

// executionFailed finishes an executing record as failed with an error that
// leaves no effect (the staged generation was removed).
func (u *run) executionFailed(e *contract.Error, _ []string) contract.Result {
	return u.failedResult(e)
}

// selectFailed is a failed select: the rename is atomic, so nothing was
// selected and the previous pointer is intact.
func (u *run) selectFailed() contract.Result {
	u.j.Settle(resCurrent)
	return u.failedResult(&contract.Error{Code: "internal_error", Category: "internal", NextAction: "manual_recovery",
		Message: "the generation could not be selected; the previous generation is still selected"})
}

// rollback is TW-196: restore the previous pointer, reload the previous
// generation, and report failed (restored) or partial (restore failed).
func (u *run) rollback(prevID string, gen render.Generation, srv server, detail string) contract.Result {
	s := u.s
	restoreOK := true
	// 1. the pointer
	_ = u.j.Expect(resCurrent, "restore")
	var perr error
	if prevID != "" {
		perr = selectGeneration(u.l, prevID)
	} else {
		perr = clearPointer(u.l)
	}
	if perr != nil {
		restoreOK = false
	} else {
		_ = u.j.Confirm(resCurrent, "restore", localstore.StepRestored)
		afterStep(localstore.StepRestored)
	}
	// 2. the running server: undo what the new generation set, load the previous one
	if restoreOK {
		newKeymap, _ := readBounded(filepath.Join(u.l.generated, gen.ID), "tmux/keymap.json")
		newConf, _ := readBounded(filepath.Join(u.l.generated, gen.ID), "tmux/tmux.conf")
		newPalette, _ := readBounded(filepath.Join(u.l.generated, gen.ID), "tmux/palette.conf")
		target := "/dev/null"
		if prevID != "" {
			target = filepath.Join(u.l.generated, prevID, "tmux", "tmux.conf")
		}
		steps, err := render.ReloadSteps(newKeymap, newConf, newPalette, target)
		if err == nil {
			_ = u.j.Expect(resReload, "restore")
			if err = seamRestoreFailure(); err == nil {
				err = s.sourceSteps(u.ctx, steps, true)
			}
			if err == nil {
				_ = u.j.Confirm(resReload, "restore", localstore.StepRestored)
			}
		}
		if err != nil {
			restoreOK = false
		}
	}
	res := u.res
	res.Target, res.InputDigest = nil, ""
	if restoreOK {
		u.j.SettleAll()
		res.Outcome = contract.Failed
		res.Error = errReload("tmux rejected the new configuration; the previous generation is active")
		return u.done(res, false)
	}
	u.j.MarkUnknown(resReload, "restore")
	rec := u.j.Record()
	res.Outcome = contract.Partial
	res.Error = errReload("tmux rejected the new configuration and the previous generation could not be reloaded")
	completed, unknown := rec.CompletedEffects, rec.UnknownEffects
	res.CompletedEffects, res.UnknownEffects = &completed, &unknown
	_ = detail
	return u.done(res, false)
}
