//go:build !mgtest

package main

import "testing"

// TestMigrationSeamVariablesAreUnknownNamesWithoutTheTag: the shipped build refuses every AIBOX_TEST_ variable of the
// migration like any unknown AIBOX_ name (MG-141).
func TestMigrationSeamVariablesAreUnknownNamesWithoutTheTag(t *testing.T) {
	for _, name := range []string{"AIBOX_TEST_STATE_ROOT", "AIBOX_TEST_CLOCK", "AIBOX_TEST_CRASH_AFTER", "AIBOX_TEST_TORN", "AIBOX_TEST_IO_ERROR",
		"AIBOX_TEST_ENDPOINT", "AIBOX_TEST_CREATE", "AIBOX_TEST_FREE_BYTES", "AIBOX_TEST_LOCK_HELD", "AIBOX_TEST_KINDS", "AIBOX_TEST_OWNERS",
		"AIBOX_TEST_SIZES", "AIBOX_TEST_UNREADABLE"} {
		h := newHarness(t)
		h.environ = append(h.environ, name+"=x")
		if code := h.run("migrate", "preview", "--project", h.project, "--format", "json"); code != 2 {
			t.Errorf("%s: exit %d, want 2 (unknown environment name); stderr %s", name, code, h.stderr.String())
		}
	}
}
