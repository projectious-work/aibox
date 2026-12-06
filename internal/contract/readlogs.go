package contract

// Codes and rows of the read_logs table of operator-interface@v1
// (interfaces.json errors.codes). The table is not the one of
// environment-lifecycle@v2: a read has no record and is never partial.
const (
	CodeSourceUnavailable = "source_unavailable"
	CodeBusy              = "busy"
	CodeInputChanged      = "input_changed"
	CodeIdentityChanged   = "identity_changed"
	CodeUnsupportedState  = "unsupported_state"
	CodeNotAuthorized     = "not_authorized"
	CodeChildFailed       = "child_failed"
	CodeInternalError     = "internal_error"
	CodeOperationTimeout  = "operation_timeout"
	CodeOperationCancel   = "operation_cancelled"
	CodeInvalidInput      = "invalid_input"
)

type errorRow struct {
	category, nextAction string
	retryable            bool
}

var readTable = map[string]errorRow{
	CodeInvalidInput:      {"invalid_input", "edit_configuration", false},
	CodeInputChanged:      {"invalid_input", "inspect_environment", false},
	CodeNotAuthorized:     {"denied", "request_authorization", false},
	CodeIdentityChanged:   {"denied", "inspect_environment", false},
	CodeUnsupportedState:  {"invalid_input", "inspect_environment", false},
	CodeSourceUnavailable: {"incompatible", "edit_configuration", false},
	CodeBusy:              {"internal", "retry_read", true},
	CodeChildFailed:       {"child_failure", "inspect_environment", false},
	CodeInternalError:     {"internal", "manual_recovery", false},
	CodeOperationTimeout:  {"timeout", "retry_read", true},
	CodeOperationCancel:   {"interrupted", "retry_read", true},
}

// ReadError builds the error of a read_logs result with the category,
// retryable flag and next action of the table; an unknown code is internal_error.
func ReadError(code, message string) *Error {
	row, ok := readTable[code]
	if !ok {
		code, row = CodeInternalError, readTable[CodeInternalError]
	}
	return &Error{Code: code, Category: row.category, Message: message, Retryable: row.retryable, NextAction: row.nextAction}
}
