package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/review/gitx"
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

// RV-127: SIGTERM while a large index is copied ends aibox-review within 2 s with 143 and removes the copy.
func TestSignalDuringIndexCopy(t *testing.T) {
	bin := buildRelease(t)
	root := t.TempDir()
	if o, err := exec.Command("git", "init", "-q", root).CombinedOutput(); err != nil {
		t.Skipf("git init: %v\n%s", err, o)
	}
	index := filepath.Join(root, ".git", "index")
	if err := os.WriteFile(index, []byte("DIRC"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Truncate(index, gitx.IndexBound); err != nil { // sparse
		t.Fatal(err)
	}
	copies := func() map[string]bool {
		found, _ := filepath.Glob("/tmp/aibox-review-index-*")
		all := map[string]bool{}
		for _, f := range found {
			all[f] = true
		}
		return all
	}
	before := copies()
	cmd := exec.Command(bin, "diff")
	cmd.Dir, cmd.Env = root, []string{"HOME=" + t.TempDir(), "PATH=/usr/bin:/bin"}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() { _ = cmd.Wait(); close(done) }()
	dir := ""
	for deadline := time.Now().Add(20 * time.Second); dir == "" && time.Now().Before(deadline); time.Sleep(time.Millisecond) {
		for d := range copies() {
			if fi, err := os.Stat(filepath.Join(d, "index")); !before[d] && err == nil && fi.Size() > 1<<20 {
				dir = d
			}
		}
		select {
		case <-done:
			t.Fatalf("aibox-review ended before the copy was seen: %v", cmd.ProcessState)
		default:
		}
	}
	if dir == "" {
		_ = cmd.Process.Kill()
		t.Fatal("no copy was seen")
	}
	_ = cmd.Process.Signal(syscall.SIGTERM)
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		_ = cmd.Process.Kill()
		t.Fatal("aibox-review did not end within 2 s of SIGTERM")
	}
	if code := cmd.ProcessState.ExitCode(); code != 128+int(syscall.SIGTERM) {
		t.Errorf("exit %d, want 143", code)
	}
	if _, err := os.Stat(dir); err == nil {
		t.Errorf("the copy was left behind: %s", dir)
	}
}
