package contract

// WarningLogSinkDegraded is the result warning when the file sink failed
// during the operation (LOG-030).
const WarningLogSinkDegraded = "log_sink_degraded"

// ConfigurationEntry is one element of data.configuration of
// inspect_workspace: a native entry or a settings entry with its provenance.
type ConfigurationEntry struct {
	// Key is a native key such as devcontainer.config or a settings key.
	Key string `json:"key"`
	// Value is the effective, redacted value; null means unset.
	Value any `json:"value"`
	// Redacted is true when Value holds the redaction replacement.
	Redacted bool `json:"redacted"`
	// Layer is the winning layer.
	Layer string `json:"layer"`
	// Source is the winning source, redacted.
	Source string `json:"source"`
	// Domain is native, process or workspace.
	Domain string `json:"domain"`
	// InvocationOnly is true only when the winning layer is invocation.
	InvocationOnly bool `json:"invocationOnly"`
	// Overridden lists lower values, highest layer first (CFG-062).
	Overridden []OverriddenValue `json:"overridden,omitempty"`
}

// OverriddenValue is a lower layer's value that lost to a higher layer.
type OverriddenValue struct {
	Layer    string `json:"layer"`
	Source   string `json:"source"`
	Value    any    `json:"value"`
	Redacted bool   `json:"redacted"`
}

// SettingsSource is one element of data.settingsSources (CFG-063).
type SettingsSource struct {
	// Layer is system, user, project or env_file.
	Layer string `json:"layer"`
	// Path is absolute, redacted, with the home prefix as ~.
	Path string `json:"path"`
	// State is loaded or absent.
	State string `json:"state"`
}

// CredentialEntry is one element of data.credentialDelivery: the read-only
// classification of one credential-bearing request of the selected
// devcontainer.json (credential-transfer@v1, CT-092). It never holds a value,
// a source path or a secret id.
type CredentialEntry struct {
	// Kind is one of inspection.credentialDelivery.kinds.
	Kind string `json:"kind"`
	// Class is sensitive or ordinary.
	Class string `json:"class"`
	// SourceForm is the form of the source, never the source.
	SourceForm string `json:"sourceForm"`
	// Target is the container path, a name or a flag, redacted and cut.
	Target string `json:"target"`
	// Access is read_only, read_write or not_applicable.
	Access string `json:"access"`
	// Input is the RFC 6901 pointer of the member, escaped, redacted and cut.
	Input string `json:"input"`
}

// CredentialDelivery is data.credentialDelivery; empty is not absent.
type CredentialDelivery []CredentialEntry

// WorkspaceData is the closed inspect_workspace payload. SettingsSources and
// CredentialDelivery are present only in the effective-configuration view
// (CFG-067, CT-092); CredentialDeliveryTruncated only after an overflow
// (CT-098).
type WorkspaceData struct {
	State                       string               `json:"state"`
	Resources                   []any                `json:"resources"`
	Configuration               []ConfigurationEntry `json:"configuration"`
	ObservedAt                  string               `json:"observedAt"`
	SettingsSources             []SettingsSource     `json:"settingsSources,omitempty"`
	CredentialDelivery          *CredentialDelivery  `json:"credentialDelivery,omitempty"`
	CredentialDeliveryTruncated bool                 `json:"credentialDeliveryTruncated,omitempty"`
	// HarnessState is present on every successful inspect (harness-state@v2,
	// HS-090), with or without the effective-configuration view.
	HarnessState *HarnessState `json:"harnessState,omitempty"`
}

// The structured errors of this version (interfaces.json, errors).

// InvalidInput is a defect in the request, the settings or the project.
func InvalidInput(message string) *Error {
	return &Error{Code: "invalid_input", Category: "invalid_input", Message: message, Retryable: false, NextAction: "edit_configuration"}
}

// OperationTimeout reports an operation that exceeded its time limit.
func OperationTimeout(message string) *Error {
	return &Error{Code: "operation_timeout", Category: "timeout", Message: message, Retryable: true, NextAction: "retry_read"}
}

// OperationCancelled reports an operation interrupted by SIGINT or SIGTERM.
func OperationCancelled(message string) *Error {
	return &Error{Code: "operation_cancelled", Category: "interrupted", Message: message, Retryable: true, NextAction: "retry_read"}
}

// OperationRecordUnavailable refuses a mutating operation while a required
// file sink has failed (LOG-031, D16).
func OperationRecordUnavailable(message string) *Error {
	return &Error{Code: "operation_record_unavailable", Category: "internal", Message: message, Retryable: false, NextAction: "manual_recovery"}
}

// NewResult returns an envelope with the common lists present and empty.
func NewResult(operation Operation, requestID, initiator string) Result {
	return Result{
		SchemaVersion: ResultSchemaVersion, Operation: operation, RequestID: requestID,
		Actors:           Actors{Initiator: initiator, Executor: "aibox"},
		ChangedResources: []string{}, Warnings: []string{}, Evidence: []string{},
	}
}

// InvalidRequestResult is the envelope of a failure before the operation
// starts: operation invalid_request, no target and no input digest (OUT-006).
func InvalidRequestResult(requestID, initiator, message string) Result {
	result := NewResult(InvalidRequest, requestID, initiator)
	result.Outcome = Failed
	result.Error = InvalidInput(message)
	return result
}

// AddWarning appends a warning once.
func (r *Result) AddWarning(warning string) {
	for _, existing := range r.Warnings {
		if existing == warning {
			return
		}
	}
	r.Warnings = append(r.Warnings, warning)
}

// The normative messages of read_logs for a cancelled or timed out call
// (readLogs.messages), on every path of the call.
const (
	ReadLogsCancelledMessage = "The read was cancelled; it has no effect to inspect."
	ReadLogsTimeoutMessage   = "The time limit ended during the read; it has no effect to inspect."
)
