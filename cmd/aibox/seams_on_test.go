//go:build aibox_testseams

package main

import "testing"

// TestSeamVariablesAreKnownWithTheTag: the tagged build accepts exactly the
// five seam names, and still refuses any other unknown AIBOX_TEST_ name.
func TestSeamVariablesAreKnownWithTheTag(t *testing.T) {
	h := newHarness(t)
	h.environ = append(h.environ, "AIBOX_TEST_PRODUCT_VERSION=1.0.0-fixture")
	if code := h.run("inspect", "--context", "local", "--project", h.project, "--format", "json"); code != 0 {
		t.Fatalf("exit %d: %s", code, h.stderr.String())
	}
	h = newHarness(t)
	h.environ = append(h.environ, "AIBOX_TEST_OTHER=x")
	if code := h.run("inspect", "--context", "local", "--project", h.project, "--format", "json"); code != 2 {
		t.Fatalf("exit %d", code)
	}
}
