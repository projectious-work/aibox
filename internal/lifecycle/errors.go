// Package lifecycle implements the operations of environment-lifecycle@v2:
// build, start, stop, remove and rebuild an exact Dev Container environment,
// and inspect an environment or an operation record. The CLI and the MCP
// adapter share it. Native effects are only `stop`, `rm` and, for a proven
// purge, `volume rm` of an exact ID or name; everything else is delegated to
// the pinned Dev Container CLI or is a read.
package lifecycle

import (
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
)

// The error codes of interfaces.json errors.codes.
const (
	CodeInvalidInput          = "invalid_input"
	CodeInputChanged          = "input_changed"
	CodeRequestIDReused       = "request_id_reused"
	CodeUnsupportedState      = "unsupported_state"
	CodeLockfileMissing       = "lockfile_missing"
	CodeAmbiguous             = "ambiguous_environment"
	CodeUnknownOperation      = "unknown_operation"
	CodeNotAuthorized         = "not_authorized"
	CodeApprovalExpired       = "approval_expired"
	CodeIdentityChanged       = "identity_changed"
	CodeSensitiveRefused      = "sensitive_request_refused"
	CodeVolumeNotProven       = "volume_not_proven"
	CodePurgeNotSupported     = "purge_not_supported"
	CodeDependencyMissing     = "dependency_missing"
	CodeDependencyIncompat    = "dependency_incompatible"
	CodeUnsupportedDefinition = "unsupported_definition"
	CodeRemoteRuntime         = "remote_runtime_unsupported"
	CodeBusy                  = "busy"
	CodeChildFailed           = "child_failed"
	CodePostcondition         = "postcondition_failed"
	CodeRecordUnavailable     = "operation_record_unavailable"
	CodeInternal              = "internal_error"
	CodeRecoveryRequired      = "recovery_required"
	CodeTimeout               = "operation_timeout"
	CodeCancelled             = "operation_cancelled"
)

type errorRow struct {
	category   string
	retryable  bool
	nextAction string
}

// errorTable is interfaces.json errors.codes.
var errorTable = map[string]errorRow{
	CodeInvalidInput:          {"invalid_input", false, "edit_configuration"},
	CodeInputChanged:          {"invalid_input", false, "inspect_environment"},
	CodeRequestIDReused:       {"invalid_input", false, "none"},
	CodeUnsupportedState:      {"invalid_input", false, "inspect_environment"},
	CodeLockfileMissing:       {"invalid_input", false, "edit_configuration"},
	CodeAmbiguous:             {"invalid_input", false, "inspect_environment"},
	CodeUnknownOperation:      {"invalid_input", false, "none"},
	CodeNotAuthorized:         {"denied", false, "request_authorization"},
	CodeApprovalExpired:       {"denied", false, "request_authorization"},
	CodeIdentityChanged:       {"denied", false, "inspect_environment"},
	CodeSensitiveRefused:      {"denied", false, "edit_configuration"},
	CodeVolumeNotProven:       {"denied", false, "inspect_environment"},
	CodePurgeNotSupported:     {"incompatible", false, "read_guide"},
	CodeDependencyMissing:     {"missing_dependency", false, "install_dependency"},
	CodeDependencyIncompat:    {"incompatible", false, "install_dependency"},
	CodeUnsupportedDefinition: {"incompatible", false, "edit_configuration"},
	CodeRemoteRuntime:         {"incompatible", false, "read_guide"},
	CodeBusy:                  {"internal", true, "inspect_operation"},
	CodeChildFailed:           {"child_failure", false, "inspect_operation"},
	CodePostcondition:         {"partial_failure", false, "inspect_operation"},
	CodeRecordUnavailable:     {"internal", false, "manual_recovery"},
	CodeInternal:              {"internal", false, "manual_recovery"},
	CodeRecoveryRequired:      {"partial_failure", false, "inspect_operation"},
	CodeTimeout:               {"timeout", false, "none"},
	CodeCancelled:             {"interrupted", false, "none"},
}

// maxMessage is LC-221.
const maxMessage = 4096

// newError builds the structured error of a code with the fixed category,
// retryable flag and next action of the table. For a partial outcome the
// timeout and cancellation codes point at inspect_operation, and the record
// and internal codes at manual_recovery.
func newError(code string, outcome contract.Outcome, message string) *contract.Error {
	row, known := errorTable[code]
	if !known {
		row = errorTable[CodeInternal]
		code = CodeInternal
	}
	next := row.nextAction
	if outcome == contract.Partial && (code == CodeTimeout || code == CodeCancelled) {
		next = "inspect_operation"
	}
	if len(message) > maxMessage {
		message = message[:maxMessage]
	}
	return &contract.Error{Code: code, Category: row.category, Message: message, Retryable: row.retryable, NextAction: next}
}

// refusal is a refusal that a step returns to the flow: the result carries
// outcome refused or failed, the code and a fixed message.
type refusal struct {
	code    string
	outcome contract.Outcome
	message string
	// evidence are references such as operation-record:<id> (LC-101, LC-121).
	evidence []string
}

func (r *refusal) Error() string { return r.code + ": " + r.message }

func refuse(code, message string) *refusal {
	outcome := contract.Refused
	for _, failed := range []string{CodeInvalidInput, CodeDependencyMissing, CodeDependencyIncompat, CodeUnknownOperation, CodeInternal} {
		if code == failed {
			outcome = contract.Failed
		}
	}
	return &refusal{code: code, outcome: outcome, message: message}
}

// safeName reduces a name taken from a project file (a file, a service, a
// key) to a bounded set of characters, so that an error message never carries
// executable or secret text (LC-221).
func safeName(name string) string {
	var b strings.Builder
	for _, r := range name {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9', r == '.', r == '_', r == '-', r == '/', r == ':':
			b.WriteRune(r)
		default:
			b.WriteByte('?')
		}
		if b.Len() >= 96 {
			break
		}
	}
	return b.String()
}
