package usecase

import (
	"context"
	"errors"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/handover"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/settings"
)

// Targets is the verify_target use case (target-handover@v1). It reads the
// named files only and starts no process.
type Targets struct {
	// Health reports the file sink state.
	Health SinkHealth
	// Now is the time of the verification; time.Now by default.
	Now func() time.Time
}

// VerifyTargetRequest is one verify_target request.
type VerifyTargetRequest struct {
	RequestID, Initiator string
	// ProjectRoot is the workspace that the result belongs to, absolute.
	ProjectRoot string
	// Directory is the handover and Policy the target policy, both absolute.
	Directory, Policy string
}

// TargetData is the payload of verify_target. Infrastructure is the evidence
// of the producer; the request ID of the envelope is the ID of aibox.
type TargetData struct {
	Infrastructure Infrastructure             `json:"infrastructure"`
	Trust          string                     `json:"trust"`
	Signers        []string                   `json:"signers"`
	Targets        map[string]handover.Target `json:"targets"`
	ObservedAt     string                     `json:"observedAt"`
}

// Infrastructure names the exact ainfra run and result that were verified.
type Infrastructure struct {
	URI          string `json:"uri"`
	Deployment   string `json:"deployment"`
	RunID        string `json:"runId"`
	CompletedAt  string `json:"completedAt"`
	ResultDigest string `json:"resultDigest"`
}

// WarningUnsignedHandover is the warning of an accepted unsigned handover.
const WarningUnsignedHandover = "The handover is unsigned: the target policy allows it, but nothing proves who produced it."

// VerifyTarget verifies a handover against the target policy.
func (t Targets) VerifyTarget(ctx context.Context, resolved *settings.Resolved, request VerifyTargetRequest, events Events) contract.Result {
	member := func(name string, severity logging.Severity) logging.Event {
		return logging.Event{Severity: severity, Name: name, Component: "usecase", Operation: string(contract.VerifyTarget), Initiator: request.Initiator}
	}
	started := member("operation.started", logging.Info)
	started.Fields = map[string]string{"projectRoot": request.ProjectRoot}
	events.Emit(started)
	operation := Operation{
		Name: contract.VerifyTarget, Class: Read, RequestID: request.RequestID, Initiator: request.Initiator,
		TimeLimit:       time.Duration(resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)) * time.Second,
		LoggingRequired: resolved.Flag(settings.LoggingRequired),
	}
	result := Execute(ctx, operation, t.Health, func(context.Context) contract.Result { return t.verify(request) })
	ended := member("operation.finished", logging.Info)
	ended.Outcome = string(result.Outcome)
	if result.Error != nil {
		ended.ErrorCategory = result.Error.Category
	}
	interruption := ended
	interruption.Severity = logging.Warn
	switch result.Outcome {
	case contract.Succeeded:
		events.Emit(member("operation.validated", logging.Debug))
	case contract.Refused:
		interruption.Name, interruption.Fields = "operation.refused", map[string]string{"code": result.Error.Code}
		events.Emit(interruption)
	case contract.TimedOut:
		interruption.Name = "operation.timed_out"
		events.Emit(interruption)
	case contract.Cancelled:
		interruption.Name = "operation.cancelled"
		events.Emit(interruption)
	}
	events.Emit(ended)
	return result
}

func (t Targets) verify(request VerifyTargetRequest) contract.Result {
	result := contract.NewResult(contract.VerifyTarget, request.RequestID, request.Initiator)
	fail := func(err error) contract.Result {
		result.Outcome = contract.Failed
		var refusal *handover.Failure
		if !errors.As(err, &refusal) {
			result.Error = contract.ReadError(contract.CodeInternalError, "The verification failed inside aibox.")
			return result
		}
		if refusal.Code != handover.CodeInvalid {
			result.Outcome = contract.Refused
		}
		result.Error = contract.TargetError(refusal.Code, refusal.Message)
		return result
	}
	root, err := project.CanonicalRoot(request.ProjectRoot)
	if err != nil {
		result.Outcome, result.Error = contract.Failed, contract.InvalidInput("The project root is not a readable directory.")
		return result
	}
	result.Target = &contract.Target{Scope: "local", WorkspaceRoot: root}
	policyText, err := handover.ReadPolicy(request.Policy, request.Directory)
	if err != nil {
		return fail(err)
	}
	policy, err := handover.ParsePolicy(policyText)
	if err != nil {
		return fail(err)
	}
	files, err := handover.ReadFiles(request.Directory)
	if err != nil {
		return fail(err)
	}
	result.InputDigest = handover.InputDigest(files, policyText)
	now := time.Now
	if t.Now != nil {
		now = t.Now
	}
	at := now()
	verdict, err := handover.Verify(files, policy, at)
	if err != nil {
		return fail(err)
	}
	data := TargetData{
		Infrastructure: Infrastructure{URI: verdict.URI, Deployment: verdict.Deployment.Name, RunID: verdict.Run.ID,
			CompletedAt: verdict.Run.CompletedAt, ResultDigest: verdict.Result.Digest},
		Trust: "signed", Signers: verdict.Signers, Targets: verdict.Targets, ObservedAt: at.UTC().Format(time.RFC3339),
	}
	if !verdict.Signed {
		data.Trust = "unsigned"
		result.AddWarning(WarningUnsignedHandover)
	}
	result.Outcome, result.Data = contract.Succeeded, data
	return result
}
