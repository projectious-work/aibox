package contract

// The refusals of verify_target (target-handover@v1 errors), each
// with its category and next action.
var targetTable = map[string]errorRow{
	"handover_invalid":                {"invalid_input", "edit_configuration", false},
	"handover_untrusted":              {"denied", "none", false},
	"handover_deployment_not_allowed": {"denied", "edit_configuration", false},
	"handover_stale":                  {"denied", "none", false},
	"handover_capability_missing":     {"incompatible", "edit_configuration", false},
}

// TargetError builds the error of a verify_target result; an unknown code is
// internal_error.
func TargetError(code, message string) *Error {
	row, ok := targetTable[code]
	if !ok {
		return ReadError(CodeInternalError, message)
	}
	return &Error{Code: code, Category: row.category, Message: message, Retryable: row.retryable, NextAction: row.nextAction}
}
