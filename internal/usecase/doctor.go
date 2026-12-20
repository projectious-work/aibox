package usecase

import (
	"context"
	"errors"
	"path/filepath"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/doctorfacts"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// Doctor is the check_workspace use case (context local) with its ports.
type Doctor struct {
	// Health reports the file sink state.
	Health SinkHealth
	// Redactor redacts sources and findings.
	Redactor *redact.Redactor
	// Facts builds the facts of one request from the effective configuration;
	// nil selects the container files of this process.
	Facts func(doctor.Settings) doctor.Facts
}

// CheckRequest is one check_workspace request from the CLI or MCP.
type CheckRequest struct {
	RequestID string
	// Initiator is cli or mcp.
	Initiator string
	// ProjectRoot is the project path as given, made absolute.
	ProjectRoot string
	// CanonicalOnly requires a canonical absolute root (MCP).
	CanonicalOnly bool
	// ConfigPath, where given, must select the native definition.
	ConfigPath string
	// Checks is the explicit selection; empty runs every check of the context.
	Checks []string
	// Online asks for the registry reads of feature.lock-current (the operator context only).
	Online bool
	// ExpectedInputDigest, where given, must equal the current digest.
	ExpectedInputDigest string
}

// CheckWorkspace runs the checks of the context local with the settings
// resolved diagnostically (DR-062) and emits the events of operator-interface@v4.
func (d Doctor) CheckWorkspace(ctx context.Context, diagnostic settings.Diagnostic, request CheckRequest, events Events) contract.Result {
	member := func(name string, severity logging.Severity) logging.Event {
		return logging.Event{Severity: severity, Name: name, Component: "usecase", Operation: string(contract.CheckWorkspace), Initiator: request.Initiator}
	}
	started := member("operation.started", logging.Info)
	started.Fields = map[string]string{"projectRoot": request.ProjectRoot}
	events.Emit(started)
	limit := settings.ReadClassLimitSeconds
	if diagnostic.Resolved != nil {
		limit = diagnostic.Resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)
	}
	operation := Operation{Name: contract.CheckWorkspace, Class: Read, RequestID: request.RequestID, Initiator: request.Initiator,
		TimeLimit: time.Duration(limit) * time.Second}
	result := Execute(ctx, operation, d.Health, func(ctx context.Context) contract.Result { return d.check(ctx, diagnostic, request, events) })
	if result.Outcome == contract.Succeeded {
		events.Emit(member("operation.validated", logging.Debug))
	}
	if result.Outcome == contract.Cancelled || result.Outcome == contract.TimedOut {
		interrupted := member("operation.cancelled", logging.Warn)
		if result.Outcome == contract.TimedOut {
			interrupted.Name = "operation.timed_out"
		}
		interrupted.Outcome, interrupted.ErrorCategory = string(result.Outcome), result.Error.Category
		events.Emit(interrupted)
	}
	finished := member("operation.finished", logging.Info)
	finished.Outcome = string(result.Outcome)
	if result.Error != nil {
		finished.ErrorCategory = result.Error.Category
	}
	events.Emit(finished)
	if d.Health != nil && d.Health.FileSinkFailed() {
		result.AddWarning(contract.WarningLogSinkDegraded)
	}
	return result
}

func (d Doctor) check(ctx context.Context, diagnostic settings.Diagnostic, request CheckRequest, events Events) contract.Result {
	result := contract.NewResult(contract.CheckWorkspace, request.RequestID, request.Initiator)
	invalid := func(message string) contract.Result {
		result.Outcome, result.Error = contract.Failed, contract.ReadError(contract.CodeInvalidInput, message)
		return result
	}
	if request.CanonicalOnly && (!filepath.IsAbs(request.ProjectRoot) || filepath.Clean(request.ProjectRoot) != request.ProjectRoot) {
		return invalid("The project root is not a canonical absolute path.")
	}
	if err := doctor.ValidateChecks(doctor.ContextLocal, request.Checks); err != nil {
		var selection *doctor.CheckSelectionError
		if errors.As(err, &selection) {
			return invalid("The check selection is not valid: it names a check that does not run in this context, repeats a check or has more than 64 entries.")
		}
		return invalid("The check selection is not valid.")
	}
	root, err := project.CanonicalRoot(request.ProjectRoot)
	if err != nil || request.CanonicalOnly && root != request.ProjectRoot {
		return invalid("The project root cannot be resolved to a directory.")
	}
	if request.ConfigPath != "" {
		real, err := filepath.EvalSymlinks(request.ConfigPath)
		if err != nil || real != filepath.Join(root, filepath.FromSlash(doctor.DefaultConfig)) {
			return invalid("Only the configuration " + doctor.DefaultConfig + " can be selected.")
		}
	}
	digest := doctorfacts.Digest(root)
	result.Target = &contract.Target{Scope: "local", WorkspaceRoot: root}
	result.InputDigest = digest
	if request.ExpectedInputDigest != "" && request.ExpectedInputDigest != digest {
		result.Outcome = contract.Refused
		result.Error = contract.ReadError(contract.CodeInputChanged, "The declared input changed since the expected digest was computed.")
		return result
	}
	if err := ctx.Err(); err != nil {
		return result
	}
	factsOf := d.Facts
	if factsOf == nil {
		factsOf = func(s doctor.Settings) doctor.Facts {
			facts := doctorfacts.ForProcess(s)
			facts.ProjectRoot = root
			return facts
		}
	}
	run := doctor.Run(doctor.Request{Ctx: ctx, Context: doctor.ContextLocal, Checks: request.Checks, Offline: !request.Online},
		doctor.NewOSProject(root), factsOf(doctorfacts.SettingsOf(diagnostic, d.Redactor, root)))
	if ctx.Err() != nil {
		return result // answered or cancelled: no further work for this request
	}
	run.Data = Redacted(d.Redactor, run.Data)
	result.Outcome, result.Data = contract.Succeeded, run.Data
	doctorfacts.Emit(events.Emit, contract.CheckWorkspace, request.Initiator, run.Data, run.Exit)
	return result
}

// Redacted passes every message and path of a result through the redaction of settings-and-logging@v1.
func Redacted(redactor *redact.Redactor, data doctor.Data) doctor.Data {
	if redactor == nil {
		return data
	}
	for i := range data.Findings {
		f := &data.Findings[i]
		f.Message, f.Path = redactor.All(f.Message), redactor.All(f.Path)
	}
	return data
}
