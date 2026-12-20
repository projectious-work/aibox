package output

import (
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
)

// TestHumanDoctorSaysWhereOnlineIsMeant: doctor@v3 DR-012 asks the human projection of a local run that reports
// feature.lock-current as not authorized to say that --online is meant for the operator context.
func TestHumanDoctorSaysWhereOnlineIsMeant(t *testing.T) {
	result := func(findings ...doctor.Finding) contract.Result {
		return contract.Result{Outcome: contract.Succeeded, Data: doctor.Data{Findings: findings}}
	}
	denied := doctor.Finding{Code: "feature.lock-current", Status: doctor.NotAuthorized, Message: "[network_not_allowed] The context does not allow network reads."}
	got := humanDoctor(result(denied), Options{Exit: 0})
	if !strings.Contains(got, "--online is meant for the operator context") {
		t.Fatalf("no note about --online in:\n%s", got)
	}
	other := doctor.Finding{Code: "project.definition", Status: doctor.Passed, Message: "[ok] The check found no problem."}
	if strings.Contains(humanDoctor(result(other), Options{}), "--online") {
		t.Fatal("the note appears without a not authorized lock-current finding")
	}
}

// m34: the human projection prints the failed errors before the failed warnings, before the failed information
// and before every other status, whatever the order of the registry.
func TestHumanDoctorPrintsErrorsBeforeWarnings(t *testing.T) {
	f := func(code, status, severity string) doctor.Finding {
		return doctor.Finding{Code: code, Status: status, Severity: severity, Message: "[x] m", Remediation: "r"}
	}
	data := doctor.Data{Complete: false, Findings: []doctor.Finding{
		f("a.skipped", doctor.Skipped, "info"), f("b.info", doctor.Failed, "info"), f("c.warning", doctor.Failed, "warning"),
		f("d.unavailable", doctor.Unavailable, "warning"), f("e.error", doctor.Failed, "error"), f("g.passed", doctor.Passed, "error")}}
	got := humanDoctor(contract.Result{Outcome: contract.Succeeded, Data: data}, Options{})
	last := -1
	for _, code := range []string{"e.error", "c.warning", "b.info", "d.unavailable", "a.skipped"} {
		at := strings.Index(got, code)
		if at < 0 || at < last {
			t.Fatalf("%s is out of order (%d after %d):\n%s", code, at, last, got)
		}
		last = at
	}
	if strings.Contains(got, "g.passed") || !strings.Contains(got, "passed: 1") {
		t.Fatalf("a passed finding is only counted:\n%s", got)
	}
}
