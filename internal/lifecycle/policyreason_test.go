package lifecycle

import (
	"encoding/json"
	"os"
	"regexp"
	"slices"
	"testing"
)

// TestPolicyRejectedReasonsAreTheSpecifiedSet pins OI-335: every reason that
// the policy loader gives is one of authorization.policyRejectedReasons, and
// every reason of the list is given somewhere.
func TestPolicyRejectedReasonsAreTheSpecifiedSet(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operator-interface/v3/interfaces.json")
	if err != nil {
		t.Fatal(err)
	}
	var spec struct {
		Authorization struct {
			Reasons []string `json:"policyRejectedReasons"`
		} `json:"authorization"`
	}
	if err := json.Unmarshal(raw, &spec); err != nil || len(spec.Authorization.Reasons) != 10 {
		t.Fatalf("%v %v", err, spec.Authorization.Reasons)
	}
	source, err := os.ReadFile("policy.go")
	if err != nil {
		t.Fatal(err)
	}
	var used []string
	for _, m := range regexp.MustCompile(`policyError\("([a-z_]+)"`).FindAllStringSubmatch(string(source), -1) {
		if !slices.Contains(used, m[1]) {
			used = append(used, m[1])
		}
	}
	for _, reason := range used {
		if !slices.Contains(spec.Authorization.Reasons, reason) {
			t.Errorf("the reason %q is not specified", reason)
		}
	}
	for _, reason := range spec.Authorization.Reasons {
		if !slices.Contains(used, reason) {
			t.Errorf("the reason %q is never given", reason)
		}
	}
}
