package localstore

import (
	"errors"
	"fmt"
	"regexp"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// Executor is the executor of every local record (local-operation-record schema).
const Executor = "aibox"

// The steps of record.steps.
const (
	StepValidated  = "validated"
	StepAuthorized = "authorized"
	StepStaged     = "staged"
	StepSelected   = "selected"
	StepReset      = "reset"
	StepReloaded   = "reloaded"
	StepRestored   = "restored"
)

var stepSet = map[string]bool{StepValidated: true, StepAuthorized: true, StepStaged: true, StepSelected: true, StepReset: true, StepReloaded: true, StepRestored: true}

var effectPattern = regexp.MustCompile(`^(file|tmux):[A-Za-z0-9._/-]{1,256}$`)
var effectActions = map[string]bool{"render": true, "select": true, "reset": true, "reload": true, "restore": true}

// SaveError is a record that could not be saved (TW-230).
type SaveError struct{ Err error }

func (e *SaveError) Error() string { return "the local operation record cannot be saved" }
func (e *SaveError) Unwrap() error { return e.Err }

// Header is the immutable request identity of a record.
type Header struct {
	OperationID        string
	RequestFingerprint string
	ProjectRoot        string
	ConfigPath         string
	InputDigest        string
}

// Journal is the write-ahead record of one refresh. The caller holds the
// refresh lock of the project from Open to the terminal Finish.
type Journal struct {
	store *Store
	rec   operation.OperationRecord
	now   func() time.Time
}

// Open persists, before anything else, the record in state validated.
func (s *Store) Open(h Header, now func() time.Time) (*Journal, error) {
	if now == nil {
		now = time.Now
	}
	stamp := now().UTC().Format(time.RFC3339Nano)
	j := &Journal{store: s, now: now, rec: operation.OperationRecord{
		SchemaVersion: operation.OperationRecordSchemaVersion, OperationID: h.OperationID,
		RequestFingerprint: h.RequestFingerprint, Operation: contract.RefreshWorkspace, ProjectRoot: h.ProjectRoot,
		ConfigPath: h.ConfigPath, InputDigest: h.InputDigest, CreatedAt: stamp, UpdatedAt: stamp,
		Executor: Executor, State: "validated", LastConfirmedStep: StepValidated,
		Resources: []operation.Resource{}, CompletedEffects: []contract.Effect{}, UnknownEffects: []contract.Effect{},
	}}
	if err := j.save(); err != nil {
		return nil, err
	}
	return j, nil
}

// Resume attaches to a stored non-terminal record, for the reconciliation.
func (s *Store) Resume(rec operation.OperationRecord, now func() time.Time) *Journal {
	if now == nil {
		now = time.Now
	}
	return &Journal{store: s, now: now, rec: rec}
}

// Record returns a copy of the current record.
func (j *Journal) Record() operation.OperationRecord {
	rec := j.rec
	rec.CompletedEffects = append([]contract.Effect{}, rec.CompletedEffects...)
	rec.UnknownEffects = append([]contract.Effect{}, rec.UnknownEffects...)
	return rec
}

// State is the current state.
func (j *Journal) State() string { return j.rec.State }

func (j *Journal) save() error {
	if err := validateLocal(j.rec); err != nil {
		return &SaveError{Err: err}
	}
	if err := j.store.records.Save(j.rec); err != nil {
		return &SaveError{Err: err}
	}
	return nil
}

func (j *Journal) touch() {
	stamp := j.now().UTC()
	if previous, err := time.Parse(time.RFC3339Nano, j.rec.UpdatedAt); err == nil && stamp.Before(previous) {
		stamp = previous
	}
	j.rec.UpdatedAt = stamp.Format(time.RFC3339Nano)
}

// Advance moves a non-terminal record to the next non-terminal state (or to
// inspected) and, where step is not empty, confirms that step.
func (j *Journal) Advance(state, step string) error {
	j.rec.State = state
	if step != "" {
		j.rec.LastConfirmedStep = step
	}
	j.touch()
	return j.save()
}

// Confirm records a confirmed effect and the step it completes, in state
// executing.
func (j *Journal) Confirm(resource, action, step string) error {
	j.settleUnknown(resource, action)
	j.rec.CompletedEffects = append(j.rec.CompletedEffects, contract.Effect{Resource: resource, Action: action, Status: "confirmed"})
	if step != "" {
		j.rec.LastConfirmedStep = step
	}
	j.touch()
	return j.save()
}

// Expect records, before the action, an effect that may have happened if the
// process stops now (status unknown).
func (j *Journal) Expect(resource, action string) error {
	j.rec.UnknownEffects = append(j.rec.UnknownEffects, contract.Effect{Resource: resource, Action: action, Status: "unknown"})
	j.touch()
	return j.save()
}

func (j *Journal) settleUnknown(resource, action string) {
	kept := j.rec.UnknownEffects[:0:0]
	for _, effect := range j.rec.UnknownEffects {
		if effect.Resource != resource || effect.Action != action {
			kept = append(kept, effect)
		}
	}
	j.rec.UnknownEffects = kept
}

// MarkUnknown keeps an effect as unknown (a failed or unverifiable action).
func (j *Journal) MarkUnknown(resource, action string) {
	for _, effect := range j.rec.UnknownEffects {
		if effect.Resource == resource && effect.Action == action {
			return
		}
	}
	j.rec.UnknownEffects = append(j.rec.UnknownEffects, contract.Effect{Resource: resource, Action: action, Status: "unknown"})
}

// Finish moves the record to the terminal state of the result and stores the
// result. Where the core transitions do not allow the move directly (the
// success of an executing record, or via is true), the record passes
// through inspected first.
func (j *Journal) Finish(result contract.Result, via bool) error {
	target := string(result.Outcome)
	result.Evidence = []string{"operation-record:" + j.rec.OperationID}
	if result.Outcome == contract.Partial {
		j.rec.CompletedEffects = append([]contract.Effect{}, *result.CompletedEffects...)
		j.rec.UnknownEffects = append([]contract.Effect{}, *result.UnknownEffects...)
	}
	direct := map[string][]string{
		"validated":  {"failed", "refused"},
		"authorized": {"no_change", "failed", "refused"},
		"executing":  {"partial", "failed", "cancelled", "timed_out"},
	}
	allowed := false
	for _, state := range direct[j.rec.State] {
		allowed = allowed || state == target
	}
	if via || !allowed {
		if j.rec.State != "inspected" {
			if err := j.Advance("inspected", ""); err != nil {
				return err
			}
		}
	}
	j.rec.State = target
	j.rec.Result = &result
	j.touch()
	return j.save()
}

func validateLocal(rec operation.OperationRecord) error {
	if rec.ConfigPath == "" {
		return errors.New("a local record names its configuration path")
	}
	if !stepSet[rec.LastConfirmedStep] {
		return fmt.Errorf("unknown step %q", rec.LastConfirmedStep)
	}
	if len(rec.Resources) != 0 || rec.PolicyDigest != "" || rec.GrantID != "" || rec.Executor != Executor || rec.Operation != contract.RefreshWorkspace {
		return errors.New("not a local refresh record")
	}
	for _, effect := range append(append([]contract.Effect{}, rec.CompletedEffects...), rec.UnknownEffects...) {
		if !effectPattern.MatchString(effect.Resource) || !effectActions[effect.Action] {
			return fmt.Errorf("unknown effect %s %s", effect.Action, effect.Resource)
		}
	}
	return nil
}

// Terminal reports whether a record state is terminal.
func Terminal(state string) bool {
	switch state {
	case "succeeded", "no_change", "failed", "cancelled", "partial", "timed_out", "refused", "rebuild_required":
		return true
	}
	return false
}

// Settle drops the unknown effects of a resource that a restore undid.
func (j *Journal) Settle(resource string) {
	kept := j.rec.UnknownEffects[:0:0]
	for _, effect := range j.rec.UnknownEffects {
		if effect.Resource != resource {
			kept = append(kept, effect)
		}
	}
	j.rec.UnknownEffects = kept
}

// SettleAll drops every unknown effect (the restore undid all of them).
func (j *Journal) SettleAll() { j.rec.UnknownEffects = []contract.Effect{} }
