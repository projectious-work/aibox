package lifecycle

import (
	"context"
	"errors"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// FileSink is the part of the logger that LC-205 needs.
type FileSink interface{ FileSinkOpen() bool }

// CheckRecordSink is the N-b decision (LC-205): where logging.required is
// true and the file sink is not open and writable (including no sink at all,
// and logging.level off), a mutating request is refused before any effect with
// operation_record_unavailable. Read-only requests do not call it. With
// logging.required false it returns nil whatever the sink state; the caller
// adds the warning log_sink_degraded (LC-206).
func CheckRecordSink(required bool, sink FileSink) error {
	if !required {
		return nil
	}
	if sink == nil || !sink.FileSinkOpen() {
		return refuse(CodeRecordUnavailable, "logging.required is true and the file sink is not open")
	}
	return nil
}

// AcquireEnvironmentLock takes the environment lock (LC-100, LC-101) for the
// key (root, config, endpoint fingerprint). wait is execution.lockWaitSeconds:
// 0 is one attempt. A lock not taken in time is the refusal `busy` with the
// newest non-terminal record of the environment as evidence. A cancelled ctx
// returns its error.
func AcquireEnvironmentLock(ctx context.Context, store *operation.OperationRecordStore, dir string, key operation.LockKey, wait time.Duration) (*operation.Lock, error) {
	return acquireLock(ctx, store, dir, key, wait, nil)
}

// acquireLock is AcquireEnvironmentLock with a callback for the first failed
// attempt of a lock that waits (the event lock.waiting).
func acquireLock(ctx context.Context, store *operation.OperationRecordStore, dir string, key operation.LockKey, wait time.Duration, onWaiting func()) (*operation.Lock, error) {
	var (
		lock *operation.Lock
		err  error
	)
	if wait <= 0 {
		lock, err = operation.TryAcquire(ctx, dir, key)
	} else {
		lock, err = operation.TryAcquire(ctx, dir, key)
		if errors.Is(err, operation.ErrBusy) && onWaiting != nil {
			onWaiting()
		}
	}
	if wait > 0 && errors.Is(err, operation.ErrBusy) {
		waitCtx, cancel := context.WithTimeout(ctx, wait)
		defer cancel()
		lock, err = operation.Acquire(waitCtx, dir, key)
		if err != nil && ctx.Err() == nil && waitCtx.Err() != nil {
			err = operation.ErrBusy
		}
	}
	switch {
	case err == nil:
		return lock, nil
	case errors.Is(err, operation.ErrBusy):
		r := refuse(CodeBusy, "another mutating operation holds the lock of this environment")
		if store != nil {
			if records, listErr := ListEnvironment(store, key.ProjectRoot, key.ConfigPath); listErr == nil {
				if rec, ok := NewestNonTerminal(records); ok {
					r.evidence = []string{"operation-record:" + rec.OperationID}
				}
			}
		}
		return nil, r
	case ctx.Err() != nil:
		return nil, ctx.Err()
	default:
		return nil, refuse(CodeInternal, "the environment lock cannot be taken")
	}
}

// MutationParams are the inputs of BeginMutation.
type MutationParams struct {
	Store   *operation.OperationRecordStore
	LockDir string
	// LockKey is (root, config, endpoint fingerprint).
	LockKey operation.LockKey
	// Wait is execution.lockWaitSeconds as a duration.
	Wait   time.Duration
	Header Header
	// Runtime and Spec discover the environment under the lock.
	Runtime *Runtime
	Spec    EnvSpec
	// Before is the discovery that ran before the lock; the discovery under
	// the lock must equal it (LC-043).
	Before *Discovery
	// RuntimeContext is the name of the selected context, for embedded results.
	RuntimeContext string
	// RecomputeDigest recomputes the input digest by read-only means.
	RecomputeDigest func(ctx context.Context) (string, error)
	Now             func() time.Time
	// NoDiscovery skips the discovery under the lock (build: no container is
	// part of its identity); Mutation.Discovery is then nil.
	NoDiscovery bool
	// DecideUnderLock is set for a request that names no container (`up`): the
	// discovery under the lock decides, and it need not equal the one before
	// the lock (LC-133; reading D7). A request that names a container keeps the
	// equality rule of LC-043.
	DecideUnderLock bool
	// Unpause unpauses a container that a stale record paused; Unpaused are the
	// containers that it unpaused, whose state the comparison ignores.
	Unpause  func(ctx context.Context, id string) error
	Unpaused func() map[string]bool
	// Observer, where set, is told of lock events, saved records and recorded
	// effects, for the log events of LC-202.
	Observer *MutationObserver
}

// Mutation is a mutating request that holds the lock and has saved
// `authorized`, reconciled and revalidated.
type Mutation struct {
	Lock    *operation.Lock
	Journal *Journal
	// Discovery is the discovery under the lock.
	Discovery *Discovery
	// Reconciled lists the records that this request reconciled; where it is
	// not empty the result carries the warning interrupted_operation_reconciled.
	Reconciled []Reconciled
}

// Release releases the lock. Call it after the terminal record is saved.
func (m *Mutation) Release() error { return m.Lock.Release() }

// BeginMutation runs the order of approval.order from the lock on: acquire
// the lock, persist `validated`, save `authorized`, reconcile the non-terminal
// records of the environment (LC-120), recompute the digest and discover
// again, and save the step `revalidated`.
//
// Errors: a nil *Mutation means no lock and no record (busy, a cancelled
// context, an unsaveable record: operation_record_unavailable, which leaves
// nothing behind). A non-nil *Mutation with an error means the record exists
// in `validated` or `authorized` and the lock is held: the caller builds the
// refusal result, calls m.Journal.Finish and m.Release (record.earlyTerminal).
// The refusals are input_changed, identity_changed, recovery_required and the
// errors of the discovery.
func BeginMutation(ctx context.Context, p MutationParams) (*Mutation, error) {
	var onWaiting func()
	if p.Observer != nil && p.Observer.Lock != nil {
		onWaiting = func() { p.Observer.Lock("lock.waiting") }
	}
	lock, err := acquireLock(ctx, p.Store, p.LockDir, p.LockKey, p.Wait, onWaiting)
	if err != nil {
		return nil, err
	}
	if p.Observer != nil && p.Observer.Lock != nil {
		p.Observer.Lock("lock.acquired")
	}
	journal, err := openJournal(p.Store, p.Header, p.Now, p.Observer)
	if err != nil {
		_ = lock.Release()
		return nil, refuse(CodeRecordUnavailable, "the operation record cannot be saved")
	}
	m := &Mutation{Lock: lock, Journal: journal}
	if err := journal.Authorize(); err != nil {
		return m, refuse(CodeRecordUnavailable, "the operation record cannot be saved")
	}
	observer := RuntimeObserver{Runtime: p.Runtime, Spec: p.Spec}
	m.Reconciled, err = Reconcile(ctx, ReconcileParams{
		Store: p.Store, Self: p.Header.OperationID, Root: p.Header.ProjectRoot, ConfigPath: p.Header.ConfigPath,
		RuntimeCtx: p.RuntimeContext, Observer: observer, Now: p.Now, Unpause: p.Unpause,
	})
	if err != nil {
		return m, err
	}
	digest, err := p.RecomputeDigest(ctx)
	if err != nil {
		return m, err
	}
	if digest != p.Header.InputDigest {
		return m, refuse(CodeInputChanged, "the declared input changed since the request was validated")
	}
	switch {
	case p.NoDiscovery:
		// build reads no container: the environment is not part of its identity
	case p.Before != nil && p.Before.Err() != nil:
		// an ambiguity seen before the lock is refused under the lock without a
		// second listing: nothing can change that into an environment to act on
		m.Discovery = p.Before
	default:
		m.Discovery, err = p.Runtime.Discover(ctx, p.Spec)
		if err != nil {
			return m, err
		}
		var unpaused map[string]bool
		if p.Unpaused != nil {
			unpaused = p.Unpaused()
		}
		if p.Before != nil && !p.DecideUnderLock && p.Before.SignatureIgnoring(unpaused) != m.Discovery.SignatureIgnoring(unpaused) {
			return m, refuse(CodeIdentityChanged, "the environment changed between the discovery and the lock")
		}
	}
	if err := journal.Revalidated(); err != nil {
		return m, refuse(CodeRecordUnavailable, "the operation record cannot be saved")
	}
	return m, nil
}

// RefusalFor returns the code, outcome, message and evidence of a refusal or
// SaveError produced by this package, for the operations layer to turn into a
// result; ok is false for any other error.
func RefusalFor(err error) (code string, outcome contract.Outcome, message string, evidence []string, ok bool) {
	var r *refusal
	if errors.As(err, &r) {
		return r.code, r.outcome, r.message, r.evidence, true
	}
	var s *SaveError
	if errors.As(err, &s) {
		return CodeRecordUnavailable, contract.Refused, "the operation record cannot be saved", nil, true
	}
	return "", "", "", nil, false
}
