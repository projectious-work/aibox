package usecase

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/logread"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// Logs is the read_logs use case of the aibox source (local context). The
// runtime source belongs to the operator use cases of package lifecycle.
type Logs struct {
	// Health reports the file sink state.
	Health SinkHealth
	// Redactor redacts every entry.
	Redactor *redact.Redactor
	// Paths confines the log file to the permitted root (LOG-014).
	Paths settings.Paths
	// Now defaults to time.Now.
	Now func() time.Time
}

// ReadLogsRequest is the normalized request of the aibox source.
type ReadLogsRequest struct {
	RequestID, Initiator string
	// ProjectRoot is the canonical project root; it only locates settings.
	ProjectRoot string
	Tail        int
	Since       string
	// ExpectedInputDigest is the optional digest of the log file path.
	ExpectedInputDigest string
}

// FileDigest is sha256 of the UTF-8 bytes of the absolute resolved log file path.
func FileDigest(path string) string {
	sum := sha256.Sum256([]byte(path))
	return "sha256:" + hex.EncodeToString(sum[:])
}

// ReadAibox reads the log of aibox itself, with the events and the time limit
// of every read.
func (l Logs) ReadAibox(ctx context.Context, resolved *settings.Resolved, request ReadLogsRequest, events Events) contract.Result {
	member := func(name string, severity logging.Severity) logging.Event {
		return logging.Event{Severity: severity, Name: name, Component: "usecase", Operation: string(contract.ReadLogs), Initiator: request.Initiator}
	}
	started := member("operation.started", logging.Info)
	started.Fields = map[string]string{"projectRoot": request.ProjectRoot}
	events.Emit(started)
	operation := Operation{
		Name: contract.ReadLogs, Class: Read, RequestID: request.RequestID, Initiator: request.Initiator,
		TimeLimit:       time.Duration(resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)) * time.Second,
		LoggingRequired: resolved.Flag(settings.LoggingRequired),
	}
	events.Emit(member("operation.validated", logging.Debug))
	result := Execute(ctx, operation, l.Health, func(ctx context.Context) contract.Result {
		return l.read(ctx, resolved, request)
	})
	if result.Outcome == contract.TimedOut {
		timedOut := member("operation.timed_out", logging.Warn)
		timedOut.Outcome, timedOut.ErrorCategory = string(result.Outcome), result.Error.Category
		events.Emit(timedOut)
	}
	if result.Outcome == contract.Cancelled {
		cancelled := member("operation.cancelled", logging.Warn)
		cancelled.Outcome, cancelled.ErrorCategory = string(result.Outcome), result.Error.Category
		events.Emit(cancelled)
	}
	finished := member("operation.finished", logging.Info)
	finished.Outcome = string(result.Outcome)
	if result.Error != nil {
		finished.ErrorCategory = result.Error.Category
	}
	events.Emit(finished)
	return normalizeReadResult(result)
}

// normalizeReadResult gives a read the error row of the read table, so that
// the interruption results of Execute carry retry_read.
func normalizeReadResult(result contract.Result) contract.Result {
	if result.Error != nil {
		result.Error = contract.ReadError(result.Error.Code, result.Error.Message)
	}
	return result
}

func (l Logs) read(ctx context.Context, resolved *settings.Resolved, request ReadLogsRequest) contract.Result {
	now := time.Now
	if l.Now != nil {
		now = l.Now
	}
	result := contract.NewResult(contract.ReadLogs, request.RequestID, request.Initiator)
	result.Target = &contract.Target{Scope: "local", WorkspaceRoot: request.ProjectRoot}
	fail := func(code string, outcome contract.Outcome, message string) contract.Result {
		result.Outcome = outcome
		result.Error = contract.ReadError(code, message)
		return result
	}
	file := resolved.Text(settings.LoggingFile)
	result.InputDigest = FileDigest(file)
	if file == "" {
		return fail(contract.CodeSourceUnavailable, contract.Failed, "No file sink is configured, so the aibox log has no source; set logging.file in the settings and try again.")
	}
	confined, err := l.Paths.ConfineLogFile(file)
	if err != nil || confined != file {
		return fail(contract.CodeSourceUnavailable, contract.Failed, "The log file is outside the permitted log directory, so the aibox log has no source; set logging.file in the settings and try again.")
	}
	if resolved.Get(settings.LoggingFile).Link {
		return fail(contract.CodeSourceUnavailable, contract.Failed, "The log file is a symbolic link, which is never followed, so the aibox log has no source; set logging.file to a regular file and try again.")
	}
	if request.ExpectedInputDigest != "" && request.ExpectedInputDigest != result.InputDigest {
		return fail(contract.CodeInputChanged, contract.Refused, "The declared input set changed since the digest of the request; nothing was read.")
	}
	data, warnings, err := logread.ReadAibox(l.Redactor, file, logread.Window{Tail: request.Tail, Since: request.Since, Current: request.RequestID, Context: ctx}, now())
	if err != nil {
		if ctx.Err() != nil {
			return result
		}
		return fail(contract.CodeSourceUnavailable, contract.Failed, "The aibox log file and its rotation set cannot be read; check logging.file and try again.")
	}
	result.Warnings = append(result.Warnings, warnings...)
	result.Outcome = contract.Succeeded
	result.Data = data
	return logread.Fit(result)
}
