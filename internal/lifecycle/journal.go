package lifecycle

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// Executor is record.executor.
const Executor = "aibox"

// The steps of record.steps (LC-104).
const (
	StepValidated      = "validated"
	StepAuthorized     = "authorized"
	StepRevalidated    = "revalidated"
	StepPreflight      = "preflight_confirmed"
	StepBuild          = "build_confirmed"
	StepUp             = "up_confirmed"
	StepStop           = "stop_confirmed"
	StepRemove         = "remove_confirmed"
	StepInspected      = "inspected"
	StepReconciled     = "reconciled"
	StepPurge          = "purge_confirmed"
	warningReplayed    = "replayed_result"
	warningReconciled  = "interrupted_operation_reconciled"
	resourceUnresolved = "unresolved"
)

var effectResourcePattern = regexp.MustCompile(`^(container|image):([0-9a-f]{64}|sha256:[0-9a-f]{64}|unresolved)$|^volume:aibox-home-[0-9a-v]{52}$`)

var effectActions = []string{"build", "up", "stop", "remove", "purge", "inspect"}

// SaveError is a record that could not be saved (LC-105): before the first
// effect the operation is refused with operation_record_unavailable, after an
// effect it is partial.
type SaveError struct{ Err error }

func (e *SaveError) Error() string { return "the operation record cannot be saved" }
func (e *SaveError) Unwrap() error { return e.Err }

// Header is the immutable request identity of a record (OPC-054, LC-103).
type Header struct {
	OperationID        string
	RequestFingerprint string
	Operation          contract.Operation
	ProjectRoot        string
	ConfigPath         string
	InputDigest        string
	PolicyDigest       string
	GrantID            string
}

// Journal is the write-ahead record of one operation. The caller holds the
// environment lock from OpenJournal to the terminal Finish. Every method that
// saves returns a *SaveError where the store refuses the record.
type Journal struct {
	store *operation.OperationRecordStore
	rec   operation.OperationRecord
	now   func() time.Time
	obs   *MutationObserver
}

// RequestFingerprint is LC-106: sha256: and the hex SHA-256 of the canonical
// JSON (sorted keys, no insignificant white space) of the normalized request
// without its `requestId` member. normalized is any JSON-serializable value.
func RequestFingerprint(normalized any) (string, error) {
	data, err := json.Marshal(normalized)
	if err != nil {
		return "", err
	}
	var value any
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.UseNumber()
	if err := decoder.Decode(&value); err != nil {
		return "", err
	}
	if object, ok := value.(map[string]any); ok {
		delete(object, "requestId")
	}
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil { // maps encode with sorted keys
		return "", err
	}
	sum := sha256.Sum256(bytes.TrimRight(buf.Bytes(), "\n"))
	return "sha256:" + hex.EncodeToString(sum[:]), nil
}

// OpenJournal persists, before anything else under the lock, the record in
// state `validated` (LC-103). now may be nil.
func OpenJournal(store *operation.OperationRecordStore, h Header, now func() time.Time) (*Journal, error) {
	return openJournal(store, h, now, nil)
}

// MutationObserver receives the observable steps of a mutation: Lock gets
// "lock.waiting" and "lock.acquired", Saved every saved record (state and
// lastConfirmedStep), Effect every recorded effect with status unknown or
// confirmed. Any member may be nil.
type MutationObserver struct {
	Lock   func(event string)
	Saved  func(state, step string)
	Effect func(resource, action, status string)
}

func openJournal(store *operation.OperationRecordStore, h Header, now func() time.Time, obs *MutationObserver) (*Journal, error) {
	if now == nil {
		now = time.Now
	}
	stamp := now().UTC().Format(time.RFC3339Nano)
	j := &Journal{store: store, now: now, obs: obs, rec: operation.OperationRecord{
		SchemaVersion: operation.OperationRecordSchemaVersion, OperationID: h.OperationID,
		RequestFingerprint: h.RequestFingerprint, Operation: h.Operation, ProjectRoot: h.ProjectRoot,
		ConfigPath: h.ConfigPath, InputDigest: h.InputDigest, PolicyDigest: h.PolicyDigest, GrantID: h.GrantID,
		CreatedAt: stamp, UpdatedAt: stamp, Executor: Executor, State: "validated", LastConfirmedStep: StepValidated,
		Resources: []operation.Resource{}, CompletedEffects: []contract.Effect{}, UnknownEffects: []contract.Effect{},
	}}
	if err := j.save(); err != nil {
		return nil, err
	}
	return j, nil
}

// Record returns a copy of the current record.
func (j *Journal) Record() operation.OperationRecord { return cloneRecord(j.rec) }

// State is the current record state.
func (j *Journal) State() string { return j.rec.State }

// Effects are copies of the completed and the unknown effects, for the
// partial result.
func (j *Journal) Effects() (completed, unknown []contract.Effect) {
	return append([]contract.Effect{}, j.rec.CompletedEffects...), append([]contract.Effect{}, j.rec.UnknownEffects...)
}

// SetInputFiles sets the input files of the next save.
func (j *Journal) SetInputFiles(files []operation.InputFile) { j.rec.InputFiles = files }

// Delegating saves that a delegated build or up is about to start.
func (j *Journal) Delegating() error {
	j.rec.DelegatedCall = true
	return j.save()
}

// Pausing saves the ID of a container before its pause.
func (j *Journal) Pausing(id string) error {
	if !contains(j.rec.PausedContainers, id) {
		j.rec.PausedContainers = append(j.rec.PausedContainers, id)
	}
	return j.save()
}

// Unpaused removes the ID of a container that inspection shows unpaused.
func (j *Journal) Unpaused(id string) error {
	j.rec.PausedContainers = without(j.rec.PausedContainers, id)
	return j.save()
}

// Keep saves the record in the non-terminal state that it has, for a container
// that stays paused.
func (j *Journal) Keep() error { return j.save() }

func without(list []string, id string) []string {
	var out []string
	for _, one := range list {
		if one != id {
			out = append(out, one)
		}
	}
	return out
}

func cloneRecord(r operation.OperationRecord) operation.OperationRecord {
	r.InputFiles = append([]operation.InputFile(nil), r.InputFiles...)
	r.PausedContainers = append([]string(nil), r.PausedContainers...)
	r.Resources = append([]operation.Resource{}, r.Resources...)
	r.CompletedEffects = append([]contract.Effect{}, r.CompletedEffects...)
	r.UnknownEffects = append([]contract.Effect{}, r.UnknownEffects...)
	return r
}

func (j *Journal) save() error {
	updated := j.now().UTC()
	if previous, err := time.Parse(time.RFC3339Nano, j.rec.UpdatedAt); err == nil && updated.Before(previous) {
		updated = previous
	}
	j.rec.UpdatedAt = updated.Format(time.RFC3339Nano)
	if err := j.store.Save(j.rec); err != nil {
		return &SaveError{Err: err}
	}
	if j.obs != nil && j.obs.Saved != nil {
		j.obs.Saved(j.rec.State, j.rec.LastConfirmedStep)
	}
	return nil
}

func (j *Journal) effect(resource, action, status string) {
	if j.obs != nil && j.obs.Effect != nil {
		j.obs.Effect(resource, action, status)
	}
}

// Authorize saves `authorized`.
func (j *Journal) Authorize() error {
	j.rec.State, j.rec.LastConfirmedStep = "authorized", StepAuthorized
	return j.save()
}

// Revalidated saves the step `revalidated` after the second digest and
// identity check (state stays `authorized`).
func (j *Journal) Revalidated() error {
	j.rec.LastConfirmedStep = StepRevalidated
	return j.save()
}

// SetResources replaces the resource list of the next save: bounded identity
// and observed state only.
func (j *Journal) SetResources(resources []operation.Resource) {
	j.rec.Resources = append([]operation.Resource{}, resources...)
}

// WriteAhead saves state `executing` with one unknown effect for the native
// effect or delegated child that is about to start (LC-104). The resource has
// the form of record.effectResource; an `up` of a container that exists uses
// container:<ID> and only a creation container:unresolved (LC-354).
func (j *Journal) WriteAhead(resource, action string) error {
	if !effectResourcePattern.MatchString(resource) || !contains(effectActions, action) {
		return &SaveError{Err: errors.New("the effect is not valid")}
	}
	entry := contract.Effect{Resource: resource, Action: action, Status: "unknown"}
	if !hasEffect(j.rec.UnknownEffects, entry) {
		j.rec.UnknownEffects = append(j.rec.UnknownEffects, entry)
	}
	j.rec.State = "executing"
	if err := j.save(); err != nil {
		return err
	}
	j.effect(resource, action, "unknown")
	return nil
}

// Confirm moves the unknown effect to completedEffects with status confirmed
// after the caller's own inspection confirmed it, sets lastConfirmedStep and
// saves. newResource, where not empty, replaces the resource of the effect
// (container:unresolved by container:<ID>).
func (j *Journal) Confirm(resource, newResource, action, step string) error {
	if newResource == "" {
		newResource = resource
	}
	if !effectResourcePattern.MatchString(newResource) {
		return &SaveError{Err: errors.New("the effect is not valid")}
	}
	remaining := j.rec.UnknownEffects[:0:0]
	for _, entry := range j.rec.UnknownEffects {
		if entry.Resource == resource && entry.Action == action {
			continue
		}
		remaining = append(remaining, entry)
	}
	j.rec.UnknownEffects = remaining
	done := contract.Effect{Resource: newResource, Action: action, Status: "confirmed"}
	if !hasEffect(j.rec.CompletedEffects, done) {
		j.rec.CompletedEffects = append(j.rec.CompletedEffects, done)
	}
	j.rec.LastConfirmedStep = step
	if err := j.save(); err != nil {
		return err
	}
	j.effect(newResource, action, "confirmed")
	return nil
}

// Drop removes an unknown effect that is observed not to have happened, and
// lists it nowhere (LC-354, LC-313).
func (j *Journal) Drop(resource, action string) error {
	remaining := j.rec.UnknownEffects[:0:0]
	for _, entry := range j.rec.UnknownEffects {
		if entry.Resource == resource && entry.Action == action {
			continue
		}
		remaining = append(remaining, entry)
	}
	j.rec.UnknownEffects = remaining
	return j.save()
}

func hasEffect(list []contract.Effect, e contract.Effect) bool {
	for _, entry := range list {
		if entry.Resource == e.Resource && entry.Action == e.Action {
			return true
		}
	}
	return false
}

// Inspected saves state `inspected` with step `inspected`.
func (j *Journal) Inspected() error {
	j.rec.State, j.rec.LastConfirmedStep = "inspected", StepInspected
	return j.save()
}

// TerminalState maps an outcome to the terminal record state.
func TerminalState(outcome contract.Outcome) string {
	switch outcome {
	case contract.Succeeded:
		return "succeeded"
	case contract.NoChange:
		return "no_change"
	case contract.RebuildRequired:
		return "rebuild_required"
	case contract.Failed:
		return "failed"
	case contract.Cancelled:
		return "cancelled"
	case contract.Partial:
		return "partial"
	case contract.Refused:
		return "refused"
	default:
		return "timed_out"
	}
}

func transitionAllowed(from, to string) bool {
	terminal := func(s string) bool {
		switch s {
		case "succeeded", "no_change", "failed", "cancelled", "partial", "timed_out", "refused", "rebuild_required":
			return true
		}
		return false
	}
	switch from {
	case "validated":
		return to == "authorized" || to == "refused" || to == "failed"
	case "authorized":
		return to == "executing" || to == "inspected" || to == "no_change" || to == "refused" || to == "failed"
	case "executing":
		return to == "inspected" || to == "partial" || to == "failed" || to == "cancelled" || to == "timed_out"
	case "inspected":
		return terminal(to)
	}
	return false
}

// Finish embeds the result and saves the terminal state of its outcome
// (LC-103, record.earlyTerminal). Where the transition of operation-core is
// not direct (a `succeeded` from `executing`, a `cancelled` from
// `authorized`), the record passes through `inspected` first, and a record
// still in `validated` through `authorized`.
func (j *Journal) Finish(result *contract.Result) error {
	target := TerminalState(result.Outcome)
	if !transitionAllowed(j.rec.State, target) {
		if j.rec.State == "validated" {
			if err := j.Authorize(); err != nil {
				return err
			}
		}
		if !transitionAllowed(j.rec.State, target) {
			if err := j.Inspected(); err != nil {
				return err
			}
		}
	}
	stored := *result
	j.rec.Result = &stored
	j.rec.State = target
	return j.save()
}

// ListEnvironment returns the records of one environment (same canonical root
// and configuration path), oldest first.
func ListEnvironment(store *operation.OperationRecordStore, root, configPath string) ([]operation.OperationRecord, error) {
	all, err := store.List()
	if err != nil {
		return nil, err
	}
	var out []operation.OperationRecord
	for _, rec := range all {
		if rec.ProjectRoot == root && rec.ConfigPath == configPath {
			out = append(out, rec)
		}
	}
	sortRecords(out)
	return out, nil
}

// sortRecords orders the records of an environment: oldest update first, then by operation ID.
func sortRecords(out []operation.OperationRecord) {
	sort.SliceStable(out, func(i, k int) bool {
		if out[i].UpdatedAt != out[k].UpdatedAt {
			return out[i].UpdatedAt < out[k].UpdatedAt
		}
		return out[i].OperationID < out[k].OperationID
	})
}

// IsTerminal reports whether a record state is terminal.
func IsTerminal(state string) bool {
	switch state {
	case "validated", "authorized", "executing", "inspected":
		return false
	}
	return true
}

// NewestNonTerminal is the evidence of LC-101: the newest non-terminal record
// of an environment, ordered as ListEnvironment.
func NewestNonTerminal(records []operation.OperationRecord) (operation.OperationRecord, bool) {
	for i := len(records) - 1; i >= 0; i-- {
		if !IsTerminal(records[i].State) {
			return records[i], true
		}
	}
	return operation.OperationRecord{}, false
}

// RecordedContainerIDs are the container IDs that records of an environment
// list in resources or effects (LC-044, LC-350).
func RecordedContainerIDs(records []operation.OperationRecord) map[string]bool {
	ids := map[string]bool{}
	for _, rec := range records {
		for _, r := range rec.Resources {
			if r.Kind == "container" && ValidContainerID(r.ID) {
				ids[r.ID] = true
			}
		}
		for _, list := range [][]contract.Effect{rec.CompletedEffects, rec.UnknownEffects} {
			for _, e := range list {
				if id, ok := strings.CutPrefix(e.Resource, "container:"); ok && ValidContainerID(id) {
					ids[id] = true
				}
			}
		}
	}
	return ids
}

// LatestMembers is LC-355: the container resources of the latest record of
// the environment that lists members (more than one container).
func LatestMembers(records []operation.OperationRecord) []operation.Resource {
	for i := len(records) - 1; i >= 0; i-- {
		var containers []operation.Resource
		for _, r := range records[i].Resources {
			if r.Kind == "container" && ValidContainerID(r.ID) {
				containers = append(containers, r)
			}
		}
		if len(containers) > 1 || (len(containers) == 1 && containers[0].Role == "sidecar") {
			return containers
		}
	}
	return nil
}

// RemovedByRecord is the evidence of LC-139: a record in state `succeeded` or
// `partial` whose completedEffects hold container:<id> with action `remove`
// and status confirmed. Records are expected after reconciliation (LC-354).
func RemovedByRecord(records []operation.OperationRecord, id string) bool {
	return removalRecord(records, id) != nil
}

// removalRecord is the first record that proves the removal of the container
// (LC-139), or nil.
func removalRecord(records []operation.OperationRecord, id string) *operation.OperationRecord {
	for i, rec := range records {
		if rec.State != "succeeded" && rec.State != "partial" {
			continue
		}
		for _, e := range rec.CompletedEffects {
			if e.Resource == "container:"+id && e.Action == "remove" && e.Status == "confirmed" {
				return &records[i]
			}
		}
	}
	return nil
}

// CreationInput is LC-136: the inputDigest of the record of the
// start_environment or rebuild_environment that created the container, and
// false where no such record is in the store.
func CreationInput(records []operation.OperationRecord, id string) (string, bool) {
	// the earliest record wins: a later `up` of a stopped container is a start
	// of the same container, not its creation
	for _, rec := range records {
		if rec.Operation != contract.StartEnvironment && rec.Operation != contract.RebuildEnvironment {
			continue
		}
		for _, e := range rec.CompletedEffects {
			if e.Resource == "container:"+id && e.Action == "up" && e.Status == "confirmed" {
				return rec.InputDigest, true
			}
		}
	}
	return "", false
}

// ReplayKind is the decision of LookupRequest.
type ReplayKind int

const (
	// ReplayNone means a new request: no record has the requestId.
	ReplayNone ReplayKind = iota
	// ReplaySaved means the saved result is returned unchanged (LC-107).
	ReplaySaved
	// ReplayNonTerminal means the record of the requestId is not terminal
	// (LC-109): busy where the lock is held, else reconcile and look again.
	ReplayNonTerminal
)

// Replay is the answer of LookupRequest.
type Replay struct {
	Kind   ReplayKind
	Result *contract.Result // for ReplaySaved, with the warning replayed_result
	Record operation.OperationRecord
}

// ReplayCheck carries what LC-107 and LC-108 compare against.
type ReplayCheck struct {
	RequestID          string
	RequestFingerprint string
	// InputDigest is the digest recomputed by read-only means.
	InputDigest string
	// ResourceID is the request's resourceId, "" where it has none.
	ResourceID string
	// ObservedState is the state of ResourceID that a read-only inspection
	// observed (StateRunning, StateStopped, StateUnknown or StateAbsent); it
	// is read only where the request has a resourceId and the record is
	// terminal (see LookupRequest).
	ObservedState func() (string, error)
}

// LookupRequest applies LC-107 to LC-109 to the store without the lock: it
// reads only. A terminal record with another fingerprint, another input
// digest or another observed state of the resource gives request_id_reused; a
// terminal record that matches gives the saved result with the warning
// `replayed_result` appended.
func LookupRequest(store *operation.OperationRecordStore, check ReplayCheck) (Replay, error) {
	rec, err := store.Read(check.RequestID)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return Replay{Kind: ReplayNone}, nil
		}
		return Replay{}, refuse(CodeRecordUnavailable, "the operation record cannot be read")
	}
	if rec.RequestFingerprint != check.RequestFingerprint {
		return Replay{}, refuse(CodeRequestIDReused, "the requestId names a request with other content")
	}
	if !IsTerminal(rec.State) {
		return Replay{Kind: ReplayNonTerminal, Record: rec}, nil
	}
	if rec.InputDigest != check.InputDigest {
		return Replay{}, refuse(CodeRequestIDReused, "the declared input changed since the request was recorded")
	}
	if check.ResourceID != "" {
		if check.ObservedState == nil {
			return Replay{}, refuse(CodeInternal, "the replay check has no observation")
		}
		observed, err := check.ObservedState()
		if err != nil {
			return Replay{}, err
		}
		saved, found := "", false
		for _, r := range rec.Resources {
			if r.Kind == "container" && r.ID == check.ResourceID {
				saved, found = r.State, true
			}
		}
		if !found || saved != observed {
			return Replay{}, refuse(CodeRequestIDReused, "the container of the request is no longer in the recorded state")
		}
	}
	if rec.Result == nil {
		return Replay{}, refuse(CodeInternal, "the terminal record holds no result")
	}
	result := *rec.Result
	result.Warnings = append(append([]string{}, result.Warnings...), warningReplayed)
	return Replay{Kind: ReplaySaved, Result: &result, Record: rec}, nil
}

// Observer is what reconciliation reads (LC-353); it never writes.
type Observer interface {
	Inspect(ctx context.Context, id string) (*Container, error)
	Exists(ctx context.Context, id string) (bool, error)
	InspectVolume(ctx context.Context, name string) (*Volume, error)
	// Candidates discovers the containers of LC-041 (and LC-337 for Compose).
	Candidates(ctx context.Context) ([]*Container, error)
}

// RuntimeObserver adapts a Runtime and an environment to Observer.
type RuntimeObserver struct {
	*Runtime
	Spec EnvSpec
}

// Candidates implements Observer.
func (o RuntimeObserver) Candidates(ctx context.Context) ([]*Container, error) {
	d, err := o.Runtime.Discover(ctx, o.Spec)
	if err != nil {
		return nil, err
	}
	return d.Candidates, nil
}

// ReconcileParams are the fixed inputs of Reconcile.
type ReconcileParams struct {
	// Unpause unpauses one container that a stale record paused, where it
	// still exists, is paused and carries the labels of the environment.
	Unpause func(ctx context.Context, id string) error
	Store   *operation.OperationRecordStore
	// Self is the operation ID of the current request, whose record is skipped.
	Self       string
	Root       string
	ConfigPath string
	RuntimeCtx string // runtime context name for the embedded results
	Observer   Observer
	Now        func() time.Time
}

// Reconciled is one record that Reconcile saved.
type Reconciled struct {
	OperationID string
	State       string
}

// Reconcile is LC-120 to LC-122 and LC-353 to LC-355: under the lock, for
// every non-terminal record of the environment other than the current one it
// observes the resource of each unknown effect read-only, promotes an effect
// whose postcondition holds, drops one observed not to have happened, saves
// the record as partial (from executing or inspected) or failed (from
// validated or authorized) with step `reconciled` and an embedded result. An
// effect that cannot be classified ends with recovery_required and leaves
// that record non-terminal. The caller adds the warning
// `interrupted_operation_reconciled` to its own result where the returned
// list is not empty.
func Reconcile(ctx context.Context, p ReconcileParams) ([]Reconciled, error) {
	records, err := ListEnvironment(p.Store, p.Root, p.ConfigPath)
	if err != nil {
		return nil, refuse(CodeRecordUnavailable, "the operation records cannot be read")
	}
	now := p.Now
	if now == nil {
		now = time.Now
	}
	var done []Reconciled
	for _, rec := range records {
		if rec.OperationID == p.Self || IsTerminal(rec.State) {
			continue
		}
		// first, before any observation: unpause what the record paused
		for _, id := range append([]string(nil), rec.PausedContainers...) {
			if p.Unpause == nil {
				return done, recoveryRequired(rec.OperationID)
			}
			if err := p.Unpause(ctx, id); err != nil {
				return done, recoveryRequired(rec.OperationID)
			}
			rec.PausedContainers = without(rec.PausedContainers, id)
			j := &Journal{store: p.Store, rec: rec, now: now}
			if err := j.save(); err != nil {
				return done, refuse(CodeRecordUnavailable, "the reconciled record cannot be saved")
			}
			rec = j.rec
		}
		next, err := reconcileRecord(ctx, p, rec)
		if err != nil {
			return done, err
		}
		j := &Journal{store: p.Store, rec: next, now: now}
		if err := j.save(); err != nil {
			return done, refuse(CodeRecordUnavailable, "the reconciled record cannot be saved")
		}
		done = append(done, Reconciled{OperationID: rec.OperationID, State: next.State})
	}
	return done, nil
}

func recoveryRequired(id string) *refusal {
	r := refuse(CodeRecoveryRequired, "an unfinished operation of this environment cannot be reconciled")
	r.evidence = []string{"operation-record:" + id}
	return r
}

func reconcileRecord(ctx context.Context, p ReconcileParams, rec operation.OperationRecord) (operation.OperationRecord, error) {
	next := cloneRecord(rec)
	next.UnknownEffects = []contract.Effect{}
	for _, effect := range rec.UnknownEffects {
		kind, name, _ := strings.Cut(effect.Resource, ":")
		switch {
		case effect.Action == "build" && name == resourceUnresolved:
			next.UnknownEffects = append(next.UnknownEffects, effect) // not observable (LC-353)
		case effect.Action == "purge" && kind == "volume":
			volume, err := p.Observer.InspectVolume(ctx, name)
			if err != nil {
				return rec, recoveryRequired(rec.OperationID)
			}
			if volume == nil {
				promote(&next, effect, effect.Resource)
			}
		case kind == "container" && (effect.Action == "stop" || effect.Action == "up") && name != resourceUnresolved:
			c, err := p.Observer.Inspect(ctx, name)
			absent := errors.Is(err, ErrNotFound)
			if err != nil && !absent {
				return rec, recoveryRequired(rec.OperationID)
			}
			switch {
			case effect.Action == "stop" && (absent || c.State == StateStopped):
				promote(&next, effect, effect.Resource)
				setResourceState(&next, name, ternary(absent, StateAbsent, StateStopped))
			case effect.Action == "up" && !absent && c.State == StateRunning:
				promote(&next, effect, effect.Resource)
				setResourceState(&next, name, StateRunning)
			}
		case kind == "container" && effect.Action == "remove" && name != resourceUnresolved:
			present, err := p.Observer.Exists(ctx, name)
			if err != nil {
				return rec, recoveryRequired(rec.OperationID)
			}
			if !present {
				promote(&next, effect, effect.Resource)
				setResourceState(&next, name, StateAbsent)
			}
		case kind == "container" && effect.Action == "up": // container:unresolved
			candidates, err := p.Observer.Candidates(ctx)
			if err != nil || len(candidates) > 1 {
				return rec, recoveryRequired(rec.OperationID)
			}
			created, _ := time.Parse(time.RFC3339Nano, rec.CreatedAt)
			if len(candidates) == 1 && !candidates[0].Created.Before(created) {
				c := candidates[0]
				promote(&next, effect, "container:"+c.ID)
				next.Resources = append(next.Resources, operation.Resource{Kind: "container", ID: c.ID, Role: "primary", State: c.State, Owned: true})
			}
		default:
			return rec, recoveryRequired(rec.OperationID)
		}
	}
	if rec.State == "executing" || rec.State == "inspected" {
		next.State = "partial"
	} else {
		next.State = "failed"
	}
	next.LastConfirmedStep = StepReconciled
	next.Result = reconciledResult(p, next)
	return next, nil
}

func ternary(cond bool, a, b string) string {
	if cond {
		return a
	}
	return b
}

// promote moves effect to the completed list under resource, without
// duplicating one that is already there.
func promote(rec *operation.OperationRecord, effect contract.Effect, resource string) {
	done := contract.Effect{Resource: resource, Action: effect.Action, Status: "confirmed"}
	if !hasEffect(rec.CompletedEffects, done) {
		rec.CompletedEffects = append(rec.CompletedEffects, done)
	}
}

func setResourceState(rec *operation.OperationRecord, id, state string) {
	for i := range rec.Resources {
		if rec.Resources[i].ID == id && rec.Resources[i].Kind == "container" {
			rec.Resources[i].State = state
		}
	}
}

// reconciledResult is the envelope that a reconciled record embeds. The
// initiator of the interrupted request is not stored in a record; a grant ID
// of the form cli-<requestId> marks a CLI request.
func reconciledResult(p ReconcileParams, rec operation.OperationRecord) *contract.Result {
	initiator := "mcp"
	if strings.HasPrefix(rec.GrantID, "cli-") {
		initiator = "cli"
	}
	outcome := contract.Failed
	if rec.State == "partial" {
		outcome = contract.Partial
	}
	target := &contract.Target{Scope: "operator", WorkspaceRoot: rec.ProjectRoot, RuntimeContext: p.RuntimeCtx}
	for _, r := range rec.Resources {
		if r.Kind == "container" && r.Role == "primary" {
			target.ResourceID = r.ID
		}
	}
	result := &contract.Result{
		SchemaVersion: contract.ResultSchemaVersion, Operation: rec.Operation, RequestID: rec.OperationID,
		Actors: contract.Actors{Initiator: initiator, Executor: Executor}, Target: target, InputDigest: rec.InputDigest,
		Outcome: outcome, ChangedResources: []string{}, Warnings: []string{warningReconciled},
		Evidence: []string{"operation-record:" + rec.OperationID},
		Error:    newError(CodeCancelled, outcome, "The operation was interrupted; the record was reconciled by a later request."),
	}
	if outcome == contract.Partial {
		completed := append([]contract.Effect{}, rec.CompletedEffects...)
		unknown := append([]contract.Effect{}, rec.UnknownEffects...)
		result.CompletedEffects, result.UnknownEffects = &completed, &unknown
	}
	return result
}
