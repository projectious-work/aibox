package lifecycle

import (
	"context"
	"fmt"
	"io"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/project"
)

// harnessBinaries is output.attach.harnesses.binaryPath.
var harnessBinaries = map[string]string{
	"claude": "/usr/local/bin/claude", "codex": "/usr/local/bin/codex", "gemini": "/usr/local/bin/gemini",
	"aider": "/usr/local/bin/aider", "continue": "/usr/local/bin/cn", "copilot": "/usr/local/bin/copilot",
	"opencode": "/usr/local/bin/opencode", "hermes": "/usr/local/bin/hermes", "tau": "/usr/local/bin/tau",
	"vibe": "/usr/local/bin/vibe", "pi": "/usr/local/bin/pi",
}

// AttachRequest is the request of the human-only command `attach`.
type AttachRequest struct {
	ProjectRoot    string
	ConfigPath     string
	RuntimeContext string
	// ResourceID is optional; where given it must be the one running container.
	ResourceID string
	// Harness is --harness (LC-358): one of the 11 identities or `openai`.
	Harness string
}

// AttachIO connects the terminal of aibox to the child.
type AttachIO struct {
	Stdin          io.Reader
	Stdout, Stderr io.Writer
}

// AttachError is a failure before the child started. Line is the one
// diagnostic line of output.attach.diagnostic; Exit is the code that `errors`
// assigns.
type AttachError struct {
	Code    string
	Message string
	Exit    int
}

func (e *AttachError) Error() string { return e.Code + ": " + e.Message }

// Line is `aibox: <code>: <message>` without a line feed.
func (e *AttachError) Line() string {
	return "aibox: " + e.Code + ": " + strings.NewReplacer("\n", " ", "\r", " ").Replace(e.Message)
}

func attachError(code string, outcome contract.Outcome, message string) *AttachError {
	res := contract.Result{Outcome: outcome, Error: newError(code, outcome, message)}
	return &AttachError{Code: code, Message: message, Exit: res.ExitCode()}
}

// Attach is LC-147, LC-148, LC-347 and LC-358: it requires exactly one running
// container, runs the delegated `exec` on the caller's terminal and returns the
// child's exit status. It takes no lock, saves no record, mutates nothing and
// starts no tmux, Yazi or status tooling.
func (s *Service) Attach(ctx context.Context, req AttachRequest, streams AttachIO) (int, *AttachError) {
	f := s.newFlow(ctx, Request{Operation: contract.InspectEnvironment, RequestID: "attach", Initiator: InitiatorCLI,
		ProjectRoot: req.ProjectRoot, ConfigPath: req.ConfigPath, RuntimeContext: req.RuntimeContext})
	binary := ""
	if req.Harness != "" {
		name := req.Harness
		if name == "openai" {
			name = "codex"
		}
		path, ok := harnessBinaries[name]
		if !ok {
			return 0, attachError(CodeInvalidInput, contract.Failed, "The harness is not one that attach can start.")
		}
		binary = path
	}
	if req.ResourceID != "" && !ValidContainerID(req.ResourceID) {
		return 0, attachError(CodeInvalidInput, contract.Failed, "resourceId is not a full container ID.")
	}
	fail := func(res *contract.Result) (int, *AttachError) {
		return 0, &AttachError{Code: res.Error.Code, Message: res.Error.Message, Exit: res.ExitCode()}
	}
	// policy: the loaded policy, its location, the root and the context; the
	// operations list names no `attach`.
	if res := f.checkAttachPolicy(); res != nil {
		return fail(res)
	}
	def, err := LoadDefinition(f.root, nil)
	if err != nil {
		return fail(f.fromError(err))
	}
	f.def, f.config = def, def.ConfigPath
	if def.Compose != nil && s.cfg.Policy.Executables.Compose == "" {
		return fail(f.fail(CodeDependencyMissing, contract.Failed, "The operator policy names no Compose executable for a Compose definition."))
	}
	if s.cfg.Policy.Executables.Devcontainer == "" || s.cfg.Policy.Executables.Runtime == "" {
		return fail(f.fail(CodeDependencyMissing, contract.Failed, "The operator policy names no executable for the Dev Container CLI or the runtime."))
	}
	if res := f.resolveTools(); res != nil {
		return fail(res)
	}
	engine, err := f.rt.Probe(ctx, f.rctx)
	if err != nil {
		return fail(f.fromError(err))
	}
	f.engine = engine
	if res := f.discover(); res != nil {
		return fail(res)
	}
	if err := f.disc.Err(); err != nil {
		return fail(f.fromError(err))
	}
	primary := f.disc.Primary()
	switch {
	case primary == nil:
		return fail(f.fail(CodeIdentityChanged, contract.Refused, "No container of this environment exists."))
	case req.ResourceID != "" && req.ResourceID != primary.ID:
		return fail(f.fail(CodeIdentityChanged, contract.Refused, "The container named by the request is not the container of this environment."))
	case !primary.Running:
		return fail(f.fail(CodeUnsupportedState, contract.Refused, "The container of this environment is not running."))
	}
	argv, err := f.rt.DelegatedArgv("exec", BuildOptions{Compose: def.Compose != nil}, primary.ID)
	if err != nil {
		return fail(f.fromError(err))
	}
	if binary != "" {
		argv[len(argv)-1] = binary
		fmt.Fprintf(streams.Stderr, "aibox attach: container %s (%s) of %s\nrecovery: docker ps; docker logs %s; devcontainer exec --container-id %s\n",
			primary.ID, primary.State, f.root, primary.ID, primary.ID)
	}
	code, runErr := process.Interact(process.Request{
		Executable: f.tools.Devcontainer, Arguments: argv, Directory: f.root,
		Environment: ChildEnvironment(f.tools.Runtime, s.cfg.Home, s.cfg.Environ, true),
	}, streams.Stdin, streams.Stdout, streams.Stderr)
	if runErr != nil {
		return 0, attachError(CodeDependencyMissing, contract.Failed, "The Dev Container CLI could not be started.")
	}
	return code, nil
}

// checkAttachPolicy is checkPolicy without the operation list.
func (f *flow) checkAttachPolicy() *contract.Result {
	f.op = contract.InspectEnvironment
	policy := f.s.cfg.Policy
	if policy == nil {
		return f.fail(CodeNotAuthorized, contract.Refused, "No valid operator policy is loaded.")
	}
	root, err := project.CanonicalRoot(f.req.ProjectRoot)
	if err != nil {
		return f.fail(CodeInvalidInput, contract.Failed, "The project root cannot be resolved.")
	}
	f.root = root
	f.config = root + "/" + ConfigRelPath
	if err := policy.CheckOutsideProject(root); err != nil || !policy.RootAllowed(root) {
		return f.fail(CodeNotAuthorized, contract.Refused, "The project root is not usable with the operator policy.")
	}
	rc, err := policy.SelectContext(f.req.RuntimeContext)
	if err != nil {
		if _, _, _, _, ok := RefusalFor(err); ok {
			return f.fromError(err)
		}
		return f.fail(CodeInvalidInput, contract.Failed, "The runtime context cannot be selected.")
	}
	f.rctx, f.policyDigest, f.boundPolicy = rc, policy.Digest, policy.InputBinding()
	return nil
}
