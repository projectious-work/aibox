package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func buildRelease(t *testing.T, args ...string) string {
	t.Helper()
	out := filepath.Join(t.TempDir(), "aibox-review")
	cmd := exec.Command("go", append([]string{"build", "-trimpath", "-o", out}, append(args, ".")...)...)
	if o, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("go build: %v\n%s", err, o)
	}
	return out
}

// RV-123 and RV-043: the release binary holds no test seam, reads no AIBOX_TEST_RV_ variable and refuses the launch of
// gh-dash without a terminal even where the answer file of the test build is named.
func TestReleaseBinaryHasNoSeamAndRefusesTheLaunch(t *testing.T) {
	bin := buildRelease(t)
	data, err := os.ReadFile(bin)
	if err != nil {
		t.Fatal(err)
	}
	for _, s := range []string{"AIBOX_TEST_RV_", "rvtest"} {
		if bytes.Contains(data, []byte(s)) {
			t.Errorf("the release binary holds %q", s)
		}
	}
	home := t.TempDir()
	answer := filepath.Join(home, "answer")
	_ = os.WriteFile(answer, []byte("yes\n"), 0o644)
	cmd := exec.Command(bin, "dash")
	cmd.Env = []string{"HOME=" + home, "GH_TOKEN=x", "AIBOX_TEST_RV_ANSWER_FILE=" + answer, "AIBOX_TEST_RV_ROOT=" + home, "PATH=/usr/bin:/bin"}
	cmd.Stdin = strings.NewReader("yes\n")
	out, err := cmd.CombinedOutput()
	ee, ok := err.(*exec.ExitError)
	if !ok || (ee.ExitCode() != 3 && ee.ExitCode() != 4) {
		t.Fatalf("exit: %v\n%s", err, out)
	}
	if strings.Contains(string(out), "Type \"yes\"") {
		t.Errorf("the prompt was shown: %s", out)
	}
}

// The Feature binary of the tag has the seams.
func TestTestBuildHasTheSeams(t *testing.T) {
	bin := buildRelease(t, "-tags", "rvtest")
	data, _ := os.ReadFile(bin)
	if !bytes.Contains(data, []byte("AIBOX_TEST_RV_ANSWER_FILE")) {
		t.Error("the test build lacks the answer file seam")
	}
}
