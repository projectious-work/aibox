// Package audiodiag implements the checks, the verdict and the host plans of
// audio-bridge@v1 for the helper executable aibox-audio. It mirrors
// scripts/spec/audio_bridge_reference.py. Checks reach the world only through
// the System port, so the scenarios of the specification run against a fake.
package audiodiag

import (
	"fmt"
	"strings"
)

// SchemaVersion is the wire constant of schemas/audio-diagnostics.schema.json.
const SchemaVersion = "aibox.audio-diagnostics/v1"

// Diagnosis is the class of the first failed check and, where the failure has
// one, its cause. cause is JSON null otherwise.
type Diagnosis struct {
	Class string  `json:"class"`
	Cause *string `json:"cause"`
}

// Check is one result. Reason is set only on skipped (AU-057); Detail holds
// identifiers, counts and fixed classes, never the output of a child (AU-054).
type Check struct {
	ID       string         `json:"id"`
	Status   string         `json:"status"`
	Required bool           `json:"required"`
	Reason   string         `json:"reason,omitempty"`
	Detail   map[string]any `json:"detail,omitempty"`

	class string
}

// Summary counts the checks by status.
type Summary struct {
	Pass    int `json:"pass"`
	Warn    int `json:"warn"`
	Fail    int `json:"fail"`
	Skipped int `json:"skipped"`
}

// OptionalTests records which optional tests were requested.
type OptionalTests struct {
	Play      bool `json:"play"`
	InputTest bool `json:"inputTest"`
}

// Document is the output of aibox-audio check and host check.
type Document struct {
	SchemaVersion string        `json:"schemaVersion"`
	Scope         string        `json:"scope"`
	Route         string        `json:"route"`
	Verdict       string        `json:"verdict"`
	Diagnosis     Diagnosis     `json:"diagnosis"`
	Checks        []Check       `json:"checks"`
	Summary       Summary       `json:"summary"`
	OptionalTests OptionalTests `json:"optionalTests"`
}

// Exit codes of aibox-audio (executable.exitCodes).
const (
	ExitOK         = 0
	ExitNotReady   = 1
	ExitUsage      = 2
	ExitIncomplete = 3
)

// ExitCode is the exit code of a verdict (diagnostics.verdict.exit).
func ExitCode(verdict string) int {
	switch verdict {
	case "not_ready":
		return ExitNotReady
	case "incomplete":
		return ExitIncomplete
	}
	return ExitOK
}

func newCheck(id, status string, required bool) Check {
	return Check{ID: id, Status: status, Required: required}
}

func skipped(id string, required bool, reason string) Check {
	c := newCheck(id, "skipped", required)
	c.Reason = reason
	return c
}

func (c Check) with(key string, value any) Check {
	if c.Detail == nil {
		c.Detail = map[string]any{}
	}
	c.Detail[key] = value
	return c
}

func (c Check) withClass(class string) Check {
	c.class = class
	return c
}

func (c Check) cause() *string {
	if v, ok := c.Detail["cause"].(string); ok {
		return &v
	}
	return nil
}

// finish derives the diagnosis, the verdict and the summary (AU-056, AU-078).
func finish(scope, route string, checks []Check, optional OptionalTests) Document {
	requested := map[string]bool{"output-play": optional.Play, "input-level": optional.InputTest}
	diagnosis := Diagnosis{Class: "none"}
	for _, c := range checks {
		if c.Status == "fail" {
			diagnosis = Diagnosis{Class: c.class, Cause: c.cause()}
			break
		}
	}
	var summary Summary
	verdict := "ready"
	incomplete, failed := false, false
	for _, c := range checks {
		switch c.Status {
		case "pass":
			summary.Pass++
		case "warn":
			summary.Warn++
		case "fail":
			summary.Fail++
			failed = true
		case "skipped":
			summary.Skipped++
			if c.Required || requested[c.ID] {
				incomplete = true
			}
		}
	}
	switch {
	case failed:
		verdict = "not_ready"
	case incomplete:
		verdict = "incomplete"
	case summary.Warn > 0:
		verdict = "ready_with_warnings"
	}
	return Document{
		SchemaVersion: SchemaVersion, Scope: scope, Route: route, Verdict: verdict,
		Diagnosis: diagnosis, Checks: checks, Summary: summary, OptionalTests: optional,
	}
}

// Human renders the same facts as the document in text, without control
// sequences (AU-052, AU-058).
func Human(d Document) string {
	var b strings.Builder
	fmt.Fprintf(&b, "aibox-audio %s check (route %s)\n", d.Scope, d.Route)
	fmt.Fprintf(&b, "verdict: %s\n", d.Verdict)
	if d.Diagnosis.Class != "none" {
		fmt.Fprintf(&b, "diagnosis: %s", d.Diagnosis.Class)
		if d.Diagnosis.Cause != nil {
			fmt.Fprintf(&b, " (cause: %s)", *d.Diagnosis.Cause)
		}
		b.WriteString("\n")
	}
	for _, c := range d.Checks {
		need := "optional"
		if c.Required {
			need = "required"
		}
		fmt.Fprintf(&b, "  %-8s %-17s %s", c.Status, c.ID, need)
		if c.Reason != "" {
			fmt.Fprintf(&b, ", reason %s", c.Reason)
		}
		for _, key := range sortedKeys(c.Detail) {
			fmt.Fprintf(&b, ", %s %s", key, detailText(c.Detail[key]))
		}
		b.WriteString("\n")
	}
	fmt.Fprintf(&b, "summary: %d pass, %d warn, %d fail, %d skipped\n", d.Summary.Pass, d.Summary.Warn, d.Summary.Fail, d.Summary.Skipped)
	fmt.Fprintf(&b, "optional tests: play %t, input test %t\n", d.OptionalTests.Play, d.OptionalTests.InputTest)
	return b.String()
}

func detailText(v any) string {
	if list, ok := v.([]string); ok {
		return strings.Join(list, " ")
	}
	return fmt.Sprint(v)
}
