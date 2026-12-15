package refresh

import (
	"context"
	"path/filepath"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/terminal/localstore"
)

// reconcileAll finishes the non-terminal records of this project whose lock
// is free (the caller holds it) before anything else (TW-197). It observes;
// it never resumes a step.
func (s *Service) reconcileAll(ctx context.Context, store *localstore.Store, l layout, root, config string) {
	records, err := store.Records().List()
	if err != nil {
		return
	}
	for _, rec := range records {
		if localstore.Terminal(rec.State) || rec.ProjectRoot != root || rec.ConfigPath != config {
			continue
		}
		s.reconcile(ctx, store, l, rec)
	}
}

func (s *Service) reconcile(ctx context.Context, store *localstore.Store, l layout, rec operation.OperationRecord) {
	j := store.Resume(rec, s.d.Now)
	result := contract.NewResult(contract.RefreshWorkspace, rec.OperationID, "cli")
	result.InputDigest = ""
	switch rec.State {
	case "validated":
		result.Outcome, result.Error = contract.Failed, errInterrupted(false)
		_ = j.Finish(result, false)
	case "authorized":
		result.Outcome, result.Error = contract.Failed, errInterrupted(false)
		_ = j.Finish(result, true)
	case "inspected":
		result.Outcome, result.Error = contract.Failed, errInterrupted(false)
		_ = j.Finish(result, false)
	case "executing":
		s.reconcileExecuting(ctx, j, l, rec, result)
	}
}

func generationOf(rec operation.OperationRecord) string {
	for _, effect := range append(append([]contract.Effect{}, rec.CompletedEffects...), rec.UnknownEffects...) {
		if effect.Action == "render" && strings.HasPrefix(effect.Resource, "file:aibox/generated/") {
			return strings.TrimPrefix(effect.Resource, "file:aibox/generated/")
		}
	}
	return ""
}

func has(effects []contract.Effect, resource, action string) bool {
	for _, e := range effects {
		if e.Resource == resource && e.Action == action {
			return true
		}
	}
	return false
}

func (s *Service) reconcileExecuting(ctx context.Context, j *localstore.Journal, l layout, rec operation.OperationRecord, result contract.Result) {
	genID := generationOf(rec)
	cur, _ := currentID(l.generated, l.current)
	selected := genID != "" && cur == genID
	if selected && !has(rec.CompletedEffects, resCurrent, "select") {
		_ = j.Confirm(resCurrent, "select", localstore.StepSelected)
	} else if !selected {
		j.Settle(resCurrent)
	}
	cur2 := j.Record()
	reloaded := has(cur2.CompletedEffects, resReload, "reload")
	switch {
	case !selected:
		result.Outcome, result.Error = contract.Failed, errInterrupted(false)
		_ = j.Finish(result, true)
		return
	case len(cur2.UnknownEffects) == 0 && (reloaded || !s.probe(ctx).running):
		result.Target = &contract.Target{Scope: "local", WorkspaceRoot: rec.ProjectRoot}
		result.InputDigest = rec.InputDigest
		var changed []string
		if listed, err := verifyManifestOnly(l.generated, genID); err == nil {
			changed = append(changed, "file:aibox/generated/"+genID+"/manifest.json")
			for _, f := range listed {
				changed = append(changed, "file:aibox/generated/"+genID+"/"+filepath.ToSlash(f))
			}
		}
		changed = append(changed, "file:aibox/generated/current")
		result.Outcome = contract.Succeeded
		result.Data = Data{ChangedFiles: sortedUnique(changed)}
		result.AddWarning("")
		result.Warnings = []string{}
		_ = j.Finish(result, true)
	default:
		if len(cur2.UnknownEffects) == 0 {
			j.MarkUnknown(resReload, "reload")
		}
		final := j.Record()
		completed, unknown := final.CompletedEffects, final.UnknownEffects
		result.Outcome, result.Error = contract.Partial, errInterrupted(true)
		result.CompletedEffects, result.UnknownEffects = &completed, &unknown
		_ = j.Finish(result, true)
	}
}
