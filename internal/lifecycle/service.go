package lifecycle

import (
	"context"
	"errors"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
)

// Initiators of a request (log member initiator, LC-202).
const (
	InitiatorCLI = "cli"
	InitiatorMCP = "mcp"
)

// Emitter is the part of logging.Scope that the lifecycle needs.
type Emitter interface{ Emit(logging.Event) }

// Config is everything one process shares between its requests: the loaded
// policy, the record store and the lock directory, the logging sink and the
// resolved settings. CLI and MCP adapters build one Service from it.
type Config struct {
	// Policy is the policy loaded once at start (LC-080); nil means that no
	// valid policy exists and every mutating or read request is not_authorized.
	Policy *Policy
	// Store holds the operation records; LockDir the environment locks.
	Store   *operation.OperationRecordStore
	LockDir string
	// LockWait is execution.lockWaitSeconds.
	LockWait time.Duration
	// LoggingRequired is logging.required; Sink the logger (its FileSinkOpen is
	// the N-b decision of LC-205).
	LoggingRequired bool
	Sink            FileSink
	// Events receives the log events; nil drops them.
	Events Emitter
	// Progress, where set, is called with validated, authorized, executing or
	// inspected for each record save that progress.mapping names.
	Progress func(message string)
	// PolicyReason is the LC-080 reason of a policy that could not be loaded;
	// empty where it loaded.
	PolicyReason string
	// Redactor redacts the entries of read_logs; nil redacts shapes only.
	Redactor *redact.Redactor
	// Environ and Home feed ChildEnvironment (environment.child).
	Environ []string
	Home    string
	// Protected are the files and directories of this process that no source
	// of a definition may meet, beyond those that the policy names.
	Protected Protected
	// Notice writes a human line on standard error (LC-370); nil drops it.
	Notice func(line string)
	// Registry reads the registry for feature.lock-current; nil is an unreachable registry.
	Registry func(ctx context.Context, refs []string, lock map[string]string) map[string]string
	// Clock is the clock of observedAt; nil is time.Now.
	Clock func() time.Time
	// ProbeTimeout bounds each probe of check_environment (limits.probeTimeoutSeconds); zero is 5 seconds.
	ProbeTimeout time.Duration
	// RecordsUnreadable is true where the record store exists and could not be opened (check_environment).
	RecordsUnreadable bool
	// Runner defaults to ProcessRunner. Resolve defaults to
	// process.ResolveExecutable. Now defaults to time.Now. They exist for tests.
	Runner  Runner
	Resolve func(path, root string, search process.Search) (process.ExecutableIdentity, error)
	Now     func() time.Time
}

// Confirmer is the typed confirmation of LC-082 at a terminal. Confirm shows
// the summary on standard error and returns true only where the human typed
// exactly want.
type Confirmer interface {
	Confirm(summary Summary, want string) bool
}

// Summary is approval.summary (and, for a purge, approval.purgeHome.summary).
type Summary struct {
	Operation      string
	Root           string
	Config         string
	RuntimeContext string
	ContainerID    string
	ContainerName  string
	ContainerState string
	ImageID        string
	// Members are the other members of a Compose environment (LC-346).
	Members      []SummaryMember
	InputDigest  string
	RetainedData []string
	Consequence  string
	// Volume names the home volume of a purge; VolumeDriver and
	// VolumeContainers are its driver and the containers that reference it.
	Volume           string
	VolumeDriver     string
	VolumeContainers []string
	// ChangedFiles names what differs from the compared record (LC-368).
	ChangedFiles []string
	// HostHook is the host command as it will run, HookSentence what it means
	// and HookFiles the files below the root that it names (LC-075).
	HostHook     []string
	HookSentence string
	HookFiles    []string
	// Sensitive are the sensitive entries of the classification.
	Sensitive []string
}

// SummaryMember is one member of a Compose environment in the summary.
type SummaryMember struct{ Service, ID, State string }

// Request is the one request type of the use cases. Fields that only one
// adapter fills are named as such. Booleans mirror the closed request union of
// operation-request.schema.json; the CLI adapter turns flags into them.
type Request struct {
	Operation contract.Operation
	RequestID string
	// Initiator is InitiatorCLI or InitiatorMCP.
	Initiator string
	// Requester is the MCP requester of LC-085; empty means the policy principal.
	Requester string

	// ProjectRoot and ConfigPath are the selectors as given (LC-357); the use
	// case canonicalizes them. An empty ConfigPath selects the default.
	ProjectRoot string
	ConfigPath  string
	// SourceProject is the original --project text where the adapter anchored
	// ProjectRoot; LC-357 keeps it as evidence and uses it for nothing else.
	SourceProject string
	// SourceBase is the working directory that anchored a relative
	// SourceProject (reading D12).
	SourceBase string
	// RuntimeContext is the name of the policy context; empty selects the only one.
	RuntimeContext string

	// ExpectedInputDigest and ResourceID are the bindings of the request. The
	// CLI may leave either empty (LC-071, LC-008); MCP may not for the
	// operations that require them.
	ExpectedInputDigest string
	ResourceID          string

	FrozenLockfile bool
	NoCache        bool
	// Arguments are the command line of the CLI, which a refusal under the
	// lock names as the way to go on.
	Arguments []string
	// AcknowledgeDisruption is the MCP member that the schema requires as
	// true for remove and rebuild.
	AcknowledgeDisruption bool
	PurgeHome             bool
	HomeVolume            string
	// EffectiveConfig is accepted by inspect_environment and changes nothing.
	EffectiveConfig bool
	// Checks, Online and DoctorSettings are the members of check_environment:
	// the explicit selection, the registry reads of feature.lock-current and
	// the effective configuration resolved by the adapter (doctor@v3).
	Checks         []string
	Online         bool
	DoctorSettings doctor.Settings
	// OperationID is the target of inspect_operation.
	OperationID string

	// LogTail and LogSince are the members of read_logs with the source
	// runtime; ResourceID names the container.
	LogTail  int
	LogSince string

	// Yes is the CLI --yes; NoInput is --no-input. Confirm is non-nil only
	// where standard input and error are terminals (LC-082).
	Yes     bool
	NoInput bool
	Confirm Confirmer
	// Show writes the summary on standard error where --yes supplies the
	// confirmation; it may be nil.
	Show func(Summary)
	// Note takes a line that the human output of status shows; it may be nil.
	Note func(line string)
}

// Service runs the operations of environment-lifecycle@v2.
type Service struct{ cfg Config }

// New returns a Service for the shared configuration.
func New(cfg Config) *Service {
	if cfg.Runner == nil {
		cfg.Runner = ProcessRunner{}
	}
	if cfg.Resolve == nil {
		cfg.Resolve = process.ResolveExecutable
	}
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	return &Service{cfg: cfg}
}

var (
	requestIDPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	digestPattern    = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
)

const sourceLimit = 1024

// flow is the state of one request.
type flow struct {
	s   *Service
	ctx context.Context
	req Request
	op  contract.Operation

	// established before the lock
	root, config string
	def          *Definition
	gate         Gate
	rctx         RuntimeContext
	tools        Tools
	rt           *Runtime
	engine       Engine
	policyDigest string
	// boundPolicy is the policy digest that enters inputDigest: the policy
	// without its grants member (environment-lifecycle@v2 reading D1).
	boundPolicy string
	launcher    string
	digest      string
	disc        *Discovery
	records     []operation.OperationRecord
	targetID    string
	warnings    []string
	evidence    []string

	// the mutation
	m          *Mutation
	recordHeld bool
	envSpec    EnvSpec
	grantID    string
	approval   string

	explicitID, explicitDigest bool
	fingerprint                string
	imagesBefore               []string
	// shown identifies the summary that was shown.
	shown string
	// asked are the states of the containers when the approval was decided.
	asked map[string]string
	// recomputed receives the definition of a recomputation, where wanted.
	recomputed **Definition
	// afterUp is what the check after a cancelled up saw (LC-364).
	afterUp *startedState
	// grantHooks is allowHostHooks of the matched grant.
	grantHooks bool
	// builtImages are the images that were not present before the build of this
	// operation; looseErr what the listing before the lock refused (LC-350).
	builtImages []string
	looseErr    error
	// deferred is a refusal that the pre-lock reads already decided: it is
	// saved as a refused record under the lock (LC-103).
	deferred error
	// homeAbsent is set where the read before the lock found neither a
	// primary container nor the home volume of a purge (LC-315).
	homeAbsent bool
	// trust boundary
	// loose are the members of a Compose environment without a primary.
	loose []*Container
	// paused are the containers that this operation paused and has not yet
	// unpaused; stuck those that could not be unpaused.
	paused, stuck []string
	unpausedStale map[string]bool
	// containerFolder is workspace.workspaceFolder of read-configuration, the
	// placeholder where none ran; mergedSources what its output mounts.
	containerFolder string
	mergedSources   []hostSource
	mergedVolumes   map[string]string
	// changed lists the files that differ from the compared record.
	changed []string
	// event state
	opened   bool
	childOp  string
	reported bool
}

func (s *Service) newFlow(ctx context.Context, req Request) *flow {
	return &flow{s: s, ctx: ctx, req: req, op: req.Operation, warnings: []string{}, containerFolder: placeholderFolder,
		explicitID: req.ResourceID != "", explicitDigest: req.ExpectedInputDigest != ""}
}

// Execute runs one request of the seven operations and returns its result.
// The result is already validated against the envelope; where the request is
// not even an operation of this package the result is an invalid_request.
func (s *Service) Execute(ctx context.Context, req Request) *contract.Result {
	f := s.newFlow(ctx, req)
	result := f.run()
	f.emitEnd(result)
	return result
}

func (f *flow) run() *contract.Result {
	if res := f.parse(); res != nil {
		return res
	}
	f.event("operation.started", logging.Info, "usecase", map[string]string{"projectRoot": f.req.ProjectRoot, "runtimeContext": f.req.RuntimeContext})
	f.event("operation.validated", logging.Debug, "usecase", nil)
	switch f.op {
	case contract.InspectOperation:
		return f.inspectOperation()
	case contract.InspectEnvironment:
		return f.inspectEnvironment()
	case contract.CheckEnvironment:
		return f.checkEnvironment()
	case contract.ReadLogs:
		return f.readLogs()
	default:
		return f.mutate()
	}
}

func isMutating(op contract.Operation) bool {
	switch op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.StopEnvironment, contract.RemoveEnvironment, contract.RebuildEnvironment:
		return true
	}
	return false
}

// parse is the first step of the order: it checks the members of the request
// that need no file and no child.
func (f *flow) parse() *contract.Result {
	req := f.req
	if !requestIDPattern.MatchString(req.RequestID) {
		f.op = contract.InvalidRequest
		f.req.RequestID = "lc-invalid"
		return f.fail(CodeInvalidInput, contract.Failed, "The request could not be parsed.")
	}
	if req.Operation == contract.ReadLogs {
		return f.parseReadLogs()
	}
	if !isMutating(req.Operation) && req.Operation != contract.InspectEnvironment && req.Operation != contract.InspectOperation && req.Operation != contract.CheckEnvironment {
		f.op = contract.InvalidRequest
		return f.fail(CodeInvalidInput, contract.Failed, "The request could not be parsed.")
	}
	if req.Initiator != InitiatorCLI && req.Initiator != InitiatorMCP {
		f.req.Initiator = InitiatorMCP
		return f.fail(CodeInvalidInput, contract.Failed, "The request has no initiator.")
	}
	bad := func(msg string) *contract.Result { return f.fail(CodeInvalidInput, contract.Failed, msg) }
	if req.ExpectedInputDigest != "" && !digestPattern.MatchString(req.ExpectedInputDigest) {
		return bad("expectedInputDigest is not a sha256 digest.")
	}
	if req.ResourceID != "" && !ValidContainerID(req.ResourceID) {
		return bad("resourceId is not a full container ID.")
	}
	needsID := req.Operation == contract.StopEnvironment || req.Operation == contract.RemoveEnvironment || req.Operation == contract.RebuildEnvironment
	needsDigest := isMutating(req.Operation)
	if req.Initiator == InitiatorMCP {
		if needsID && req.ResourceID == "" {
			return bad("resourceId is required.")
		}
		if needsDigest && req.ExpectedInputDigest == "" {
			return bad("expectedInputDigest is required.")
		}
		if (req.Operation == contract.RemoveEnvironment || req.Operation == contract.RebuildEnvironment) && !req.AcknowledgeDisruption {
			return bad("acknowledgeDisruption must be true.")
		}
	}
	if !needsID && req.ResourceID != "" && req.Operation != contract.InspectEnvironment {
		return bad("resourceId is not a member of this operation.")
	}
	if req.PurgeHome || req.HomeVolume != "" {
		if req.Operation != contract.RemoveEnvironment {
			return bad("purgeHome is accepted for remove_environment only.")
		}
		if !req.PurgeHome || req.HomeVolume == "" {
			return bad("purgeHome and homeVolume go together.")
		}
		if !homeVolumePattern.MatchString(req.HomeVolume) {
			return bad("homeVolume is not an exact home volume name.")
		}
	}
	if req.Operation != contract.BuildEnvironment && req.Operation != contract.RebuildEnvironment && req.NoCache {
		return bad("noCache is not a member of this operation.")
	}
	if req.Operation == contract.InspectOperation && !requestIDPattern.MatchString(req.OperationID) {
		return bad("the operation ID is not valid.")
	}
	if req.Operation == contract.CheckEnvironment {
		if err := doctor.ValidateChecks(doctor.ContextOperator, req.Checks); err != nil {
			return bad("The check selection is not valid: it names a check that does not run in this context, repeats a check or has more than 64 entries.")
		}
	}
	return nil
}

// checkPolicy applies LC-080, LC-081 and LC-087 and selects the runtime
// context; a refusal leaves no record.
func (f *flow) checkPolicy() *contract.Result {
	deny := func(msg string) *contract.Result { return f.fail(CodeNotAuthorized, contract.Refused, msg) }
	policy := f.s.cfg.Policy
	if policy == nil {
		return deny("No valid operator policy is loaded.")
	}
	root, err := project.CanonicalRoot(f.req.ProjectRoot)
	if err != nil {
		return f.fail(CodeInvalidInput, contract.Failed, "The project root cannot be resolved.")
	}
	f.root = root
	f.config = filepath.Join(root, filepath.FromSlash(ConfigRelPath))
	if given := f.req.ConfigPath; given != "" {
		abs := given
		if !filepath.IsAbs(abs) {
			abs = filepath.Join(root, abs)
		}
		if real, err := filepath.EvalSymlinks(abs); err != nil || real != f.config {
			return f.fail(CodeInvalidInput, contract.Failed, "Only the configuration "+ConfigRelPath+" can be selected.")
		}
	}
	f.sourceEvidence()
	if f.op == contract.ReadLogs {
		// the target of a refusal names the context where it can be selected
		if rc, err := policy.SelectContext(f.req.RuntimeContext); err == nil {
			f.rctx = rc
		}
	}
	if err := policy.CheckOutsideProject(root); err != nil {
		return deny("The operator policy is not usable for this project.")
	}
	if !policy.Allows(f.op) {
		if f.op == contract.ReadLogs {
			return deny("The operator policy does not allow read_logs for this request; nothing was read.")
		}
		return deny("The operator policy does not allow this operation.")
	}
	if !policy.RootAllowed(root) {
		return deny("The project root is not under an allowed root of the operator policy.")
	}
	rc, err := policy.SelectContext(f.req.RuntimeContext)
	if err != nil {
		if _, _, _, _, ok := RefusalFor(err); ok {
			return f.fromError(err)
		}
		return f.fail(CodeInvalidInput, contract.Failed, "The runtime context cannot be selected.")
	}
	f.rctx = rc
	f.policyDigest = policy.Digest
	f.boundPolicy = policy.InputBinding()
	return nil
}

// dropDots anchors a relative path to base and removes only the `.` elements
// and repeated separators; `..` and symbolic links are not resolved (reading
// D12 of LC-357: "differs" means that this text is not the canonical root).
func dropDots(base, given string) string {
	if !filepath.IsAbs(given) && base != "" {
		given = base + "/" + given
	}
	var parts []string
	for _, part := range strings.Split(given, "/") {
		if part != "" && part != "." {
			parts = append(parts, part)
		}
	}
	joined := strings.Join(parts, "/")
	if strings.HasPrefix(given, "/") {
		return "/" + joined
	}
	return joined
}

// sourceEvidence is LC-357: the original selectors, where they differ.
func (f *flow) sourceEvidence() {
	cut := func(text string) string {
		if len(text) > sourceLimit {
			return text[:sourceLimit]
		}
		return text
	}
	given := f.req.SourceProject
	if given == "" {
		given = f.req.ProjectRoot
	}
	if given != "" && dropDots(f.req.SourceBase, given) != f.root {
		f.evidence = append(f.evidence, "source-path:"+cut(given))
	}
	if given := f.req.ConfigPath; given != "" && given != f.config {
		f.evidence = append(f.evidence, "source-config:"+cut(given))
	}
}

// prepare is the shared part of every operation that reads the definition:
// definition, digest, probe and, where wanted, discovery.
func (f *flow) prepare() *contract.Result {
	if res := f.checkPolicy(); res != nil {
		return res
	}
	def, err := f.loadDefinition()
	if err != nil {
		if def != nil && def.InputFiles != nil {
			// a Compose parse refusal: the digest of the known input set, no child call
			f.def, f.config = def, def.ConfigPath
			if f.resolveTools() == nil {
				_ = f.computeDigest()
			}
		}
		return f.fromError(err)
	}
	f.def = def
	f.config = def.ConfigPath
	if f.s.cfg.Policy.Executables.Devcontainer == "" || f.s.cfg.Policy.Executables.Runtime == "" {
		return f.fail(CodeDependencyMissing, contract.Failed, "The operator policy names no executable for the Dev Container CLI or the runtime.")
	}
	// The digest needs no child call: it is established before a definition
	// refusal, so that the refused result carries it (reading D5).
	if res := f.resolveTools(); res != nil {
		return res
	}
	if res := f.computeDigest(); res != nil {
		return res
	}
	if f.req.PurgeHome && def.Compose != nil {
		return f.fail(CodePurgeNotSupported, contract.Refused, "The home volume of a Compose environment cannot be purged in this version.")
	}
	if isMutating(f.op) && f.op != contract.StopEnvironment && f.op != contract.RemoveEnvironment {
		// LC-362: the more specific answer than LC-366, whose workspace mount
		// holds such a directory too
		if within(f.root, resolvedPath(f.s.cfg.LockDir)) {
			return f.fail(CodeInvalidInput, contract.Failed, "The lock directory lies inside the project root.")
		}
		gate, err := def.Gate(f.protected())
		if err != nil {
			return f.fromError(err)
		}
		if f.op != contract.BuildEnvironment && def.HookBytes > maxHookCommand {
			return f.fail(CodeUnsupportedDefinition, contract.Refused, "initializeCommand is longer than 16 KiB, so it cannot be shown for approval in full.")
		}
		if f.op != contract.BuildEnvironment && def.Compose != nil && len(def.Compose.DeviceServices) > 0 && !def.wantsGPU() {
			return f.fail(CodeUnsupportedDefinition, contract.Refused, "A Compose service reserves devices under deploy; the definition needs hostRequirements.gpu for that.")
		}
		f.gate = gate
		f.warnings = append(f.warnings, gate.Warnings...)
		if def.Compose != nil && f.s.cfg.Policy.Executables.Compose == "" {
			return f.fail(CodeDependencyMissing, contract.Failed, "The operator policy names no Compose executable for a Compose definition.")
		}
	}
	if (f.op == contract.BuildEnvironment || f.op == contract.StartEnvironment || f.op == contract.RebuildEnvironment) &&
		f.req.FrozenLockfile && def.HasFeatures && !def.HasLockfile {
		return f.fail(CodeLockfileMissing, contract.Refused, "The definition selects Features but has no devcontainer-lock.json; frozen lockfile needs one.")
	}
	if f.op == contract.BuildEnvironment || f.op == contract.StartEnvironment || f.op == contract.RebuildEnvironment {
		if res := f.checkResolved(); res != nil {
			return res
		}
	}
	// LC-071: a stale expected digest is refused before any probe call.
	if isMutating(f.op) {
		if res := f.bindDigest(); res != nil {
			return res
		}
		// LC-107: the saved result of a terminal record is returned before any
		// probe call. A request that names a container needs the probe to
		// observe it, and a record that is not terminal needs the lock; both
		// go on to replay().
		if !f.explicitIDRequired() {
			if res := f.savedResult(); res != nil {
				return res
			}
		}
	} else if f.req.ExpectedInputDigest != "" && f.req.ExpectedInputDigest != f.digest {
		if f.op == contract.ReadLogs {
			return f.fail(CodeInputChanged, contract.Refused, "The declared input set changed since the digest of the request; nothing was read.")
		}
		return f.fail(CodeInputChanged, contract.Refused, "The declared input changed since the expected digest was computed.")
	}
	engine, err := f.rt.Probe(f.ctx, f.rctx)
	if err != nil {
		return f.fromError(err)
	}
	f.engine = engine
	// the socket of the selected endpoint is known only now
	if f.op == contract.BuildEnvironment || f.op == contract.StartEnvironment || f.op == contract.RebuildEnvironment {
		if refusal := def.checkProtected(f.protected()); refusal != nil {
			return f.fromError(refusal)
		}
	}
	return f.discover()
}

// loadDefinition reads the definition with the variables of the child
// environment.
func (f *flow) loadDefinition() (*Definition, error) {
	runtime := ""
	if policy := f.s.cfg.Policy; policy != nil {
		runtime = policy.Executables.Runtime
	}
	return LoadDefinitionEnv(f.root, nil, ChildEnvironment(runtime, f.s.cfg.Home, f.s.cfg.Environ, false))
}

// protected is protectedPaths for this process.
func (f *flow) protected() Protected {
	cfg := f.s.cfg
	out := Protected{Files: append([]string{}, cfg.Protected.Files...), Dirs: append([]string{}, cfg.Protected.Dirs...)}
	out.Dirs = append(out.Dirs, cfg.LockDir)
	if path := DefaultPolicyPath(cfg.Environ); path != "" {
		out.Dirs = append(out.Dirs, filepath.Dir(path))
	}
	if f.engine.Endpoint != "" {
		out.Files = append(out.Files, strings.TrimPrefix(f.engine.Endpoint, "unix://"))
	}
	if policy := cfg.Policy; policy != nil {
		out.Files = append(out.Files, policy.Path)
		if launcher := policy.Executables.Devcontainer; launcher != "" {
			out.Dirs = append(out.Dirs, filepath.Dir(launcher))
		}
		for _, executable := range []string{policy.Executables.Devcontainer, policy.Executables.Runtime, policy.Executables.Compose} {
			if executable != "" {
				out.Files = append(out.Files, executable)
				files, links := process.WayOf(executable, InterpreterSearch(policy.Executables.Runtime, executable == policy.Executables.Devcontainer))
				out.Files = append(out.Files, files...)
				out.Links = append(out.Links, links...)
			}
		}
	}
	for _, entry := range cfg.Environ {
		if path, ok := strings.CutPrefix(entry, "DOCKER_HOST=unix://"); ok {
			out.Files = append(out.Files, path)
		}
	}
	return out
}

// because is the reason that an executable of the policy is refused for: the
// directory, link or file and what is wrong with it.
func (f *flow) because(err error) string {
	var refused *process.Refused
	if !errors.As(err, &refused) {
		return ""
	}
	return " The path " + visible(f.s.cfg.Redactor.All(refused.Path)) + " " + refused.Reason + "."
}

func (f *flow) resolveTools() *contract.Result {
	policy := f.s.cfg.Policy
	resolve := func(path string) (process.ExecutableIdentity, error) {
		return f.s.cfg.Resolve(path, f.root, InterpreterSearch(policy.Executables.Runtime, path == policy.Executables.Devcontainer))
	}
	cli, err := resolve(policy.Executables.Devcontainer)
	if err != nil {
		return f.fail(CodeNotAuthorized, contract.Refused, "The Dev Container CLI of the operator policy cannot be used."+f.because(err))
	}
	run, err := resolve(policy.Executables.Runtime)
	if err != nil {
		return f.fail(CodeNotAuthorized, contract.Refused, "The container runtime of the operator policy cannot be used."+f.because(err))
	}
	tools := Tools{Devcontainer: cli.Path, Script: cli.Script, Runtime: run.Path, Root: f.root, Config: f.config,
		Env: ChildEnvironment(run.Path, f.s.cfg.Home, f.s.cfg.Environ, false)}
	if policy.Executables.Compose != "" {
		comp, err := resolve(policy.Executables.Compose)
		if err != nil {
			return f.fail(CodeNotAuthorized, contract.Refused, "The Compose executable of the operator policy cannot be used."+f.because(err))
		}
		tools.Compose = comp.Path
	}
	f.launcher = cli.Digest
	f.tools = tools
	f.rt = &Runtime{Runner: f.s.cfg.Runner, Tools: tools, OnChild: f.onChild, Redactor: f.s.cfg.Redactor}
	return nil
}

func (f *flow) computeDigest() *contract.Result {
	_, digest, err := f.def.InputDigest(f.boundPolicy, f.launcher)
	if err != nil {
		return f.fromError(err)
	}
	f.digest = digest
	return nil
}

// discover lists the environment (LC-041) and fills the context of the flow.
func (f *flow) discover() *contract.Result {
	// read_logs keeps no record and takes no lock (readLogs.record, readLogs.lock):
	// where the record store is unavailable it discovers without records.
	var records []operation.OperationRecord
	if f.s.cfg.Store != nil || f.req.Operation != contract.ReadLogs {
		var err error
		if records, err = ListEnvironment(f.s.cfg.Store, f.root, f.config); err != nil {
			return f.fail(CodeRecordUnavailable, contract.Failed, "The operation records cannot be read.")
		}
	}
	f.records = records
	f.envSpec = EnvSpec{Root: f.root, ConfigPath: f.config, Compose: f.def.Compose, RecordedIDs: RecordedContainerIDs(records),
		RecordedElsewhere: f.recordedElsewhere}
	disc, err := f.rt.Discover(f.ctx, f.envSpec)
	if err != nil {
		return f.fromError(err)
	}
	f.disc = disc
	return f.listBeforeLock()
}

// listBeforeLock finds the members of a Compose environment without a primary
// before the lock as well as under it (LC-350, LC-376), where a record names
// containers of this environment; scenario s26. Without a record the listing is
// made under the lock only (scenarios s19, s21). What it refuses is saved as a
// refused record under the lock.
func (f *flow) listBeforeLock() *contract.Result {
	switch f.op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment:
	default:
		return nil
	}
	if f.def.Compose == nil || f.disc.Primary() != nil || f.disc.Err() != nil || len(f.envSpec.RecordedIDs) == 0 {
		return nil
	}
	loose, err := f.rt.PreUpCheck(f.ctx, f.envSpec)
	if code, _, _, _, ok := RefusalFor(err); ok && code == CodeAmbiguous {
		f.looseErr = err
		return nil
	}
	if err != nil {
		return f.fromError(err)
	}
	f.loose = loose
	return nil
}

// recordedElsewhere is the input of LC-338: the container is listed by a
// record of another environment.
func (f *flow) recordedElsewhere(id string) bool {
	if f.s.cfg.Store == nil {
		return false
	}
	all, err := f.s.cfg.Store.List()
	if err != nil {
		return false
	}
	for _, rec := range all {
		if rec.ProjectRoot == f.root && rec.ConfigPath == f.config {
			continue
		}
		if RecordedContainerIDs([]operation.OperationRecord{rec})[id] {
			return true
		}
	}
	return false
}

// fail builds the result of a failure that is not tied to a record.
func (f *flow) fail(code string, outcome contract.Outcome, message string, evidence ...string) *contract.Result {
	res := f.base()
	res.Outcome = outcome
	res.Error = newError(code, outcome, message)
	if f.req.Operation == contract.ReadLogs {
		switch outcome {
		case contract.TimedOut:
			message = contract.ReadLogsTimeoutMessage
		case contract.Cancelled:
			message = contract.ReadLogsCancelledMessage
		}
		res.Error = contract.ReadError(code, message)
	}
	if len(evidence) > 0 {
		res.Evidence = append(res.Evidence, evidence...)
	}
	if outcome == contract.Partial {
		res.CompletedEffects, res.UnknownEffects = &[]contract.Effect{}, &[]contract.Effect{}
	}
	return res
}

// fromError maps what a step returned to a result: a refusal or SaveError of
// this package, a context error, or an unexpected error.
func (f *flow) fromError(err error) *contract.Result {
	if code, outcome, message, evidence, ok := RefusalFor(err); ok {
		res := f.fail(code, outcome, message)
		if len(evidence) > 0 {
			res.Evidence = append(f.sourceOnly(), evidence...)
		}
		return res
	}
	switch {
	case errors.Is(err, context.DeadlineExceeded):
		return f.fail(CodeTimeout, contract.TimedOut, "The time limit passed before any effect.")
	case errors.Is(err, context.Canceled):
		return f.fail(CodeCancelled, contract.Cancelled, "The operation was cancelled before any effect.")
	}
	return f.fail(CodeInternal, contract.Failed, "An internal error stopped the operation.")
}

func (f *flow) sourceOnly() []string {
	var out []string
	for _, e := range f.evidence {
		if strings.HasPrefix(e, "source-") {
			out = append(out, e)
		}
	}
	return out
}

// base is the envelope with the target and digest that are established.
func (f *flow) base() *contract.Result {
	res := &contract.Result{
		SchemaVersion: contract.ResultSchemaVersion, Operation: f.op, RequestID: f.req.RequestID,
		Actors:           contract.Actors{Initiator: f.req.Initiator, Executor: Executor},
		ChangedResources: []string{}, Warnings: append([]string{}, f.warnings...), Evidence: append([]string{}, f.evidence...),
	}
	if f.root != "" && f.op != contract.InvalidRequest {
		res.Target = &contract.Target{Scope: "operator", WorkspaceRoot: f.root, RuntimeContext: f.rctx.Name, ResourceID: f.targetID}
	}
	res.InputDigest = f.digest
	return res
}

// ok builds a successful envelope; the caller fills data and changed resources.
func (f *flow) ok(outcome contract.Outcome, data any, changed []string) *contract.Result {
	res := f.base()
	res.Outcome, res.Data = outcome, data
	if changed != nil {
		res.ChangedResources = sortedUnique(changed)
	}
	return res
}

func (f *flow) now() time.Time { return f.s.cfg.Now() }
