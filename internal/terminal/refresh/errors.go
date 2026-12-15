package refresh

import (
	"regexp"

	"github.com/projectious-work/aibox/internal/contract"
)

var idPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)

func errUnsupported(msg string) *contract.Error {
	return &contract.Error{Code: "unsupported_definition", Category: "incompatible", Message: msg, NextAction: "edit_configuration"}
}

func errNotOwned(msg string) *contract.Error {
	return &contract.Error{Code: "target_not_owned", Category: "denied", Message: msg, NextAction: "edit_configuration"}
}

func errInputChanged() *contract.Error {
	return &contract.Error{Code: "input_changed", Category: "invalid_input", NextAction: "retry_read",
		Message: "the input digest changed since the inspection; run inspect_workspace and submit again"}
}

func errBusy() *contract.Error {
	return &contract.Error{Code: "busy", Category: "internal", Retryable: true, NextAction: "retry_read", Message: "another refresh holds the lock"}
}

func errReused() *contract.Error {
	return &contract.Error{Code: "request_id_reused", Category: "invalid_input", NextAction: "none", Message: "request ID used with a different request"}
}

func errReload(msg string) *contract.Error {
	return &contract.Error{Code: "reload_failed", Category: "child_failure", Message: msg, NextAction: "edit_configuration"}
}

func errUnknownOperation() *contract.Error {
	return &contract.Error{Code: "unknown_operation", Category: "invalid_input", NextAction: "none",
		Message: "no local operation record with this ID for this project root"}
}

func errRecordUnavailable(msg string) *contract.Error {
	return contract.OperationRecordUnavailable(msg)
}

func errInterrupted(partial bool) *contract.Error {
	e := &contract.Error{Code: "operation_interrupted", Category: "interrupted", NextAction: "inspect_operation",
		Message: "the operation was interrupted before it finished; a later refresh reconciled its record"}
	if partial {
		e.Category, e.NextAction = "partial_failure", "manual_recovery"
		e.Message = "the operation was interrupted after an effect that cannot be confirmed; inspect the workspace and its tmux configuration"
	}
	return e
}
