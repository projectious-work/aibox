package migrate

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// closeStale closes the records that a killed run of this plan left in the state executing. The caller holds the
// environment lock, which every run of the plan holds while it is in that state. The classification is the interruption
// report of operation-core@v1: `partial` where an effect is observed or cannot be excluded, `cancelled` only where every
// output of the plan is proven untouched. The journal stays the authority from which the next run resumes.
func (s *Service) closeStale(root, planID, digest string) {
	if s.Store == nil {
		return
	}
	records, err := s.Store.List()
	if err != nil {
		return
	}
	for _, rec := range records {
		if rec.State != "executing" || rec.ProjectRoot != root || rec.InputDigest != digest ||
			rec.Operation != contract.MigrateApply && rec.Operation != contract.MigrateRollback {
			continue
		}
		candidates, inspect := s.inspection(rec.Operation, root, planID)
		report := operation.InspectInterruption(context.Canceled, candidates, inspect)
		s.closeRecord(rec, report)
	}
}

// inspection gives the candidate effects of an interrupted run and the read-only check of each. Without a recorded plan
// there is no candidate, which the report counts as unknown.
func (s *Service) inspection(op contract.Operation, root, planID string) ([]contract.Effect, operation.InspectEffect) {
	manifest, err := ReadManifest(s.StateRoot, planID)
	if err != nil {
		return nil, nil
	}
	proj, err := openTree(root)
	if err != nil {
		return nil, nil
	}
	run := newRun(proj, s.StateRoot, manifest, nil, nil, NoFaults, nil, nil)
	journal := map[[2]string]bool{}
	recs, _, damaged, err := readJournal(planDir(s.StateRoot, planID) + "/journal.jsonl")
	if err != nil {
		return nil, nil
	}
	for _, rec := range segmentOf(recs) {
		journal[[2]string{event(rec), strOf(rec, "path")}] = true
	}
	action := "activate"
	if op == contract.MigrateRollback {
		action = "restore"
	}
	var candidates []contract.Effect
	outs := map[string]PlanOutput{}
	for _, o := range run.outs {
		outs[o.Path] = o
		candidates = append(candidates, contract.Effect{Resource: o.Path, Action: action, Status: "unknown"})
	}
	// a temporary file that is still in the project is an effect of the killed run: it must not read as untouched
	for _, rec := range segmentOf(recs) {
		if event(rec) != "tmp" || strOf(rec, "scope") != "project" {
			continue
		}
		if _, err := os.Lstat(filepath.Join(root, strOf(rec, "path"))); err == nil {
			candidates = append(candidates, contract.Effect{Resource: strOf(rec, "path"), Action: "stage", Status: "unknown"})
		}
	}
	if damaged { // what the lost records say, for example of temporary files, cannot be excluded
		candidates = append(candidates, contract.Effect{Resource: "unresolved-target", Action: "inspect", Status: "unknown"})
	}
	return candidates, func(_ context.Context, e contract.Effect) (bool, error) {
		if e.Resource == "unresolved-target" {
			return false, errors.New("the journal is damaged")
		}
		if e.Action == "stage" {
			return true, nil
		}
		o := outs[e.Resource]
		current, present := run.cur(o.Path)
		planned := present && current == o.SHA256
		original := !present && o.Action == "create" || present && o.Before != nil && current == *o.Before
		if op == contract.MigrateApply {
			switch {
			case planned:
				return true, nil
			case original:
				return false, nil
			}
		} else {
			done := "rb_moved"
			if o.Action == "replace" {
				done = "rb_restored"
			}
			switch {
			case journal[[2]string{done, o.Path}]:
				return true, nil
			case planned:
				return false, nil
			case original:
				return journal[[2]string{"activated", o.Path}], nil
			}
		}
		return false, errors.New("the file is neither in its original nor in its planned state")
	}
}

// closeRecord saves the interruption report as the terminal state of a record, with the embedded result.
func (s *Service) closeRecord(rec operation.OperationRecord, report operation.InterruptionReport) {
	initiator := "mcp"
	if strings.HasPrefix(rec.GrantID, "cli-") {
		initiator = "cli"
	}
	result := contract.NewResult(rec.Operation, rec.OperationID, initiator)
	result.Outcome, result.Error = report.Outcome, &report.Error
	result.Target, result.InputDigest = &contract.Target{Scope: "operator", WorkspaceRoot: rec.ProjectRoot}, rec.InputDigest
	result.Evidence = []string{"operation-record:" + rec.OperationID}
	completed, unknown := report.CompletedEffects, report.UnknownEffects
	if report.Outcome == contract.Partial {
		result.CompletedEffects, result.UnknownEffects = &completed, &unknown
		for _, e := range completed {
			result.ChangedResources = append(result.ChangedResources, e.Resource)
		}
	}
	now := s.nowTime()
	if before, err := time.Parse(time.RFC3339Nano, rec.UpdatedAt); err == nil && now.Before(before) {
		now = before
	}
	rec.State, rec.LastConfirmedStep, rec.UpdatedAt = string(report.Outcome), "reconciled", now.Format(time.RFC3339Nano)
	rec.CompletedEffects, rec.UnknownEffects, rec.Result = completed, unknown, &result
	_ = s.Store.Save(rec) // a record that cannot be saved stays as it is; the journal decides what the next run does
}
