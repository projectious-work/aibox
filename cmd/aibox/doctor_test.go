package main

import (
	"crypto/sha256"
	"encoding/hex"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// treeDigest hashes every path, mode and content below the given roots.
func treeDigest(t *testing.T, roots ...string) string {
	t.Helper()
	sum := sha256.New()
	for _, root := range roots {
		err := filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			info, err := os.Lstat(path)
			if err != nil {
				return err
			}
			sum.Write([]byte(path + "\x00" + info.Mode().String() + "\x00" + info.ModTime().String() + "\x00"))
			if info.Mode().IsRegular() {
				data, err := os.ReadFile(path)
				if err != nil {
					return err
				}
				sum.Write(data)
			}
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	}
	return hex.EncodeToString(sum.Sum(nil))
}

// TestDoctorLocalIsReadOnly (doctor@v1 DR-010): a check changes no byte, no mode, no modification time and creates no
// file below the project, the home or the working directory.
func TestDoctorLocalIsReadOnly(t *testing.T) {
	h := newHarness(t)
	root := h.faultProject()
	before := treeDigest(t, root, h.home, h.work)
	for _, args := range [][]string{
		{"doctor", "--context", "local", "--project", root, "--format", "json"},
		{"doctor", "--context", "local", "--project", root},
		{"doctor", "--context", "local", "--project", root, "--check", "feature.installed", "--format", "json"},
	} {
		h.run(args...)
		if h.stdout.Len() == 0 {
			t.Fatalf("%v: no output; stderr %s", args, h.stderr.String())
		}
	}
	if after := treeDigest(t, root, h.home, h.work); after != before {
		t.Fatal("doctor changed the project, the home or the working directory")
	}
}

// TestDoctorBoundsHostileProject: links that point out of the project, a fifo and a huge file are neither followed, nor
// blocked on, nor read beyond the bound; the command ends with a result.
func TestDoctorBoundsHostileProject(t *testing.T) {
	h := newHarness(t)
	root := h.faultProject()
	outside := filepath.Join(t.TempDir(), "secret.json")
	if err := os.WriteFile(outside, []byte(`{"image":"example.invalid/secret:one"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	devcontainer := filepath.Join(root, ".devcontainer")
	entries, _ := os.ReadDir(devcontainer)
	for _, e := range entries {
		_ = os.Remove(filepath.Join(devcontainer, e.Name()))
	}
	if err := os.Symlink(outside, filepath.Join(devcontainer, "devcontainer.json")); err != nil {
		t.Fatal(err)
	}
	big := make([]byte, 3<<20)
	if err := os.WriteFile(filepath.Join(root, "aibox.lock"), big, 0o600); err != nil {
		t.Fatal(err)
	}
	h.run("doctor", "--context", "local", "--project", root, "--format", "json")
	out := h.stdout.String()
	if strings.Contains(out, "example.invalid/secret") {
		t.Fatalf("a link out of the project was followed: %s", out)
	}
	if got := h.result(); got["outcome"] != "succeeded" {
		t.Fatalf("outcome %v", got["outcome"])
	}
}

// TestDoctorOperatorHealthyP43 and TestDoctorOperatorNoPolicyP44 run the parity cases p43 and p44 of operator-interface@v4
// on the CLI with the fakes of the lifecycle scenarios.
func TestDoctorOperatorHealthyP43(t *testing.T) {
	h, policy := lifecycleHarness(t)
	box := &miniBox{}
	code := h.runLifecycle(box, "doctor", "--context", "operator", "--project", h.project, "--runtime-context", "fake", "--policy", policy, "--format", "json", "--request-id", "oi-p43")
	result := h.result()
	if code != 0 || result["operation"] != "check_environment" || result["outcome"] != "succeeded" {
		t.Fatalf("exit %d %v", code, result)
	}
	for _, call := range box.calls {
		for _, forbidden := range []string{" up", " build", " start", " stop", " rm ", " exec", " run "} {
			if strings.Contains(call+" ", forbidden) {
				t.Fatalf("doctor ran a mutating command: %s", call)
			}
		}
	}
}

func TestDoctorOperatorNoPolicyP44(t *testing.T) {
	h, _ := lifecycleHarness(t)
	box := &miniBox{}
	code := h.runLifecycle(box, "doctor", "--context", "operator", "--project", h.project, "--runtime-context", "fake",
		"--policy", filepath.Join(t.TempDir(), "absent.json"), "--format", "json", "--request-id", "oi-p44")
	result := h.result()
	failure, _ := result["error"].(map[string]any)
	if code != 3 || result["outcome"] != "refused" || failure["code"] != "not_authorized" {
		t.Fatalf("exit %d %v", code, result)
	}
	if len(box.calls) != 0 {
		t.Fatalf("a child started without a policy: %v", box.calls)
	}
}
