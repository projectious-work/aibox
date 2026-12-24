package output

import (
	"encoding/json"
	"fmt"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
)

// humanDoctor is the human projection of a doctor result (doctor@v3 result.human): the failed errors first,
// then the failed warnings, the failed info findings, the unavailable, the not authorized and the
// skipped findings, and the count of the passed ones; each failed finding prints its code, its message
// and its remediation; the exit class and the counts close the output. Its wording is not a contract. result says that these are findings;
// their text comes from encoded, the cleaned form.
func humanDoctor(result contract.Result, encoded []byte, options Options) string {
	if _, ok := result.Data.(doctor.Data); !ok || result.Outcome != contract.Succeeded {
		return ""
	}
	var envelope struct {
		Data doctor.Data `json:"data"`
	}
	if json.Unmarshal(encoded, &envelope) != nil {
		return ""
	}
	data := envelope.Data
	var b strings.Builder
	line := func(f doctor.Finding, detail bool) {
		fmt.Fprintf(&b, "  %s [%s] %s\n", f.Code, f.Status, f.Message)
		if f.Path != "" {
			fmt.Fprintf(&b, "    path: %s\n", f.Path)
		}
		if detail {
			fmt.Fprintf(&b, "    next: %s\n", f.Remediation)
		}
	}
	counts := map[string]int{}
	groups := []struct {
		title  string
		status string
		sev    string
	}{
		{"failed errors", doctor.Failed, "error"}, {"failed warnings", doctor.Failed, "warning"}, {"failed information", doctor.Failed, "info"},
		{"unavailable", doctor.Unavailable, ""}, {"not authorized", doctor.NotAuthorized, ""}, {"skipped", doctor.Skipped, ""},
	}
	for _, f := range data.Findings {
		counts[f.Status]++
	}
	b.WriteString("  findings:\n")
	for _, g := range groups {
		for _, f := range data.Findings {
			if f.Status == g.status && (g.sev == "" || f.Severity == g.sev) {
				line(f, g.status == doctor.Failed)
			}
		}
	}
	for _, f := range data.Findings {
		if f.Code == "feature.lock-current" && f.Status == doctor.NotAuthorized {
			// DR-012: the local context never reads a registry; say where --online is meant.
			b.WriteString("  note: --online is meant for the operator context (aibox doctor --context operator --online); the local context reads no registry.\n")
			break
		}
	}
	fmt.Fprintf(&b, "  passed: %d\n", counts[doctor.Passed])
	fmt.Fprintf(&b, "  complete: %t\n  failed: %d, unavailable: %d, not authorized: %d, skipped: %d\n  exit: %d\n",
		data.Complete, counts[doctor.Failed], counts[doctor.Unavailable], counts[doctor.NotAuthorized], counts[doctor.Skipped], options.Exit)
	return b.String()
}
