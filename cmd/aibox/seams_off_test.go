//go:build !aibox_testseams

package main

import "testing"

// TestSeamVariablesAreUnknownNamesWithoutTheTag: the shipped build refuses the
// names of the acceptance test seams like any unknown AIBOX_ name.
func TestSeamVariablesAreUnknownNamesWithoutTheTag(t *testing.T) {
	for _, name := range []string{"AIBOX_TEST_KNOWLEDGE_STORE", "AIBOX_TEST_PRODUCT_VERSION", "AIBOX_TEST_REGISTRY_COLLISION",
		"AIBOX_TEST_FILE_ACCESS_LOG", "AIBOX_TEST_SOCKET_LOG"} {
		h := newHarness(t)
		h.environ = append(h.environ, name+"=x")
		if code := h.run("inspect", "--context", "local", "--project", h.project, "--format", "json"); code != 2 {
			t.Errorf("%s: exit %d, want 2 (unknown environment name); stderr %s", name, code, h.stderr.String())
		}
	}
}
