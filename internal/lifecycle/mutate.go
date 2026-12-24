package lifecycle

import (
	"context"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/operation"
)

// mutate is the flow of the five mutating operations up to the lock:
// parse (done), policy, definition and gate, probe and discovery, approval,
// replay, record sink, then BeginMutation, the effects and Finish.
func (f *flow) mutate() *contract.Result {
	if res := f.prepare(); res != nil {
		return res
	}
	if res := f.resolveTarget(); res != nil {
		return res
	}
	if res := f.authorize(); res != nil {
		return res
	}
	if res := f.replay(); res != nil {
		return res
	}
	if res := f.checkSink(); res != nil {
		return res
	}
	return f.locked()
}

// resolveTarget is LC-008 for a request without an exact ID (the CLI), and
// notes the refusals that the pre-lock reads already decided: they are saved
// as refused records under the lock (LC-103).
func (f *flow) resolveTarget() *contract.Result {
	if f.disc == nil {
		return nil
	}
	primary := f.disc.Primary()
	discErr := f.disc.Err()
	if f.explicitIDRequired() && f.req.ResourceID == "" {
		if discErr != nil && f.op == contract.BuildEnvironment && f.def.Compose == nil {
			discErr = nil
		}
		if discErr != nil {
			return f.fromError(discErr)
		}
		if primary == nil {
			return f.fail(CodeIdentityChanged, contract.Refused, "No container of this environment was found.")
		}
		f.req.ResourceID = primary.ID
	}
	if f.explicitIDRequired() && primary != nil && primary.ID == f.req.ResourceID {
		f.targetID = primary.ID
	}
	switch {
	case discErr != nil:
		f.deferred = discErr
	case f.looseErr != nil:
		f.deferred = f.looseErr
	case f.explicitIDRequired() && primary != nil && primary.ID != f.req.ResourceID:
		f.deferred = refuse(CodeIdentityChanged, "The container named by the request is not the container that carries the labels of this workspace; nothing was changed.")
	case f.req.PurgeHome && f.op == contract.RemoveEnvironment:
		if err := f.proveHome(); err != nil {
			f.deferred = err
		}
	}
	return nil
}

func (f *flow) explicitIDRequired() bool {
	return f.op == contract.StopEnvironment || f.op == contract.RemoveEnvironment || f.op == contract.RebuildEnvironment
}

// normalized is the request of LC-106 with defaults filled and paths canonical.
func (f *flow) normalized() map[string]any {
	n := map[string]any{
		"schemaVersion": "aibox.operation-request/v1", "operation": string(f.op),
		"projectRoot": f.root, "configPath": f.config, "runtimeContext": f.rctx.Name,
		"expectedInputDigest": f.req.ExpectedInputDigest,
	}
	switch f.op {
	case contract.BuildEnvironment, contract.RebuildEnvironment:
		n["frozenLockfile"], n["noCache"] = f.req.FrozenLockfile, f.req.NoCache
	case contract.StartEnvironment:
		n["frozenLockfile"] = f.req.FrozenLockfile
	}
	if f.explicitIDRequired() {
		n["resourceId"] = f.req.ResourceID
	}
	if f.op == contract.RemoveEnvironment || f.op == contract.RebuildEnvironment {
		n["acknowledgeDisruption"] = true
	}
	if f.req.PurgeHome {
		n["purgeHome"], n["homeVolume"] = true, f.req.HomeVolume
	}
	return n
}

// replay is LC-107 to LC-109: the saved result of a terminal record with the
// same requestId, or request_id_reused, or the reconciliation of a record that
// is not terminal.
func (f *flow) replay() *contract.Result {
	fingerprint, err := RequestFingerprint(f.normalized())
	if err != nil {
		return f.fail(CodeInternal, contract.Failed, "The request cannot be fingerprinted.")
	}
	f.fingerprint = fingerprint
	check := ReplayCheck{RequestID: f.req.RequestID, RequestFingerprint: fingerprint, InputDigest: f.digest}
	if f.explicitIDRequired() {
		check.ResourceID = f.req.ResourceID
		check.ObservedState = f.observeResource
	}
	for attempt := 0; attempt < 2; attempt++ {
		replay, err := LookupRequest(f.s.cfg.Store, check)
		if err != nil {
			return f.fromError(err)
		}
		switch replay.Kind {
		case ReplayNone:
			return nil
		case ReplaySaved:
			return replay.Result
		}
		// LC-109: a record that is not terminal is reconciled under the lock.
		if res := f.reconcileOnly(); res != nil {
			return res
		}
	}
	return f.fail(CodeBusy, contract.Refused, "The record of this request is still not terminal.")
}

// savedResult is the lookup of replay() that needs no child call.
func (f *flow) savedResult() *contract.Result {
	fingerprint, err := RequestFingerprint(f.normalized())
	if err != nil {
		return f.fail(CodeInternal, contract.Failed, "The request cannot be fingerprinted.")
	}
	replay, err := LookupRequest(f.s.cfg.Store, ReplayCheck{RequestID: f.req.RequestID, RequestFingerprint: fingerprint, InputDigest: f.digest})
	if err != nil {
		return f.fromError(err)
	}
	if replay.Kind == ReplaySaved {
		return replay.Result
	}
	return nil
}

func (f *flow) observeResource() (string, error) {
	c, err := f.rt.Inspect(f.ctx, f.req.ResourceID)
	if err != nil {
		if err == ErrNotFound {
			return StateAbsent, nil
		}
		return "", err
	}
	return c.State, nil
}

// reconcileOnly takes the lock, reconciles every non-terminal record of the
// environment and releases it (LC-109).
func (f *flow) reconcileOnly() *contract.Result {
	lock, err := AcquireEnvironmentLock(f.ctx, f.s.cfg.Store, f.s.cfg.LockDir, f.lockKey(), f.s.cfg.LockWait)
	if err != nil {
		return f.fromError(err)
	}
	defer func() { _ = lock.Release() }()
	_, err = Reconcile(f.ctx, ReconcileParams{
		Store: f.s.cfg.Store, Self: "", Root: f.root, ConfigPath: f.config, RuntimeCtx: f.rctx.Name,
		Observer: RuntimeObserver{Runtime: f.rt, Spec: f.envSpec}, Now: f.s.cfg.Now,
		Unpause: f.reconcileUnpause,
	})
	if err != nil {
		return f.fromError(err)
	}
	return nil
}

func (f *flow) lockKey() operation.LockKey {
	return operation.LockKey{ProjectRoot: f.root, ConfigPath: f.config, Endpoint: f.engine.Fingerprint}
}

// checkSink is N-b (LC-205) and the degraded warning of LC-206.
func (f *flow) checkSink() *contract.Result {
	if err := CheckRecordSink(f.s.cfg.LoggingRequired, f.s.cfg.Sink); err != nil {
		return f.fromError(err)
	}
	if failed, ok := f.s.cfg.Sink.(interface{ FileSinkFailed() bool }); ok && failed.FileSinkFailed() {
		f.warnings = appendOnce(f.warnings, "log_sink_degraded")
	}
	return nil
}

// locked takes the lock, persists the record and runs the operation.
func (f *flow) locked() *contract.Result {
	header := Header{
		OperationID: f.req.RequestID, RequestFingerprint: f.fingerprint, Operation: f.op,
		ProjectRoot: f.root, ConfigPath: f.config, InputDigest: f.digest,
		PolicyDigest: f.policyDigest, GrantID: f.grantID,
	}
	params := MutationParams{
		Store: f.s.cfg.Store, LockDir: f.s.cfg.LockDir, LockKey: f.lockKey(), Wait: f.s.cfg.LockWait,
		Header: header, Runtime: f.rt, Spec: f.envSpec, Before: f.disc, RuntimeContext: f.rctx.Name,
		Now: f.s.cfg.Now, Observer: f.observer(),
		NoDiscovery: f.disc == nil || f.deferred != nil,

		DecideUnderLock: f.op == contract.StartEnvironment || f.op == contract.BuildEnvironment,
		Unpause:         f.reconcileUnpause,
		Unpaused:        f.statesLeftToTheApproval,
		RecomputeDigest: func(ctx context.Context) (string, error) {
			return f.recompute(ctx)
		},
	}
	m, err := BeginMutation(f.ctx, params)
	if m == nil {
		return f.fromError(err)
	}
	f.m, f.recordHeld = m, true
	if len(m.Reconciled) > 0 {
		f.warnings = appendOnce(f.warnings, warningReconciled)
		for _, r := range m.Reconciled {
			f.event("recovery.reconciled", logging.Warn, "lifecycle", map[string]string{"operationId": r.OperationID, "state": r.State})
		}
	}
	if err != nil {
		f.targetID = "" // a refusal at the revalidation proves no target
	}
	if err == nil {
		err = f.deferred
	}
	// an image build acts on no container that ambiguity could confuse: its
	// members are every candidate
	if err == nil && m.Discovery != nil && (f.op != contract.BuildEnvironment || f.def.Compose != nil) {
		err = m.Discovery.Err()
	}
	if err != nil {
		return f.finish(f.fromError(err))
	}
	if m.Discovery != nil {
		f.disc = m.Discovery
	}
	// records after reconciliation (LC-354) are the evidence of LC-139 and LC-355
	if records, lerr := ListEnvironment(f.s.cfg.Store, f.root, f.config); lerr == nil {
		f.records = records
	}
	f.m.Journal.SetResources(f.recordResources(f.disc))
	f.removeStalePreflight()
	if f.op == contract.BuildEnvironment || f.op == contract.StartEnvironment || f.op == contract.RebuildEnvironment {
		f.m.Journal.SetInputFiles(f.inputFiles())
	}
	res := f.execute()
	return f.finish(res)
}

// statesLeftToTheApproval names the containers whose state the comparison of
// the two discoveries does not read: those that the reconciliation unpaused,
// and in a rebuild of the CLI every one, because LC-383 then decides by the
// summary, which holds whether the primary runs and no state of a sidecar.
func (f *flow) statesLeftToTheApproval() map[string]bool {
	if f.op != contract.RebuildEnvironment || f.req.Initiator != InitiatorCLI {
		return f.unpausedStale
	}
	out := map[string]bool{}
	for id := range f.unpausedStale {
		out[id] = true
	}
	for id := range f.containerStates() {
		out[id] = true
	}
	return out
}

// recompute recomputes the input digest by read-only means under the lock
// (LC-071); the launcher is resolved again (OPC-081).
func (f *flow) recompute(ctx context.Context) (string, error) {
	def, err := f.loadDefinition()
	if err != nil {
		return "", err
	}
	if f.recomputed != nil {
		*f.recomputed = def
	}
	if f.op == contract.BuildEnvironment || f.op == contract.StartEnvironment || f.op == contract.RebuildEnvironment {
		if _, err := def.Gate(f.protected()); err != nil {
			return "", err
		}
	}
	executables := f.s.cfg.Policy.Executables
	cli, err := f.s.cfg.Resolve(executables.Devcontainer, f.root, InterpreterSearch(executables.Runtime, true))
	if err != nil {
		return "", refuse(CodeNotAuthorized, "The Dev Container CLI of the operator policy cannot be used."+f.because(err))
	}
	_, digest, err := def.InputDigest(f.boundPolicy, cli.Digest)
	return digest, err
}

// execute dispatches the effects of the operation under the lock.
func (f *flow) execute() *contract.Result {
	switch f.op {
	case contract.BuildEnvironment:
		return f.doBuild()
	case contract.StartEnvironment:
		return f.doUp()
	case contract.StopEnvironment:
		return f.doStop()
	case contract.RemoveEnvironment:
		return f.doRemove()
	case contract.RebuildEnvironment:
		return f.doRebuild()
	}
	return f.fail(CodeInternal, contract.Failed, "The operation has no effect to run.")
}

// finish saves the terminal record with the result embedded and releases the
// lock. Where the record cannot be saved the result is replaced as LC-105
// requires: partial after an effect, else a failure.
func (f *flow) finish(res *contract.Result) *contract.Result {
	if !f.recordHeld {
		return res
	}
	f.thaw()
	if len(f.stuck) > 0 {
		res = f.stuckResult(res)
	}
	own := "operation-record:" + f.req.RequestID
	if !hasString(res.Evidence, own) && !(res.Error != nil && res.Error.Code == CodeBusy) {
		res.Evidence = append(res.Evidence, own)
	}
	if res.Outcome != contract.Partial {
		res.Warnings = append([]string{}, f.warnings...)
	}
	f.addChanged(res)
	var err error
	if len(f.stuck) > 0 {
		// the record stays open, so that the next operation reconciles it
		err = f.m.Journal.Keep()
	} else {
		err = f.m.Journal.Finish(res)
	}
	f.recordHeld = false
	_ = f.m.Release()
	if err == nil {
		return res
	}
	completed, unknown := f.m.Journal.Effects()
	if len(completed) == 0 && len(unknown) == 0 {
		out := f.fail(CodeRecordUnavailable, contract.Refused, "The operation record cannot be saved.")
		out.Evidence = append([]string{}, f.evidence...)
		return out
	}
	out := f.fail(CodeRecordUnavailable, contract.Partial, "The operation record cannot be saved after an effect; inspect the runtime by hand.")
	out.CompletedEffects, out.UnknownEffects = &completed, &unknown
	f.addChanged(out)
	return out
}

// addChanged names in a partial result of build, up or rebuild what its
// confirmed effects changed: the containers that were started, stopped or
// removed and the images that a build of this operation added (LC-131; golden
// r41, r45). The goldens of an interrupted operation (r13) and of stop and
// remove (r22, r28) list nothing, so those keep their lists as they are.
func (f *flow) addChanged(res *contract.Result) {
	if res.Outcome != contract.Partial || res.Error.Code == CodeCancelled || res.Error.Code == CodeTimeout {
		return
	}
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment:
	default:
		return
	}
	changed := append([]string{}, res.ChangedResources...)
	if res.CompletedEffects != nil {
		for _, effect := range *res.CompletedEffects {
			if id, ok := cutPrefix(effect.Resource, "container:"); ok && id != "unresolved" {
				changed = append(changed, effect.Resource)
			}
		}
	}
	for _, id := range f.builtImages {
		changed = append(changed, "image:"+id)
	}
	res.ChangedResources = sortedUnique(changed)
}

func hasString(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// recordResources is the bounded resource list of the record: the primary and
// the members, with their observed state (LC-355 reads it back).
func (f *flow) recordResources(d *Discovery) []operation.Resource {
	out := []operation.Resource{}
	if d == nil {
		return out
	}
	for _, c := range d.Candidates {
		out = append(out, operation.Resource{Kind: "container", ID: c.ID, Role: "primary", State: c.State, Owned: true})
	}
	for _, c := range d.Members {
		out = append(out, operation.Resource{Kind: "container", ID: c.ID, Role: "sidecar", State: c.State, Owned: true})
	}
	return out
}
