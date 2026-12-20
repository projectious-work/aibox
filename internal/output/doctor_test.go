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
