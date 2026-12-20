//go:build !drtest

package main

import (
	"strings"
	"testing"
)

// TestDoctorSeamVariablesAreUnknownNamesInTheReleaseBuild (doctor@v3 testSeams): without the build tag drtest every
// AIBOX_TEST_ name is an unknown environment name, and doctor reports it as such.
func TestDoctorSeamVariablesAreUnknownNamesInTheReleaseBuild(t *testing.T) {
	for _, name := range []string{"AIBOX_TEST_DR_ROOT", "AIBOX_TEST_DR_NOW", "AIBOX_TEST_DR_REGISTRY_HOST", "AIBOX_TEST_DR_CA_FILE", "AIBOX_TEST_ANYTHING"} {
		h := newHarness(t)
		h.environ = append(h.environ, name+"=x")
		code := h.run("doctor", "--context", "local", "--project", h.faultProject(), "--format", "json")
		out := h.stdout.String()
		if code != 2 || !strings.Contains(out, "unknown_environment_name") {
			t.Errorf("%s: exit %d, want 2 with unknown_environment_name; %s", name, code, out)
		}
	}
}
