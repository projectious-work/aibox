package lifecycle

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/doctor/seam"
	"github.com/projectious-work/aibox/internal/doctorfacts"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/redact"
)

// checkEnvironment is check_environment of doctor@v3 (DR-011, DR-078): the
// read-only checks of the context operator. It starts only the probes of
// readOnly.probes.operator.children, once each and in that order, takes no
// lock, writes no record and creates no directory.
func (f *flow) checkEnvironment() *contract.Result {
	if res := f.checkPolicy(); res != nil {
		return res
	}
	f.digest = doctorfacts.Digest(f.root)
	if f.req.ExpectedInputDigest != "" && f.req.ExpectedInputDigest != f.digest {
		return f.fail(CodeInputChanged, contract.Refused, "The declared input changed since the expected digest was computed.")
	}
	now := f.s.cfg.Clock
	if now == nil {
		now = seam.Now
	}
	// The probes end a little before the total limit, so that a run that has probes left to report still
	// answers with its findings (DR-044): operation_timeout happens only where no probe is the cause.
	probes, release := f.probeContext()
	defer release()
	facts := &doctorfacts.Facts{
		Root: seam.Root(), Clock: now, SettingsValue: f.req.DoctorSettings, ProjectRoot: f.root,
		Home: f.s.cfg.Home, ConfigHome: envValue(f.s.cfg.Environ, "XDG_CONFIG_HOME"),
		OperatorFn: func(definition []byte) doctor.OperatorFacts { return f.operatorProbes(probes, definition) },
		RegistryFn: func(refs []string, lock map[string]string) map[string]string {
			if f.s.cfg.Registry == nil {
				out := map[string]string{}
				for _, ref := range refs {
					out[ref] = "unreachable"
				}
				return out
			}
			return f.s.cfg.Registry(probes, refs, lock)
		},
	}
	run := doctor.Run(doctor.Request{Ctx: f.ctx, Context: doctor.ContextOperator, Checks: f.req.Checks, Offline: !f.req.Online},
		doctor.NewOSProject(f.root), facts)
	redactor := f.s.cfg.Redactor
	if redactor == nil {
		redactor = redact.New(f.s.cfg.Environ, f.s.cfg.Home)
	}
	if f.ctx.Err() != nil && (errors.Is(f.ctx.Err(), context.Canceled) || len(run.Data.Findings) == 0) {
		return f.fromError(f.ctx.Err())
	}
	run.Data = redactData(redactor, run.Data)
	if f.s.cfg.Events != nil {
		doctorfacts.Emit(f.s.cfg.Events.Emit, contract.CheckEnvironment, f.req.Initiator, run.Data, run.Exit)
	}
	return f.ok(contract.Succeeded, run.Data, nil)
}

func redactData(redactor *redact.Redactor, data doctor.Data) doctor.Data {
	for i := range data.Findings {
		f := &data.Findings[i]
		f.Message, f.Path = redactor.All(f.Message), redactor.All(f.Path)
	}
	return data
}

func envValue(environ []string, name string) string {
	for _, entry := range environ {
		if key, value, ok := strings.Cut(entry, "="); ok && key == name {
			return value
		}
	}
	return ""
}

// probeBound is limits.probeTimeoutSeconds: each probe has its own context of this length.
func (f *flow) probeBound() time.Duration {
	if f.s.cfg.ProbeTimeout > 0 {
		return f.s.cfg.ProbeTimeout
	}
	return 5 * time.Second
}

// probeReserve is the time that is left to compose the answer once the probes have ended.
const probeReserve = 250 * time.Millisecond

// probeContext is the context of the probes: the context of the request, ending a little before its deadline.
func (f *flow) probeContext() (context.Context, context.CancelFunc) {
	if deadline, ok := f.ctx.Deadline(); ok {
		return context.WithDeadline(f.ctx, deadline.Add(-probeReserve))
	}
	return context.WithCancel(f.ctx)
}

// probe runs one bounded probe that is not a child process (a read of the record store). It reports
// ErrProbeBound, without running it, where less than the bound of a probe remains of the run, and where the
// probe reaches its bound.
func (f *flow) probe(parent context.Context, run func(ctx context.Context) error) error {
	if parent.Err() != nil {
		return parent.Err()
	}
	if deadline, ok := parent.Deadline(); ok && time.Until(deadline) < f.probeBound() {
		return ErrProbeBound
	}
	ctx, cancel := context.WithTimeout(parent, f.probeBound())
	defer cancel()
	if err := run(ctx); err != nil {
		if ctx.Err() != nil && parent.Err() == nil {
			return ErrProbeBound
		}
		return err
	}
	return nil
}

// operatorProbes runs the child argument vectors of the operator doctor and reads the record store and
// the credential sources. The order is the order of the table: devcontainer --version, the engine ID,
// the endpoint, the listing of the containers and their inspection. Each probe is bounded; a probe that
// fails for another cause than the one its check names is not a finding of that cause (DR-078).
func (f *flow) operatorProbes(parent context.Context, definition []byte) doctor.OperatorFacts {
	out := doctor.OperatorFacts{DevcontainerCLI: "pinned", Engine: "up", Endpoint: "same", Environments: 1}
	policy := f.s.cfg.Policy
	cli, cerr := f.s.cfg.Resolve(policy.Executables.Devcontainer, f.root)
	run, rerr := f.s.cfg.Resolve(policy.Executables.Runtime, f.root)
	tools := Tools{Devcontainer: cli.Path, Runtime: run.Path, Root: f.root,
		Env: ChildEnvironment(run.Path, f.s.cfg.Home, f.s.cfg.Environ, false)}
	f.rt = &Runtime{Runner: f.s.cfg.Runner, Tools: tools, OnChild: f.onChild, Bound: f.probeBound()}
	if cerr != nil {
		out.DevcontainerCLI = "missing"
	} else {
		out.DevcontainerCLI = f.rt.VersionState(parent)
	}
	out.Credentials = doctorfacts.Credentials(definition, f.s.cfg.Home)
	f.interruptedRecords(parent, &out)
	if rerr != nil {
		out.Engine = "down"
		return out
	}
	fingerprint, err := f.rt.EngineFingerprint(parent)
	switch {
	case errors.Is(err, ErrProbeBound):
		out.Engine = "unresponsive" // the probe reached its bound: it says nothing about the engine
		return out
	case err != nil:
		out.Engine = "down"
		return out
	}
	endpoint, err := f.rt.Endpoint(parent)
	if err != nil {
		out.Endpoint = "unreadable"
		return out
	}
	if !strings.HasPrefix(endpoint, "unix://") || fingerprint != f.rctx.EndpointFingerprint {
		out.Endpoint = "changed"
		return out
	}
	def, lerr := LoadDefinition(f.root, nil)
	if lerr != nil {
		out.EnvironmentsUnreadable = true // the definition of the project cannot be loaded: no environment can be found
		return out
	}
	f.def = def
	spec := EnvSpec{Root: f.root, ConfigPath: f.config, Compose: def.Compose}
	disc, err := f.rt.Discover(parent, spec)
	if err != nil {
		out.EnvironmentsUnreadable = true // a listing or an inspection that fails is not an engine that is down
		return out
	}
	out.Environments = len(disc.Candidates)
	if primary := disc.Primary(); primary != nil {
		known := false
		if f.records != nil {
			if _, digest, derr := def.InputDigest(f.boundPolicy, cli.Digest); derr == nil {
				if recorded, ok := CreationInput(f.records, primary.ID); ok {
					known = true
					out.Drift = recorded != digest
				}
			}
		}
		out.NoCreationRecord = !known
	}
	return out
}

// interruptedRecords lists the non-terminal records of mutating operations of this environment (operation.records).
// A store that exists and cannot be read, a record that cannot be read and a read that reaches its bound make the
// check unavailable, never healthy.
func (f *flow) interruptedRecords(parent context.Context, out *doctor.OperatorFacts) {
	if f.s.cfg.RecordsUnreadable {
		out.RecordsUnreadable = true
		return
	}
	if f.s.cfg.Store == nil {
		return // there is no record store: no operation was ever recorded
	}
	var records []operation.OperationRecord
	var damaged int
	err := f.probe(parent, func(ctx context.Context) error {
		type answer struct {
			records []operation.OperationRecord
			damaged int
			err     error
		}
		done := make(chan answer, 1)
		go func() {
			all, bad, err := f.s.cfg.Store.ListDamaged()
			done <- answer{all, bad, err}
		}()
		select {
		case a := <-done:
			records, damaged = a.records, a.damaged
			return a.err
		case <-ctx.Done():
			return ctx.Err()
		}
	})
	if err != nil || damaged > 0 {
		out.RecordsUnreadable = true
		return
	}
	filtered := records[:0:0]
	for _, rec := range records {
		if rec.ProjectRoot == f.root && rec.ConfigPath == f.config {
			filtered = append(filtered, rec)
		}
	}
	sortRecords(filtered)
	f.records = filtered
	for _, rec := range filtered {
		if !IsTerminal(rec.State) && isMutating(rec.Operation) {
			out.Interrupted = append(out.Interrupted, rec.OperationID)
		}
	}
}
