package lifecycle

import (
	"errors"
	"sort"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
)

// DeclaredView is data.declared (LC-145).
type DeclaredView struct {
	ConfigPath     string   `json:"configPath"`
	InputFiles     []string `json:"inputFiles"`
	HostHooks      []string `json:"hostHooks"`
	ComposeBased   bool     `json:"composeBased"`
	Classification []string `json:"classification"`
}

// ConfigurationView is one element of data.configuration.
type ConfigurationView struct {
	Key            string `json:"key"`
	Value          any    `json:"value"`
	Redacted       bool   `json:"redacted"`
	Layer          string `json:"layer"`
	Source         string `json:"source"`
	Domain         string `json:"domain"`
	InvocationOnly bool   `json:"invocationOnly"`
}

// ObservedView is data.observed of inspect_environment.
type ObservedView struct {
	RuntimeContext      string `json:"runtimeContext"`
	EndpointFingerprint string `json:"endpointFingerprint"`
	CandidateCount      int    `json:"candidateCount"`
}

type inspectData struct {
	State         string              `json:"state"`
	Resources     []ResourceView      `json:"resources"`
	Configuration []ConfigurationView `json:"configuration"`
	Declared      DeclaredView        `json:"declared"`
	Observed      ObservedView        `json:"observed"`
	ObservedAt    string              `json:"observedAt"`
	Compose       *ComposeView        `json:"compose,omitempty"`
}

// inspectEnvironment is LC-145: read-only, no lock, no record, no hook, no up.
func (f *flow) inspectEnvironment() *contract.Result {
	if res := f.prepare(); res != nil {
		return res
	}
	if f.req.ExpectedInputDigest != "" && f.req.ExpectedInputDigest != f.digest {
		return f.fail(CodeInputChanged, contract.Refused, "The declared input changed since the expected digest was computed.")
	}
	d := f.disc
	primary := d.Primary()
	if f.req.ResourceID != "" && (primary == nil || primary.ID != f.req.ResourceID) {
		return f.fail(CodeIdentityChanged, contract.Refused, "The container named by the request is not the container of this environment.")
	}
	if primary != nil {
		f.targetID = primary.ID
	}
	inputFiles := append([]string{}, f.def.InputFiles...)
	if f.def.Compose == nil {
		sort.Strings(inputFiles) // a native input set is sorted by path (LC-070)
	}
	data := inspectData{
		State: d.State(), Resources: statusResources(d),
		Configuration: []ConfigurationView{{Key: "devcontainer.config", Value: ConfigRelPath, Layer: "project", Source: ConfigRelPath, Domain: "native"}},
		Declared: DeclaredView{
			ConfigPath: f.config, InputFiles: inputFiles, HostHooks: hostHookNames(f.def),
			ComposeBased: f.def.Compose != nil, Classification: f.def.ClassificationStrings(),
		},
		Observed:   ObservedView{RuntimeContext: f.rctx.Name, EndpointFingerprint: f.engine.Fingerprint, CandidateCount: len(d.Candidates)},
		ObservedAt: f.now().UTC().Format(time.RFC3339),
	}
	if f.def.Compose != nil {
		data.Compose = f.composeView(d, nil)
	}
	return f.ok(contract.Succeeded, data, nil)
}

// hostHookNames is data.declared.hostHooks: the member names (LC-075).
func hostHookNames(def *Definition) []string {
	out := []string{}
	for _, h := range def.HostHooks {
		out = append(out, h)
	}
	return out
}

// statusResources lists the candidates; where the environment is ambiguous no
// candidate is claimed as owned.
func statusResources(d *Discovery) []ResourceView {
	if d.Primary() != nil && !d.Shared {
		return environmentResources(d, nil, false)
	}
	out := []ResourceView{}
	for _, c := range d.Candidates {
		out = append(out, containerView(c, "primary", false, c.State))
	}
	return append(out, environmentResourcesOthers(d)...)
}

func environmentResourcesOthers(d *Discovery) []ResourceView {
	var out []ResourceView
	for _, c := range append(append([]*Container{}, d.Orphans...), d.SharedWith...) {
		out = append(out, containerView(c, "sidecar", false, c.State))
	}
	return out
}

// OperationData is data of inspect_operation.
type operationData struct {
	OperationID       string            `json:"operationId"`
	OriginalOperation string            `json:"originalOperation"`
	State             string            `json:"state"`
	LastConfirmedStep string            `json:"lastConfirmedStep"`
	CompletedEffects  []contract.Effect `json:"completedEffects"`
	UnknownEffects    []contract.Effect `json:"unknownEffects"`
	NextAction        string            `json:"nextAction"`
	Stale             bool              `json:"stale"`
	Observed          []observedEffect  `json:"observed"`
}

type observedEffect struct {
	Resource string `json:"resource"`
	Observed string `json:"observed"`
}

// inspectOperation is LC-146 and LC-165: a read of one record and of the
// resources of its unknown effects; it changes nothing.
func (f *flow) inspectOperation() *contract.Result {
	if res := f.checkPolicy(); res != nil {
		return res
	}
	missing := func() *contract.Result {
		return f.fail(CodeUnknownOperation, contract.Failed, "No operation record with this ID exists for this project.")
	}
	rec, err := f.s.cfg.Store.Read(f.req.OperationID)
	if err != nil || rec.ProjectRoot != f.root {
		return missing()
	}
	f.digest = rec.InputDigest
	data := operationData{
		OperationID: rec.OperationID, OriginalOperation: string(rec.Operation), State: rec.State,
		LastConfirmedStep: rec.LastConfirmedStep, CompletedEffects: effectsOf(rec.CompletedEffects),
		UnknownEffects: effectsOf(rec.UnknownEffects), NextAction: nextActionOf(rec), Observed: []observedEffect{},
	}
	if !IsTerminal(rec.State) || len(rec.UnknownEffects) > 0 {
		if res := f.observeRecord(rec, &data); res != nil {
			return res
		}
	}
	return f.ok(contract.Succeeded, data, nil)
}

func nextActionOf(rec operation.OperationRecord) string {
	if rec.Result != nil && rec.Result.Error != nil {
		return rec.Result.Error.NextAction
	}
	if !IsTerminal(rec.State) || rec.State == "partial" {
		return "inspect_operation"
	}
	return "none"
}

// observeRecord fills `stale` and `observed` with read-only calls.
func (f *flow) observeRecord(rec operation.OperationRecord, data *operationData) *contract.Result {
	if rec.ConfigPath != "" {
		f.config = rec.ConfigPath
	}
	if f.s.cfg.Policy.Executables.Devcontainer == "" || f.s.cfg.Policy.Executables.Runtime == "" {
		return f.fail(CodeDependencyMissing, contract.Failed, "The operator policy names no executable for the Dev Container CLI or the runtime.")
	}
	if res := f.resolveTools(); res != nil {
		return res
	}
	engine, err := f.rt.Probe(f.ctx, f.rctx)
	if err != nil {
		return f.fromError(err)
	}
	f.engine = engine
	if !IsTerminal(rec.State) {
		lock, err := operation.TryAcquire(f.ctx, f.s.cfg.LockDir, f.lockKey())
		switch {
		case err == nil:
			data.Stale = true
			_ = lock.Release()
		case errors.Is(err, operation.ErrBusy):
		default:
			return f.fromError(err)
		}
	}
	for _, e := range rec.UnknownEffects {
		data.Observed = append(data.Observed, observedEffect{Resource: e.Resource, Observed: f.observeReadOnly(e)})
	}
	return nil
}

func (f *flow) observeReadOnly(e contract.Effect) string {
	if id, ok := cutPrefix(e.Resource, "container:"); ok && ValidContainerID(id) {
		c, err := f.rt.Inspect(f.ctx, id)
		switch {
		case errors.Is(err, ErrNotFound):
			return StateAbsent
		case err != nil:
			return StateUnknown
		}
		return c.State
	}
	if name, ok := cutPrefix(e.Resource, "volume:"); ok {
		v, err := f.rt.InspectVolume(f.ctx, name)
		switch {
		case err != nil:
			return StateUnknown
		case v == nil:
			return StateAbsent
		}
		return "present"
	}
	return StateUnknown
}
