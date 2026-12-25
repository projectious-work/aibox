package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/google/jsonschema-go/jsonschema"
	"github.com/pelletier/go-toml/v2"
)

const ainfraContract = "../../docs/specs/target-handover/v1/fixtures/ainfra"

func targetHarness(t *testing.T) (*harness, string) {
	t.Helper()
	root, err := filepath.Abs(ainfraContract)
	if err != nil {
		t.Fatal(err)
	}
	h := newHarness(t)
	h.now = func() time.Time { return time.Date(2026, 12, 24, 21, 0, 0, 0, time.UTC) }
	return h, root
}

// trusted copies a policy, because a checkout may be writable by the group.
func (h *harness) trusted(root, name string) string {
	contents, err := os.ReadFile(filepath.Join(root, "fixtures/policies", name+".yaml"))
	if err != nil {
		h.t.Fatal(err)
	}
	path := filepath.Join(h.work, name+".yaml")
	h.write(path, string(contents))
	return path
}

// J-TH-01: every case of ainfra through the command, without ainfra.
func TestTargetVerifyGivesTheDecisionOfEveryCase(t *testing.T) {
	h, root := targetHarness(t)
	raw, err := os.ReadFile(filepath.Join(root, "interfaces.toml"))
	if err != nil {
		t.Fatal(err)
	}
	var catalog struct {
		Case []struct {
			Handover, Policy, Expect string
			Signers                  []string
		}
	}
	if err := toml.Unmarshal(raw, &catalog); err != nil || len(catalog.Case) != 16 {
		t.Fatalf("%d cases, %v", len(catalog.Case), err)
	}
	type refusal struct {
		code, outcome string
		exit          int
	}
	refusals := map[string]refusal{"AINFRA-E7011": {"handover_untrusted", "refused", 3}, "AINFRA-E7012": {"handover_stale", "refused", 3},
		"AINFRA-E7013": {"handover_deployment_not_allowed", "refused", 3}, "AINFRA-E7014": {"handover_capability_missing", "refused", 4}}
	for _, c := range catalog.Case {
		directory := filepath.Join(root, "fixtures/handover", c.Handover)
		if c.Handover == "examples" {
			directory = filepath.Join(root, "examples/handover")
		}
		exit := h.run("target", "verify", directory, "--target-policy", h.trusted(root, c.Policy), "--project", h.project, "--request-id", "aibox-1", "--format", "json")
		var got struct {
			Operation, RequestID, Outcome, InputDigest string
			Target                                     struct{ WorkspaceRoot string }
			Warnings                                   []string
			Data                                       *struct {
				Trust          string
				Signers        []string
				Infrastructure struct{ RunID, URI, Deployment, CompletedAt, ResultDigest string }
				Targets        map[string]any
			}
			Error struct{ Code string }
		}
		if err := json.Unmarshal(h.stdout.Bytes(), &got); err != nil {
			t.Fatalf("%v: %s %s", err, h.stdout.String(), h.stderr.String())
		}
		if got.Operation != "verify_target" || got.RequestID != "aibox-1" || got.Target.WorkspaceRoot == "" || got.InputDigest == "" {
			t.Errorf("%s/%s: %s", c.Handover, c.Policy, h.stdout.String())
		}
		validateTargetResult(t, h.stdout.Bytes())
		if want, refused := refusals[c.Expect]; refused {
			if !strings.Contains(h.stderr.String(), "operation.refused") || !strings.Contains(h.stderr.String(), want.code) {
				t.Errorf("%s/%s: no event of the refusal: %s", c.Handover, c.Policy, h.stderr.String())
			}
			if (refusal{got.Error.Code, got.Outcome, exit}) != want || got.Data != nil {
				t.Errorf("%s/%s: exit %d, %s", c.Handover, c.Policy, exit, h.stdout.String())
			}
			continue
		}
		if exit != 0 || got.Data == nil || got.Data.Trust != c.Expect || len(got.Data.Targets) != 2 ||
			got.Data.Infrastructure.RunID == got.RequestID || !strings.HasSuffix(got.Data.Infrastructure.URI, got.Data.Infrastructure.RunID) ||
			slices.ContainsFunc(got.Warnings, func(w string) bool { return strings.Contains(w, "unsigned") }) != (c.Expect == "unsigned") {
			t.Errorf("%s/%s: exit %d, %s", c.Handover, c.Policy, exit, h.stdout.String())
			continue
		}
		// The facts are exactly those of the producer (TH-004).
		contents, err := os.ReadFile(filepath.Join(directory, "target.json"))
		if err != nil {
			t.Fatal(err)
		}
		var described struct {
			URI        string
			Deployment struct{ Name string }
			Run        struct{ ID, CompletedAt string }
			Result     struct{ Digest string }
			Targets    map[string]any
		}
		if err := json.Unmarshal(contents, &described); err != nil {
			t.Fatal(err)
		}
		if i := got.Data.Infrastructure; i.URI != described.URI || i.Deployment != described.Deployment.Name || i.RunID != described.Run.ID ||
			i.CompletedAt != described.Run.CompletedAt || i.ResultDigest != described.Result.Digest ||
			!reflect.DeepEqual(got.Data.Targets, described.Targets) || !slices.Equal(got.Data.Signers, c.Signers) {
			t.Errorf("%s/%s: not the facts of the handover: %s", c.Handover, c.Policy, h.stdout.String())
		}
	}
}

func validateTargetResult(t *testing.T, result []byte) {
	t.Helper()
	raw, err := os.ReadFile("../../docs/specs/target-handover/v1/schemas/verify-target-result.schema.json")
	if err != nil {
		t.Fatal(err)
	}
	var schema jsonschema.Schema
	if err := json.Unmarshal(raw, &schema); err != nil {
		t.Fatal(err)
	}
	resolved, err := schema.Resolve(nil)
	if err != nil {
		t.Fatal(err)
	}
	var value any
	if err := json.Unmarshal(result, &value); err != nil {
		t.Fatal(err)
	}
	if err := resolved.Validate(value); err != nil {
		t.Errorf("%v: %s", err, result)
	}
}

// J-TH-04: the input digest is what sha256sum gives, and nothing is written.
func TestTargetVerifyChangesNothingAndBindsItsInput(t *testing.T) {
	h, root := targetHarness(t)
	directory, policy := filepath.Join(h.work, "handover"), h.trusted(root, "signed")
	if err := os.CopyFS(directory, os.DirFS(filepath.Join(root, "examples/handover"))); err != nil {
		t.Fatal(err)
	}
	var lines strings.Builder
	for _, file := range [][2]string{{filepath.Join(directory, "result.json"), "result.json"}, {filepath.Join(directory, "target.json"), "target.json"},
		{filepath.Join(directory, "provenance.json"), "provenance.json"}, {filepath.Join(directory, "provenance.dsse.json"), "provenance.dsse.json"}, {policy, "policy"}} {
		contents, err := os.ReadFile(file[0])
		if err != nil {
			t.Fatal(err)
		}
		fmt.Fprintf(&lines, "%x  %s\n", sha256.Sum256(contents), file[1])
	}
	tree := func() string {
		var all strings.Builder
		_ = filepath.WalkDir(filepath.Dir(h.work), func(path string, entry os.DirEntry, _ error) error {
			info, err := entry.Info()
			if err != nil {
				t.Fatal(err)
			}
			fmt.Fprintln(&all, path, info.Mode(), info.Size(), info.ModTime())
			return nil
		})
		return all.String()
	}
	before := tree()
	if exit := h.run("target", "verify", "handover", "--target-policy", policy, "--project", h.project, "--format", "json"); exit != 0 {
		t.Fatalf("exit %d, %s", exit, h.stdout.String())
	}
	if want := fmt.Sprintf(`"inputDigest":"sha256:%x"`, sha256.Sum256([]byte(lines.String()))); !strings.Contains(h.stdout.String(), want) {
		t.Errorf("no %s in %s", want, h.stdout.String())
	}
	if after := tree(); after != before {
		t.Errorf("files changed:\n%s\n%s", before, after)
	}
}

func TestTargetVerifyGrammar(t *testing.T) {
	h, root := targetHarness(t)
	directory, policy := filepath.Join(root, "examples/handover"), h.trusted(root, "signed")
	for _, args := range [][]string{
		{"target"}, {"target", "use"}, {"target", "verify"}, {"target", "verify", directory}, {"target", "verify", "--target-policy", policy},
		{"target", "verify", directory, directory, "--target-policy", policy}, {"target", "verify", directory, "--policy", policy},
		{"target", "verify", directory, "--target-policy", policy, "--target-policy", policy}, {"status", "--target-policy", policy},
	} {
		if exit := h.run(args...); exit != 2 || !strings.Contains(h.stderr.String(), "usage_error") {
			t.Errorf("%v: exit %d, %s", args, exit, h.stderr.String())
		}
	}
	for _, args := range [][]string{{"target", "verify", "--help"}, {"help", "target", "verify"}, {"help", "target"}} {
		if exit := h.run(args...); exit != 0 || !strings.Contains(h.stdout.String(), "aibox target verify DIRECTORY") || !strings.Contains(h.stdout.String(), "does not prove") {
			t.Errorf("%v: exit %d, %s", args, exit, h.stdout.String())
		}
	}
	if exit := h.run("target", "verify", "--target-policy", "signed.yaml", "--", directory); exit != 0 || !strings.Contains(h.stdout.String(), "does not prove") ||
		!strings.Contains(h.stdout.String(), "target cluster: kubernetes") || !strings.Contains(h.stdout.String(), "deployer@") {
		t.Errorf("human: exit %d, %s%s", exit, h.stdout.String(), h.stderr.String())
	}
	if exit := h.run("target", "verify", "none", "--target-policy", policy, "--format", "json"); exit != 2 || !strings.Contains(h.stdout.String(), `"outcome":"failed"`) {
		t.Errorf("no directory: exit %d, %s", exit, h.stdout.String())
	}
	validateTargetResult(t, h.stdout.Bytes())
}
