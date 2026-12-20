// Package doctor is the pure core of the read-only diagnostics of doctor@v1:
// the closed finding registry, the checks over a project tree and injected
// facts, the ordering, the completeness flag and the exit class. It starts no
// child process, opens no socket and writes nothing; the adapters of its
// ports (files, settings, the container, the engine, a registry) live in
// the packages that compose it.
package doctor

import "strings"

type reason struct{ name, status, template string }

type row struct {
	code, severity, needs string
	exit                  int
	guide, action         string
	reasons               []reason
}

// Needs values of a check.
const (
	needsProject   = "project"
	needsProcess   = "process"
	needsContainer = "container"
	needsNetwork   = "network"
	needsHost      = "host"
)

// Contexts of a run.
const (
	ContextLocal    = "local"
	ContextOperator = "operator"
)

// Statuses of a finding.
const (
	Passed        = "passed"
	Failed        = "failed"
	Skipped       = "skipped"
	Unavailable   = "unavailable"
	NotAuthorized = "not_authorized"
)

const passedMessage = "[ok] The check found no problem."

var genericReasons = map[string]map[string]string{
	Skipped: {"not_applicable": "This check does not apply to the project.", "not_configured": "No threshold is configured.", "offline": "The online check is off.",
		"prerequisite_failed": "A prerequisite check failed.", "delegated": "The audio helper owns this check."},
	Unavailable: {"not_in_container": "The check needs the workspace container.", "probe_failed": "The probe failed.",
		"not_visible": "The host path is not visible from here.", "truncated": "More subjects failed than the result keeps."},
	NotAuthorized: {"network_not_allowed": "The context does not allow network reads."},
}

var scopes = map[string][]string{
	needsProject: {ContextLocal, ContextOperator}, needsProcess: {ContextLocal, ContextOperator}, needsContainer: {ContextLocal},
	needsNetwork: {ContextLocal, ContextOperator}, needsHost: {ContextOperator},
}

var (
	byCode  = map[string]*row{}
	index   = map[string]int{}
	allCode []string
)

func init() {
	for i := range rows {
		r := &rows[i]
		byCode[r.code] = r
		index[r.code] = i
		allCode = append(allCode, r.code)
	}
}

// Codes lists every finding code in registry order.
func Codes() []string { return append([]string(nil), allCode...) }

// InContext reports whether the check runs in the context.
func InContext(code, context string) bool {
	r, ok := byCode[code]
	if !ok {
		return false
	}
	for _, s := range scopes[r.needs] {
		if s == context {
			return true
		}
	}
	return false
}

// Remediation is the text of a code: one action and the guide to read.
func Remediation(code string) string {
	r := byCode[code]
	return r.action + " Read the guide aibox://guides/v1/" + r.guide + " for the steps."
}

// Guide returns the guide topic of a code.
func Guide(code string) string { return byCode[code].guide }

// Severity returns the severity of a code.
func Severity(code string) string { return byCode[code].severity }

// Row is the exported view of one registry row (the generated reference table and the golden test).
type Row struct {
	Code, Severity, Needs, Guide, Remediation string
	Scopes                                    []string
	Exit                                      int
	Reasons                                   []Reason
}

// Reason is one reason of a code with its status and message template.
type Reason struct{ Name, Status, Message string }

// Registry returns the registry in order.
func Registry() []Row {
	out := make([]Row, 0, len(rows))
	for _, r := range rows {
		x := Row{Code: r.code, Severity: r.severity, Needs: r.needs, Guide: r.guide, Remediation: Remediation(r.code), Scopes: scopes[r.needs], Exit: r.exit}
		for _, re := range r.reasons {
			x.Reasons = append(x.Reasons, Reason{re.name, re.status, "[" + re.name + "] " + re.template})
		}
		out = append(out, x)
	}
	return out
}

// subject replaces a project-controlled name that does not match findings.subject.
func subject(value string) string {
	if n := len(value); n < 1 || n > 200 {
		return "<invalid>"
	}
	for i := 0; i < len(value); i++ {
		c := value[i]
		ok := c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || strings.IndexByte("._/:@~,-", c) >= 0
		if !ok {
			return "<invalid>"
		}
	}
	return value
}
