package migrate

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// Finding is one fact that needs the operator (MG-014): a closed code, the severity and status of its class, a message
// that begins with the bracketed reason, and a remediation sentence. It never holds a value of the project.
type Finding struct {
	Code        string
	Severity    string
	Status      string
	Message     string
	Source      string
	Path        string
	Remediation string
}

// newFinding builds the finding of a registry code.
func newFinding(code, reason, path, source, detail string) Finding {
	spec, ok := catalog().findings[code]
	if !ok {
		panic("migrate: unregistered finding code " + code)
	}
	cl := catalog().classes[spec.class]
	msg := fmt.Sprintf("[%s] %s", reason, strings.ReplaceAll(code, "_", " "))
	if detail != "" {
		msg += ": " + detail
	}
	if source == "" {
		source = "plan"
	}
	return Finding{Code: code, Severity: cl[0], Status: cl[1], Message: msg, Source: source, Path: path, Remediation: spec.remediation}
}

// Class is blocker, acknowledge or info.
func (f Finding) Class() string {
	switch f.Severity {
	case "error":
		return "blocker"
	case "warning":
		return "acknowledge"
	}
	return "info"
}

// Doc is the plan form of the finding (the member order of the reference documents).
func (f Finding) Doc() *Obj {
	o := O("code", f.Code, "severity", f.Severity, "status", f.Status, "message", f.Message, "source", f.Source, "remediation", f.Remediation)
	if f.Path != "" {
		o.Set("path", f.Path)
	}
	return o
}

// TimedDoc is the finding as the envelope reports it: the envelope, never the plan, adds the observation time.
func (f Finding) TimedDoc(at string) *Obj { return f.Doc().Set("observedAt", at) }

var nameRE = regexp.MustCompile(`^[A-Za-z0-9_.\[\]/:-]{1,128}$`)

// safeName keeps a path or a name in a finding only if it has a harmless shape; the value of a project never enters a finding.
func safeName(s string) string {
	if nameRE.MatchString(s) {
		return s
	}
	return "<invalid-name>"
}

var cleanRE = regexp.MustCompile(`^[A-Za-z0-9._+-]{1,40}$`)

func cleanText(s string) string {
	if cleanRE.MatchString(s) && !secretValue(s) {
		return s
	}
	return "<unrepresentable>"
}

var severityRank = map[string]int{"error": 0, "warning": 1, "info": 2}

// dedupeFindings removes repeats and orders by severity, code, path and message (interfaces.json `plan.order`).
func dedupeFindings(fs []Finding) []Finding {
	seen := map[Finding]bool{}
	var out []Finding
	for _, f := range fs {
		if !seen[f] {
			seen[f] = true
			out = append(out, f)
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		a, b := out[i], out[j]
		if severityRank[a.Severity] != severityRank[b.Severity] {
			return severityRank[a.Severity] < severityRank[b.Severity]
		}
		if a.Code != b.Code {
			return a.Code < b.Code
		}
		if a.Path != b.Path {
			return a.Path < b.Path
		}
		return a.Message < b.Message
	})
	return out
}
