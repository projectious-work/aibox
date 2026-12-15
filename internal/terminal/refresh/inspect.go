package refresh

import (
	"context"
	"errors"
	"os"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/localstore"
	"github.com/projectious-work/aibox/internal/usecase"
)

// OperationData is the payload of the local inspect_operation: exactly the
// members of the operation-core@v1 payload (TW-224).
type OperationData struct {
	OperationID       string            `json:"operationId"`
	OriginalOperation string            `json:"originalOperation"`
	State             string            `json:"state"`
	LastConfirmedStep string            `json:"lastConfirmedStep"`
	CompletedEffects  []contract.Effect `json:"completedEffects"`
	UnknownEffects    []contract.Effect `json:"unknownEffects"`
	NextAction        string            `json:"nextAction"`
}

// InspectOperation is inspect_operation in the context local (TW-224 to
// TW-227, TW-230): read only, no lock beyond the brief try-acquire, no record.
func (s *Service) InspectOperation(ctx context.Context, resolved *settings.Resolved, request InspectRequest, events usecase.Events) contract.Result {
	events.Emit(member("operation.started", logging.Info, contract.InspectOperation, request.Initiator))
	operation := usecase.Operation{
		Name: contract.InspectOperation, Class: usecase.Read, RequestID: request.RequestID, Initiator: request.Initiator,
		TimeLimit:       time.Duration(resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)) * time.Second,
		LoggingRequired: resolved.Flag(settings.LoggingRequired),
	}
	result := usecase.Execute(ctx, operation, s.d.Health, func(ctx context.Context) contract.Result {
		return s.inspectOperation(request)
	})
	return s.finish(events, request.Initiator, contract.InspectOperation, result)
}

func (s *Service) inspectOperation(req InspectRequest) contract.Result {
	r := s.base(contract.InspectOperation, req.RequestID, req.Initiator, "")
	if !idPattern.MatchString(req.RequestID) || !idPattern.MatchString(req.OperationID) {
		return fail(r, contract.Failed, contract.InvalidInput("the request or operation ID is not valid"))
	}
	root, err := project.CanonicalRoot(req.ProjectRoot)
	if err != nil {
		return fail(r, contract.Failed, contract.InvalidInput("the project root cannot be resolved"))
	}
	store, err := localstore.Open(localstore.Dir(s.d.Home, s.d.StateHome), false)
	if err != nil {
		if errors.Is(err, localstore.ErrAbsent) {
			return fail(r, contract.Failed, errUnknownOperation())
		}
		return fail(r, contract.Failed, errRecordUnavailable("the local operation store cannot be read"))
	}
	defer store.Close()
	rec, err := store.Records().Read(req.OperationID)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return fail(r, contract.Failed, errUnknownOperation())
		}
		return fail(r, contract.Failed, errRecordUnavailable("the local operation record cannot be read"))
	}
	if rec.ProjectRoot != root {
		return fail(r, contract.Failed, errUnknownOperation())
	}
	next := nextActionFor(rec.State)
	if !localstore.Terminal(rec.State) {
		next = "manual_recovery"
		if lock, err := store.TryRefresh(rec.ProjectRoot, rec.ConfigPath); err == nil {
			_ = lock.Release()
		} else if errors.Is(err, localstore.ErrBusy) {
			next = "inspect_operation"
		} else {
			return fail(r, contract.Failed, errRecordUnavailable("the local operation store cannot be read"))
		}
	}
	r.Target = &contract.Target{Scope: "local", WorkspaceRoot: root}
	r.InputDigest = rec.InputDigest
	r.Outcome = contract.Succeeded
	r.Data = OperationData{OperationID: rec.OperationID, OriginalOperation: string(rec.Operation), State: rec.State,
		LastConfirmedStep: rec.LastConfirmedStep, CompletedEffects: rec.CompletedEffects, UnknownEffects: rec.UnknownEffects, NextAction: next}
	return r
}

func nextActionFor(state string) string {
	switch state {
	case "succeeded", "no_change":
		return "none"
	case "failed", "refused":
		return "edit_configuration"
	}
	return "manual_recovery"
}
