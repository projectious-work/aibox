package lifecycle

import (
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/doctor/seam"
	"github.com/projectious-work/aibox/internal/doctorfacts"
	"github.com/projectious-work/aibox/internal/redact"
)

// checkEnvironment is check_environment of doctor@v2 (DR-011, DR-078): the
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
	facts := &doctorfacts.Facts{
		Root: seam.Root(), Clock: now, SettingsValue: f.req.DoctorSettings,
		Home: f.s.cfg.Home, ConfigHome: envValue(f.s.cfg.Environ, "XDG_CONFIG_HOME"),
		OperatorFn: f.operatorProbes,
		RegistryFn: func(refs []string, lock map[string]string) map[string]string {
			if f.s.cfg.Registry == nil {
				out := map[string]string{}
				for _, ref := range refs {
					out[ref] = "unreachable"
				}
				return out
			}
			return f.s.cfg.Registry(f.ctx, refs, lock)
		},
	}
	run := doctor.Run(doctor.Request{Context: doctor.ContextOperator, Checks: f.req.Checks, Offline: !f.req.Online},
		doctor.NewOSProject(f.root), facts)
	redactor := f.s.cfg.Redactor
	if redactor == nil {
		redactor = redact.New(f.s.cfg.Environ, f.s.cfg.Home)
	}
	if f.ctx.Err() != nil {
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

// operatorProbes runs the child argument vectors of the operator doctor and reads the record store and
// the credential sources. The order is the order of the table: devcontainer --version, the engine ID,
// the endpoint, the listing of the containers and their inspection.
func (f *flow) operatorProbes(definition []byte) doctor.OperatorFacts {
	out := doctor.OperatorFacts{DevcontainerCLI: "pinned", Engine: "up", Endpoint: "same", Environments: 1}
	policy := f.s.cfg.Policy
	cli, cerr := f.s.cfg.Resolve(policy.Executables.Devcontainer, f.root)
	run, rerr := f.s.cfg.Resolve(policy.Executables.Runtime, f.root)
	tools := Tools{Devcontainer: cli.Path, Runtime: run.Path, Root: f.root, Config: f.config,
		Env: ChildEnvironment(run.Path, f.s.cfg.Home, f.s.cfg.Environ, false)}
	f.rt = &Runtime{Runner: f.s.cfg.Runner, Tools: tools, OnChild: f.onChild}
	if cerr != nil {
		out.DevcontainerCLI = "missing"
	} else if err := f.rt.CheckVersion(f.ctx); err != nil {
		out.DevcontainerCLI = "other"
		if code, _, _, _, ok := RefusalFor(err); ok && code == CodeDependencyMissing {
			out.DevcontainerCLI = "missing"
		}
	}
	out.Credentials = doctorfacts.Credentials(definition, f.s.cfg.Home)
	f.interruptedRecords(&out)
	if rerr != nil {
		out.Engine = "down"
		return out
	}
	fingerprint, err := f.rt.EngineFingerprint(f.ctx)
	if err != nil {
		out.Engine = "down"
		return out
	}
	endpoint, err := f.rt.Endpoint(f.ctx)
	if err != nil || !strings.HasPrefix(endpoint, "unix://") || fingerprint != f.rctx.EndpointFingerprint {
		out.Endpoint = "changed"
		return out
	}
	def, err := LoadDefinition(f.root, nil)
	if err != nil {
		out.Environments = 0
		return out
	}
	f.def = def
	spec := EnvSpec{Root: f.root, ConfigPath: f.config, Compose: def.Compose}
	disc, err := f.rt.Discover(f.ctx, spec)
	if err != nil {
		out.Engine = "down"
		return out
	}
	out.Environments = len(disc.Candidates)
	if primary := disc.Primary(); primary != nil && f.records != nil {
		if _, digest, derr := def.InputDigest(f.boundPolicy, cli.Digest); derr == nil {
			if recorded, known := CreationInput(f.records, primary.ID); known && recorded != digest {
				out.Drift = true
			}
		}
	}
	return out
}

// interruptedRecords lists the non-terminal records of mutating operations of this environment (operation.records).
func (f *flow) interruptedRecords(out *doctor.OperatorFacts) {
	if f.s.cfg.Store == nil {
		return
	}
	records, err := ListEnvironment(f.s.cfg.Store, f.root, f.config)
	if err != nil {
		return
	}
	f.records = records
	for _, rec := range records {
		if !IsTerminal(rec.State) && isMutating(rec.Operation) {
			out.Interrupted = append(out.Interrupted, rec.OperationID)
		}
	}
}
