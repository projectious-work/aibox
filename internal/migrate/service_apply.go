package migrate

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// Seams are the test inputs of MG-141. A product build leaves them zero.
type Seams struct {
	Faults        Faults
	HasFaults     bool
	CreateCaps    []string
	HasCreateCaps bool
	FreeBytes     int64
	HasFreeBytes  bool
	LockHeld      bool
	// Hook is called with each output path after staging and directly before the comparison of the activation (tests edit a file there).
	Hook func(path string)
	// StepClock makes the journal time the stepping clock of the reference model.
	StepClock bool
	// Effects receives the number of durable effects of the run that ends (also where it is cut off by a crash).
	Effects *int
}

// Authorization is the approval of an adapter that has no `--yes` (MG-081, MG-112): the identifier of the grant where the
// operator policy grants exactly this request, else the refusal.
type Authorization func() (grantID string, denied *contract.Error)

// ApplyRequest is the closed request of `migrate_apply` (MG-080).
type ApplyRequest struct {
	Meta                Meta
	ProjectRoot         string
	PlanID              string
	ExpectedInputDigest string
	DecisionsPath       string
	// Confirmed is the acknowledgement of every code of confirmation.acknowledges: the CLI flag --yes with the digest, or the
	// MCP policy grant for the exact digest (MG-081). aibox never prompts.
	Confirmed bool
	// Authorize, where set, decides instead of Confirmed.
	Authorize Authorization
}

// RollbackRequest is the closed request of `migrate_rollback`.
type RollbackRequest struct {
	Meta                Meta
	ProjectRoot         string
	PlanID              string
	ExpectedInputDigest string
	Confirmed           bool
	// Authorize, where set, decides instead of Confirmed.
	Authorize Authorization
}

var (
	planIDRE = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	digestRE = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
)

func (s *Service) faults() Faults {
	if s.Seams.HasFaults {
		return s.Seams.Faults
	}
	return NoFaults
}

// lockKeys are the keys of the environment lock (MG-082): the canonical project root, the file `.devcontainer/devcontainer.json`
// and the endpoint fingerprint. The lock of operation-core needs a file that exists, and that file is the one that the
// migration may create; the key therefore also holds `aibox.toml`, which the migration never replaces, taken first (a
// fixed order), so that a project that has no definition yet is locked as well (reading R-4). Each key is taken where its
// file is a regular one: a migrated project stays reachable after its v0 settings file is removed. With neither there is
// no key.
func lockKeys(root, endpoint string) []operation.LockKey {
	var keys []operation.LockKey
	add := func(name string) {
		p := filepath.Join(root, name)
		if fi, err := os.Lstat(p); err == nil && fi.Mode().IsRegular() {
			keys = append(keys, operation.LockKey{ProjectRoot: root, ConfigPath: p, Endpoint: endpoint})
		}
	}
	add("aibox.toml")
	if dir, err := os.Lstat(filepath.Join(root, ".devcontainer")); err == nil && dir.IsDir() {
		add(".devcontainer/devcontainer.json")
	}
	return keys
}

// lockedOp takes the identity of the engine and the exclusive environment lock (MG-082, MG-105). The result is non-nil
// where the operation must end before any effect.
func (s *Service) lockedOp(ctx context.Context, meta Meta, op contract.Operation, root string) (release func(), refusal *contract.Result) {
	endpoint := ""
	var err error
	if s.Endpoint != nil {
		endpoint, err = s.Endpoint(ctx)
	}
	if s.Endpoint == nil || err != nil || endpoint == "" {
		r := s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("dependency_missing", "missing_dependency", "The container engine does not answer the identity query that the environment lock needs.", "install_dependency", false)})
		return nil, &r
	}
	busy := func() (func(), *contract.Result) {
		r := s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("busy", "internal", "The environment lock is held by another operation.", "inspect_operation", true)})
		return nil, &r
	}
	if s.Seams.LockHeld {
		return busy()
	}
	if err := os.MkdirAll(s.LockDir, 0o700); err != nil {
		r := s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("io_error", "internal", "The directory of the environment locks cannot be made.", "manual_recovery", false)})
		return nil, &r
	}
	var held []*operation.Lock
	releaseAll := func() {
		for i := len(held) - 1; i >= 0; i-- {
			_ = held[i].Release()
		}
	}
	keys := lockKeys(root, endpoint)
	if len(keys) == 0 {
		r := s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("io_error", "internal", "The environment lock cannot be taken: neither aibox.toml nor .devcontainer/devcontainer.json is a regular file; put aibox.toml back and repeat.", "manual_recovery", false)})
		return nil, &r
	}
	for _, key := range keys {
		var lock *operation.Lock
		if s.LockWait > 0 {
			wctx, cancel := context.WithTimeout(ctx, s.LockWait)
			lock, err = operation.Acquire(wctx, s.LockDir, key)
			if err != nil && ctx.Err() == nil && wctx.Err() != nil {
				err = operation.ErrBusy
			}
			cancel()
		} else {
			lock, err = operation.TryAcquire(ctx, s.LockDir, key)
		}
		if err != nil {
			releaseAll()
			switch {
			case errors.Is(err, operation.ErrBusy):
				return busy()
			case ctx.Err() != nil:
				r := s.interrupted(meta, op, ctx.Err())
				return nil, &r
			}
			r := s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("io_error", "internal", "The environment lock cannot be taken.", "manual_recovery", false)})
			return nil, &r
		}
		held = append(held, lock)
	}
	return releaseAll, nil
}

// recorder writes the operation record (MG-113): the states of operation-core@v1 and the non-secret members of the plan.
type recorder struct {
	store    *operation.OperationRecordStore
	rec      operation.OperationRecord
	now      func() time.Time
	progress func(step string)
	// While holding, nothing is saved: the request has no grant, and a refusal for that reason leaves no record (LC-087).
	holding bool
	held    []operation.OperationRecord
	steps   []string
	dropped bool
}

func (s *Service) openRecord(meta Meta, op contract.Operation, root, digest, planID, grantID string, holding bool) *recorder {
	if s.Store == nil {
		return nil
	}
	meta = meta.withDefaults()
	fp := sha256.Sum256([]byte(Canon(O("operation", string(op), "projectRoot", root, "planId", planID, "expectedInputDigest", digest))))
	now := s.nowTime()
	if !digestRE.MatchString(digest) {
		digest = "sha256:" + strings.Repeat("0", 64)
	}
	r := &recorder{store: s.Store, now: s.nowTime, progress: s.Progress, holding: holding, rec: operation.OperationRecord{
		SchemaVersion: operation.OperationRecordSchemaVersion, OperationID: meta.RequestID, RequestFingerprint: "sha256:" + hex.EncodeToString(fp[:]),
		Operation: op, ProjectRoot: root, InputDigest: digest, GrantID: grantID, CreatedAt: now.Format(time.RFC3339Nano), UpdatedAt: now.Format(time.RFC3339Nano),
		Executor: "aibox", State: "validated", LastConfirmedStep: "validated",
		Resources: []operation.Resource{}, CompletedEffects: []contract.Effect{}, UnknownEffects: []contract.Effect{},
	}}
	if err := r.save("validated"); err != nil {
		return nil
	}
	return r
}

// save stores the record as it stands, or keeps it while the recorder holds. step is the step of progress.mapping.
func (r *recorder) save(step string) error {
	if r.holding {
		r.held, r.steps = append(r.held, r.rec), append(r.steps, step)
		return nil
	}
	if err := r.store.Save(r.rec); err != nil {
		return err
	}
	r.notify(step)
	return nil
}

// notify reports the four steps of progress.mapping (OI-148); the other steps of the record send nothing.
func (r *recorder) notify(step string) {
	switch step {
	case "validated", "authorized", "executing", "inspected":
		if r.progress != nil {
			r.progress(step)
		}
	}
}

func (r *recorder) release() {
	if !r.holding {
		return
	}
	r.holding = false
	for i, snapshot := range r.held {
		if r.store.Save(snapshot) == nil {
			r.notify(r.steps[i])
		}
	}
}

// drop forgets the held record: the request was refused for its approval.
func (r *recorder) drop() {
	if r != nil {
		r.dropped, r.held, r.steps = true, nil, nil
	}
}

func (r *recorder) step(state, step string) {
	if r == nil {
		return
	}
	r.rec.State, r.rec.LastConfirmedStep, r.rec.UpdatedAt = state, step, r.now().Format(time.RFC3339Nano)
	_ = r.save(step)
}

func (r *recorder) finish(res contract.Result, completed, unknown []contract.Effect) contract.Result {
	if r == nil || r.dropped {
		return res
	}
	own := "operation-record:" + r.rec.OperationID
	res.Evidence = append(res.Evidence, own)
	switch res.Outcome { // the transitions of operation-core@v1: executing ends in inspected, partial, failed, cancelled or timed_out
	case contract.Succeeded, contract.NoChange, contract.Refused:
		if r.rec.State == "executing" {
			r.step("inspected", "inspected")
		}
	}
	r.rec.State, r.rec.LastConfirmedStep, r.rec.UpdatedAt = string(res.Outcome), "recorded", r.now().Format(time.RFC3339Nano)
	if completed != nil {
		r.rec.CompletedEffects = completed
	}
	if unknown != nil {
		r.rec.UnknownEffects = unknown
	}
	rc := res
	r.rec.Result = &rc
	_ = r.save("recorded")
	r.release()
	return res
}

// cliGrant is the grant identifier of the CLI invocation as approval (LC-083).
func cliGrant(meta Meta) string {
	id := "cli-" + meta.withDefaults().RequestID
	return id[:min(len(id), 128)]
}

// namesPlan says whether the digest and the identifier name the recorded plan of the root, or the plan of its current
// sources. It reads only.
func (s *Service) namesPlan(op contract.Operation, root, planID, digest, decisionsPath string) bool {
	if manifest, err := ReadManifest(s.StateRoot, planID); err == nil && docString(manifest, "source.root") == root &&
		docString(manifest, "confirmation.digest") == digest {
		return true
	}
	if op != contract.MigrateApply || planID != "mg-"+digest[7:27] {
		return false
	}
	pl, perr, err := s.computePlan(root, decisionsPath)
	return err == nil && perr == nil && pl.Digest == digest
}

func (s *Service) unauthorized(meta Meta, op contract.Operation, denied *contract.Error) contract.Result {
	return s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: denied})
}

func (s *Service) nowTime() time.Time {
	if s.Clock != nil {
		return s.Clock().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) createCaps(root string) []string {
	if s.Seams.HasCreateCaps {
		return s.Seams.CreateCaps
	}
	return probeCreate(root)
}

// statFree asks the file system for its free space; a test replaces it.
var statFree = freeBytesOf

func freeBytesOf(dir string) int64 {
	for d := dir; ; d = filepath.Dir(d) {
		var st syscall.Statfs_t
		if err := syscall.Statfs(d, &st); err == nil {
			return int64(st.Bavail) * int64(st.Bsize)
		}
		if d == filepath.Dir(d) {
			return -1
		}
	}
}

func (s *Service) free(root string) int64 {
	if s.Seams.HasFreeBytes {
		return s.Seams.FreeBytes
	}
	a, b := statFree(root), statFree(filepath.Join(s.StateRoot, "aibox"))
	switch {
	case a < 0:
		return b
	case b < 0:
		return a
	case a < b:
		return a
	}
	return b
}

// withEffects lists what a run did before it stopped: the outcome stays what it is, and nothing that changed is left out
// (verification F5). A result carries the effect lists only where it is partial (OPC-012), so they are evidence lines
// here and members of the operation record.
func withEffects(res contract.Result, run *Run) contract.Result {
	for _, c := range run.completed {
		res.ChangedResources = append(res.ChangedResources, c.Resource)
		res.Evidence = append(res.Evidence, "completed "+c.Action+" "+c.Resource)
	}
	return res
}

func refusedResult(s *Service, meta Meta, op contract.Operation, x *refusedErr, doc *Obj, run *Run) contract.Result {
	message := x.message
	if n := len(run.completed); n > 0 && op == contract.MigrateRollback {
		message = fmt.Sprintf("%s %d file(s) are already rolled back.", message, n)
	}
	if x.code == "postcondition_failed" { // a staged definition did not validate, or a kept copy differs: nothing activated
		return withEffects(s.envelope(meta, op, contract.Failed, doc, envelopeOpts{err: errorOf("postcondition_failed", "internal", message, "manual_recovery", false), conflicts: x.findings, setConflict: true}), run)
	}
	cat := "incompatible"
	if x.code == "recovery_required" {
		cat = "partial_failure"
	}
	return withEffects(s.envelope(meta, op, contract.Refused, doc, envelopeOpts{err: errorOf(x.code, cat, message, x.next, false), conflicts: x.findings, setConflict: true}), run)
}

func ioFailure(s *Service, meta Meta, op contract.Operation, err error, run *Run, doc *Obj) contract.Result {
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
		code, cat, outcome, msg := "operation_cancelled", "interrupted", contract.Cancelled, "The operation was interrupted."
		if errors.Is(err, context.DeadlineExceeded) {
			code, cat, outcome, msg = "operation_timeout", "timeout", contract.TimedOut, "The operation exceeded its time limit."
		}
		if run != nil && len(run.completed) > 0 { // a change was made: partial (OPC-103); the plan stays resumable
			changed := make([]string, len(run.completed))
			for i, c := range run.completed {
				changed[i] = c.Resource
			}
			return s.envelope(meta, op, contract.Partial, doc, envelopeOpts{err: errorOf(code, cat, fmt.Sprintf("%s %d change(s) were made.", msg, len(run.completed)), "inspect_operation", true),
				changed: changed, completed: run.completed, unknown: run.unknown, partial: true})
		}
		return s.envelope(meta, op, outcome, doc, envelopeOpts{err: errorOf(code, cat, msg, "inspect_operation", true)})
	}
	code, text := "io_error", err.Error()
	var errno syscall.Errno
	if errors.As(err, &errno) {
		text = errno.Error()
		if errno == syscall.ENOSPC {
			code = "no_space"
		}
	}
	text = strings.ToUpper(text[:1]) + text[1:]
	if run != nil && len(run.completed) > 0 {
		changed := make([]string, len(run.completed))
		for i, c := range run.completed {
			changed[i] = c.Resource
		}
		return s.envelope(meta, op, contract.Partial, doc, envelopeOpts{err: errorOf(code, "partial_failure", fmt.Sprintf("%s; %d change(s) were made.", text, len(run.completed)), "inspect_operation", false),
			changed: changed, completed: run.completed, unknown: run.unknown, partial: true})
	}
	next := "manual_recovery"
	if code == "no_space" {
		next = "inspect_environment"
	}
	return s.envelope(meta, op, contract.Failed, doc, envelopeOpts{err: errorOf(code, "internal", text+"; no project file was changed.", next, false)})
}

// resumeChanged says whether a resume still holds: the sources, the decisions and the content of every output equal those
// of the confirmed plan. An output that is already in its planned state is progress, not a change.
func resumeChanged(manifest, now *Obj, run *Run) bool {
	outs := map[string]bool{}
	for _, o := range Outputs(manifest) {
		outs[o.Path] = true
	}
	keep := func(doc *Obj) string {
		var kept []any
		for _, f := range asList(getOr(doc, "source.files", nil)) {
			if !outs[strOf(asObj(f), "path")] {
				kept = append(kept, f)
			}
		}
		return Canon(kept)
	}
	if keep(manifest) != keep(now) || !jsonEqual(manifest.M["decisions"], now.M["decisions"]) || !jsonEqual(manifest.M["privateOutputs"], now.M["privateOutputs"]) {
		return true
	}
	fresh := map[string]PlanOutput{}
	for _, o := range Outputs(now) {
		fresh[o.Path] = o
	}
	for _, o := range Outputs(manifest) {
		n, ok := fresh[o.Path]
		if ok && n.SHA256 != o.SHA256 {
			return true
		}
		if !ok {
			if c, present := run.cur(o.Path); !present || c != o.SHA256 {
				return true
			}
		}
	}
	for p := range fresh {
		if !outs[p] {
			return true
		}
	}
	return false
}

// Apply is `migrate_apply`: it recomputes the plan under the environment lock and continues only if its digest equals the
// confirmed one; a plan whose journal is in progress is resumed (MG-080, MG-086, MG-087).
func (s *Service) Apply(ctx context.Context, req ApplyRequest) contract.Result {
	op := contract.MigrateApply
	root, bad := canonicalProject(req.Meta, s, op, req.ProjectRoot, "", "")
	if bad != nil {
		return *bad
	}
	if !planIDRE.MatchString(req.PlanID) || !digestRE.MatchString(req.ExpectedInputDigest) {
		return invalidInput(s, req.Meta, op, "planId and expectedInputDigest must name a plan and its digest.")
	}
	if req.Authorize == nil && !req.Confirmed {
		return s.envelope(req.Meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("not_authorized", "denied", "The apply needs the confirmation of the digest (--yes with --digest, or the policy grant).", "request_authorization", false)})
	}
	if StateInside(s.StateRoot, root) {
		return invalidInput(s, req.Meta, op, "The per-user state directory lies inside the project, so the backups and private notes would be written into it; set XDG_STATE_HOME to a directory outside the project and repeat.")
	}
	if err := ctx.Err(); err != nil {
		return s.interrupted(req.Meta, op, err)
	}
	grantID, denied := cliGrant(req.Meta), (*contract.Error)(nil)
	if req.Authorize != nil {
		// without a grant for the plan that the request names: no lock, no record, no effect (LC-087); a stale digest is
		// reported as such below
		if grantID, denied = req.Authorize(); denied != nil && s.namesPlan(op, root, req.PlanID, req.ExpectedInputDigest, req.DecisionsPath) {
			return s.unauthorized(req.Meta, op, denied)
		}
	}
	release, refusal := s.lockedOp(ctx, req.Meta, op, root)
	if refusal != nil {
		return *refusal
	}
	defer release()
	rec := s.openRecord(req.Meta, op, root, req.ExpectedInputDigest, req.PlanID, grantID, denied != nil)
	rec.step("authorized", "authorized")
	rec.step("authorized", "locked")
	res, completed, unknown := s.applyLocked(ctx, req, root, rec, s.gate(req.Meta, op, rec, denied))
	return rec.finish(res, completed, unknown)
}

// gate is the last step before anything is reported as done or changed: a request without a grant ends here, although its
// digest was not the one of a plan before the lock.
func (s *Service) gate(meta Meta, op contract.Operation, rec *recorder, denied *contract.Error) func() *contract.Result {
	return func() *contract.Result {
		if denied == nil {
			return nil
		}
		rec.drop()
		r := s.unauthorized(meta, op, denied)
		return &r
	}
}

func (s *Service) applyLocked(ctx context.Context, req ApplyRequest, root string, rec *recorder, gate func() *contract.Result) (contract.Result, []contract.Effect, []contract.Effect) {
	op, meta := contract.MigrateApply, req.Meta
	pl, perr, err := s.computePlan(root, req.DecisionsPath)
	if err != nil {
		return invalidInput(s, meta, op, "The project root cannot be read."), nil, nil
	}
	if perr != nil {
		return s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf(perr.Code, perr.Category, perr.Message, perr.NextAction, false)}), nil, nil
	}
	rec.step("authorized", "revalidated")
	pid := "mg-" + req.ExpectedInputDigest[7:27]
	if req.PlanID != pid {
		// the identifier is the head of the digest (MG-011): a digest of another plan is a stale input; a digest of the
		// current plan that comes with another identifier names no plan
		if req.ExpectedInputDigest != pl.Digest && JournalState(s.StateRoot, pid) == jNone {
			return s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("input_changed", "invalid_input", "The confirmed digest differs from the plan of the current sources.", "edit_configuration", false)}), nil, nil
		}
		return s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("plan_not_found", "invalid_input", "No plan with that identifier is recorded for this project.", "inspect_operation", false)}), nil, nil
	}
	js := JournalState(s.StateRoot, pid)
	if js == jDamaged {
		return s.envelope(meta, op, contract.Refused, pl.Doc, envelopeOpts{err: errorOf("recovery_required", "partial_failure", "The journal of this plan is damaged.", "manual_recovery", false)}), nil, nil
	}
	if js == jRollingBack {
		return s.envelope(meta, op, contract.Refused, pl.Doc, envelopeOpts{err: errorOf("recovery_required", "partial_failure", "A rollback of this plan is in progress; finish it first.", "inspect_operation", false)}), nil, nil
	}
	proj, err := openTree(root)
	if err != nil {
		return invalidInput(s, meta, op, "The project root cannot be opened."), nil, nil
	}
	doc, texts, private := pl.Doc, pl.Texts, pl.Private
	manifest, merr := ReadManifest(s.StateRoot, pid)
	if (js == jInProgress || js == jCommitted) && merr == nil {
		// the identifier is only the head of the digest: the whole digest is the one that was confirmed and granted
		if req.ExpectedInputDigest != docString(manifest, "confirmation.digest") {
			return s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("input_changed", "invalid_input", "The confirmed digest differs from the recorded plan.", "inspect_operation", false)}), nil, nil
		}
		if r := gate(); r != nil {
			return *r, nil, nil
		}
		s.closeStale(root, pid, req.ExpectedInputDigest) // only a request that names this plan closes its records
		probe := newRun(proj, s.StateRoot, manifest, nil, nil, NoFaults, nil, nil)
		if js == jCommitted {
			var changed []Finding
			for _, o := range probe.outs {
				if c, present := probe.cur(o.Path); !present || c != o.SHA256 {
					changed = append(changed, newFinding("changed_during_apply", "differs from the plan", o.Path, "dest:"+o.Path, ""))
				}
			}
			if len(changed) > 0 {
				return s.envelope(meta, op, contract.Refused, manifest, envelopeOpts{err: errorOf("migration_conflict", "incompatible", fmt.Sprintf("%d migrated file(s) changed after the migration.", len(changed)), "edit_configuration", false), conflicts: changed, setConflict: true}), nil, nil
			}
			return s.envelope(meta, op, contract.NoChange, manifest, envelopeOpts{activated: true}), nil, nil
		}
		if resumeChanged(manifest, pl.Doc, probe) {
			return s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("input_changed", "invalid_input", "A source file changed since the plan; the plan cannot be resumed.", "edit_configuration", false)}), nil, nil
		}
		doc = manifest
	} else {
		if req.ExpectedInputDigest != pl.Digest {
			return s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("input_changed", "invalid_input", "The confirmed digest differs from the plan of the current sources.", "edit_configuration", false)}), nil, nil
		}
		if r := gate(); r != nil {
			return *r, nil, nil
		}
		s.closeStale(root, pid, req.ExpectedInputDigest)
		if n := planBlockers(pl.Doc); n > 0 {
			code, cat, next := "migration_conflict", "incompatible", "edit_configuration"
			if hasCode(pl.Findings, "migration_in_progress") {
				code, cat, next = "recovery_required", "partial_failure", "inspect_operation"
			}
			return s.envelope(meta, op, contract.Refused, pl.Doc, envelopeOpts{err: errorOf(code, cat, fmt.Sprintf("The plan has %d blocking finding(s).", n), next, false)}), nil, nil
		}
		if c := pl.Doc.M["counts"].(*Obj); c.M["create"] == 0 && c.M["replace"] == 0 {
			return s.envelope(meta, op, contract.NoChange, pl.Doc, envelopeOpts{activated: true}), nil, nil
		}
	}
	rec.step("executing", "executing")
	run := newRun(proj, s.StateRoot, doc, texts, private, s.faults(), s.Clock, s.createCaps(root))
	run.hook, run.step, run.ctx = s.Seams.Hook, s.Seams.StepClock, ctx
	if s.Seams.Effects != nil {
		defer func() { *s.Seams.Effects = run.n }()
	}
	out, err := run.Apply(s.free(root))
	var stopped *stoppedErr
	var refused *refusedErr
	switch {
	case err == nil:
		rec.step("inspected", "inspected")
		changed := make([]string, len(run.completed))
		for i, c := range run.completed {
			changed[i] = c.Resource
		}
		outcome := contract.Succeeded
		if out == "no_change" {
			outcome = contract.NoChange
		}
		return s.envelope(meta, op, outcome, doc, envelopeOpts{activated: true, changed: changed, evidence: []string{"planId " + docString(doc, "planId")}}), nil, nil
	case errors.As(err, &stopped):
		message := "A file differs from the plan; nothing was overwritten. Resume after you restore it, or roll back."
		if n := len(run.completed); n > 0 {
			message = fmt.Sprintf("A file differs from the plan and was not overwritten; %d file(s) are already migrated. Resume after you restore it, or roll back.", n)
		}
		res := s.envelope(meta, op, contract.Refused, doc, envelopeOpts{err: errorOf("migration_conflict", "incompatible", message, "inspect_operation", false),
			conflicts: []Finding{newFinding("changed_during_apply", "differs from the plan", stopped.path, "dest:"+stopped.path, "")}, setConflict: true})
		return withEffects(res, run), run.completed, run.unknown
	case errors.As(err, &refused):
		return refusedResult(s, meta, op, refused, doc, run), run.completed, run.unknown
	case IsCrash(err):
		panic(crashPanic{})
	}
	rec.step("inspected", "inspected")
	res := ioFailure(s, meta, op, err, run, doc)
	return res, run.completed, run.unknown
}

// crashPanic ends the process of the crash seam from inside a use case; only a build with the tag mgtest can raise it.
type crashPanic struct{}

// Rollback is `migrate_rollback` (MG-100 to MG-105).
func (s *Service) Rollback(ctx context.Context, req RollbackRequest) contract.Result {
	op := contract.MigrateRollback
	root, bad := canonicalProject(req.Meta, s, op, req.ProjectRoot, "", "")
	if bad != nil {
		return *bad
	}
	if !planIDRE.MatchString(req.PlanID) || !digestRE.MatchString(req.ExpectedInputDigest) {
		return invalidInput(s, req.Meta, op, "planId and expectedInputDigest must name a plan and its digest.")
	}
	if req.Authorize == nil && !req.Confirmed {
		return s.envelope(req.Meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("not_authorized", "denied", "The rollback needs the confirmation of the digest (--yes with --digest, or the policy grant).", "request_authorization", false)})
	}
	if err := ctx.Err(); err != nil {
		return s.interrupted(req.Meta, op, err)
	}
	grantID, denied := cliGrant(req.Meta), (*contract.Error)(nil)
	if req.Authorize != nil {
		if grantID, denied = req.Authorize(); denied != nil && s.namesPlan(op, root, req.PlanID, req.ExpectedInputDigest, "") {
			return s.unauthorized(req.Meta, op, denied)
		}
	}
	release, refusal := s.lockedOp(ctx, req.Meta, op, root)
	if refusal != nil {
		return *refusal
	}
	defer release()
	rec := s.openRecord(req.Meta, op, root, req.ExpectedInputDigest, req.PlanID, grantID, denied != nil)
	rec.step("authorized", "authorized")
	rec.step("authorized", "locked")
	res, completed, unknown := s.rollbackLocked(ctx, req, root, rec, s.gate(req.Meta, op, rec, denied))
	return rec.finish(res, completed, unknown)
}

func (s *Service) rollbackLocked(ctx context.Context, req RollbackRequest, root string, rec *recorder, gate func() *contract.Result) (contract.Result, []contract.Effect, []contract.Effect) {
	op, meta := contract.MigrateRollback, req.Meta
	notFound := func(msg string) (contract.Result, []contract.Effect, []contract.Effect) {
		return s.envelope(meta, op, contract.Failed, nil, envelopeOpts{err: errorOf("plan_not_found", "invalid_input", msg, "inspect_operation", false)}), nil, nil
	}
	doc, err := ReadManifest(s.StateRoot, req.PlanID)
	if err != nil {
		return notFound("No plan with that identifier is recorded for this project.")
	}
	if docString(doc, "source.root") != root {
		return notFound("The plan belongs to another project root.")
	}
	if req.ExpectedInputDigest != docString(doc, "confirmation.digest") {
		return s.envelope(meta, op, contract.Refused, nil, envelopeOpts{err: errorOf("input_changed", "invalid_input", "The expected digest differs from the recorded plan.", "inspect_operation", false)}), nil, nil
	}
	rec.step("authorized", "revalidated")
	if r := gate(); r != nil {
		return *r, nil, nil
	}
	s.closeStale(root, req.PlanID, req.ExpectedInputDigest) // manifest, root, identifier and digest are validated
	if JournalState(s.StateRoot, req.PlanID) == jDamaged {
		return s.envelope(meta, op, contract.Refused, doc, envelopeOpts{err: errorOf("recovery_required", "partial_failure", "The journal of this plan is damaged.", "manual_recovery", false)}), nil, nil
	}
	proj, err := openTree(root)
	if err != nil {
		return invalidInput(s, meta, op, "The project root cannot be opened."), nil, nil
	}
	rec.step("executing", "executing")
	run := newRun(proj, s.StateRoot, doc, nil, nil, s.faults(), s.Clock, s.createCaps(root))
	run.step, run.ctx = s.Seams.StepClock, ctx
	if s.Seams.Effects != nil {
		defer func() { *s.Seams.Effects = run.n }()
	}
	out, err := run.Rollback()
	var refused *refusedErr
	switch {
	case err == nil:
		rec.step("inspected", "inspected")
		if out.Outcome == "no_change" {
			return s.envelope(meta, op, contract.NoChange, doc, envelopeOpts{}), nil, nil
		}
		var infos []Finding
		var changed []string
		for _, k := range out.Kept {
			infos = append(infos, newFinding("kept_in_rolled_back", k.State, k.Path, "plan", ""))
			changed = append(changed, k.Path)
		}
		for _, c := range run.completed { // a restored file that was not there to keep
			if !slices.Contains(changed, c.Resource) {
				changed = append(changed, c.Resource)
			}
		}
		return s.envelope(meta, op, contract.Succeeded, doc, envelopeOpts{conflicts: infos, setConflict: true, evidence: run.keptEvidence(), changed: changed}), nil, nil
	case errors.As(err, &refused):
		res := refusedResult(s, meta, op, refused, doc, run)
		res.Evidence = append(res.Evidence, run.keptEvidence()...)
		return res, run.completed, run.unknown
	case IsCrash(err):
		panic(crashPanic{})
	}
	rec.step("inspected", "inspected")
	return ioFailure(s, meta, op, err, run, doc), run.completed, run.unknown
}

func isExist(err error) bool { return errors.Is(err, fs.ErrExist) }

// IsCrashPanic reports a value recovered from a use case that the crash seam ended.
func IsCrashPanic(v any) bool { _, ok := v.(crashPanic); return ok }
