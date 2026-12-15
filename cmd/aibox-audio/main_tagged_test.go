//go:build audiotest

package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// AU-064, AU-070: the test build reads files under --test-root (flag or
// variable); a container marker under the root refuses the host check.
func TestSeamsReadTheRoot(t *testing.T) {
	root := t.TempDir()
	os.WriteFile(filepath.Join(root, ".dockerenv"), nil, 0o644)
	for name, run := range map[string]func() (int, string, string){
		"flag": func() (int, string, string) {
			return runCLI(t, []string{"PATH=/nonexistent"}, "host", "check", "--test-root", root, "--format", "json")
		},
		"variable": func() (int, string, string) {
			return runCLI(t, []string{"PATH=/nonexistent", "AIBOX_AUDIO_TEST_ROOT=" + root}, "host", "check", "--format", "json")
		},
	} {
		code, out, _ := run()
		if code != 3 || !strings.Contains(out, `"class": "host_scope_refused"`) || strings.Contains(out, `"status": "pass"`) {
			t.Errorf("%s: %d %s", name, code, out)
		}
	}
	if code, _, _ := runCLI(t, nil, "host", "check", "--test-platform", "windows"); code != 2 {
		t.Errorf("platform: %d", code)
	}
	if code, _, _ := runCLI(t, nil, "host", "check", "--test-root"); code != 2 {
		t.Errorf("missing value: %d", code)
	}
}
