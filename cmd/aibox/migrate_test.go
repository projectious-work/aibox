package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// v0Project writes the project of a case of v0-migration@v1 that the case file generates.
func v0Project(t *testing.T, h *harness, id string) string {
	t.Helper()
	raw, err := os.ReadFile("../../internal/migrate/testdata/projects.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases map[string]struct {
		Files map[string]string `json:"files"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	root := filepath.Join(filepath.Dir(h.project), "v0-"+id)
	for rel, text := range cases[id].Files {
		p := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

func (h *harness) migrationResult() (contract.Result, map[string]any) {
	h.t.Helper()
	var result contract.Result
	var generic map[string]any
	if err := json.Unmarshal(h.stdout.Bytes(), &generic); err != nil {
		h.t.Fatalf("stdout is no envelope: %q", h.stdout.String())
	}
	_ = json.Unmarshal(h.stdout.Bytes(), &result)
	return result, generic
}

func engineUp(context.Context) (string, error) { return "sha256:" + strings.Repeat("a", 64), nil }

// TestMigrateCLIFollowsTheParityCases runs the CLI side of the cases p45 to p50 of operator-interface@v5.
func TestMigrateCLIFollowsTheParityCases(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	// p45: preview of a v0 project
	if code := h.run("migrate", "preview", "--project", root, "--format", "json", "--request-id", "req-p45"); code != 0 {
		t.Fatalf("p45: exit %d\n%s\n%s", code, h.stdout.String(), h.stderr.String())
	}
	res, generic := h.migrationResult()
	if res.Operation != contract.MigratePreview || res.Outcome != contract.Succeeded || res.RequestID != "req-p45" || res.Actors.Initiator != "cli" {
		t.Fatalf("p45: %+v", res)
	}
	data := generic["data"].(map[string]any)
	planID, digest := data["planId"].(string), res.InputDigest
	if !strings.HasPrefix(digest, "sha256:") || planID != "mg-"+digest[7:27] {
		t.Fatalf("plan %s digest %s", planID, digest)
	}
	if _, err := os.Stat(filepath.Join(h.home, ".local", "state", "aibox")); err == nil {
		t.Fatal("a preview wrote state")
	}
	// p46: a project that is not a v0 project
	if code := h.run("migrate", "preview", "--project", h.project, "--format", "json"); code != 2 {
		t.Fatalf("p46: exit %d", code)
	}
	if res, _ := h.migrationResult(); res.Outcome != contract.Failed || res.Error == nil || res.Error.Code != "not_a_v0_project" {
		t.Fatalf("p46: %+v", res.Error)
	}
	// p48: a stale digest
	stale := "sha256:" + strings.Repeat("9", 64)
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", stale, "--yes", "--format", "json"); code != 2 {
		t.Fatalf("p48: exit %d\n%s", code, h.stdout.String())
	}
	if res, _ := h.migrationResult(); res.Outcome != contract.Refused || res.Error.Code != "input_changed" {
		t.Fatalf("p48: %+v", res.Error)
	}
	// without the confirmation nothing happens
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--format", "json"); code != 3 {
		t.Fatalf("apply without --yes: exit %d\n%s", code, h.stdout.String())
	}
	if _, err := os.Stat(filepath.Join(root, ".devcontainer", "install-tools.sh")); err == nil {
		t.Fatal("an apply without --yes changed the project")
	}
	// p47: apply
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json", "--request-id", "req-p47"); code != 0 {
		t.Fatalf("p47: exit %d\n%s\n%s", code, h.stdout.String(), h.stderr.String())
	}
	res, generic = h.migrationResult()
	if res.Outcome != contract.Succeeded || generic["data"].(map[string]any)["activated"] != true || len(res.ChangedResources) == 0 {
		t.Fatalf("p47: %+v", res)
	}
	// the repeat changes nothing
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json"); code != 0 {
		t.Fatalf("repeat: exit %d", code)
	}
	if res, _ := h.migrationResult(); res.Outcome != contract.NoChange {
		t.Fatalf("repeat: %s", res.Outcome)
	}
	// p50: an unknown plan
	if code := h.run("migrate", "rollback", "--project", root, "--plan-id", "mg-"+strings.Repeat("0", 20), "--digest", digest, "--yes", "--format", "json"); code != 2 {
		t.Fatalf("p50: exit %d", code)
	}
	if res, _ := h.migrationResult(); res.Outcome != contract.Failed || res.Error.Code != "plan_not_found" {
		t.Fatalf("p50: %+v", res.Error)
	}
	// p49: rollback
	if code := h.run("migrate", "rollback", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json", "--request-id", "req-p49"); code != 0 {
		t.Fatalf("p49: exit %d\n%s\n%s", code, h.stdout.String(), h.stderr.String())
	}
	if res, _ := h.migrationResult(); res.Outcome != contract.Succeeded {
		t.Fatalf("p49: %s", res.Outcome)
	}
	if _, err := os.Stat(filepath.Join(root, ".devcontainer", "install-tools.sh")); err == nil {
		t.Fatal("the rollback left a created file")
	}
	// the operation record of the apply is kept
	records, _ := filepath.Glob(filepath.Join(h.home, ".local", "state", "aibox", "operations", "*.json"))
	if len(records) < 3 {
		t.Fatalf("operation records: %v", records)
	}
}

func TestMigrateWithoutAnEngineEndsBeforeAnyEffect(t *testing.T) {
	h := newHarness(t)
	h.engine = func(context.Context) (string, error) { return "", errors.New("down") }
	root := v0Project(t, h, "c01-minimal")
	h.run("migrate", "preview", "--project", root, "--format", "json")
	res, generic := h.migrationResult()
	planID, digest := generic["data"].(map[string]any)["planId"].(string), res.InputDigest
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json"); code != 4 {
		t.Fatalf("exit %d\n%s", code, h.stdout.String())
	}
	if res, _ := h.migrationResult(); res.Outcome != contract.Failed || res.Error.Code != "dependency_missing" || res.Error.Category != "missing_dependency" {
		t.Fatalf("%+v", res.Error)
	}
	if _, err := os.Stat(filepath.Join(root, ".devcontainer", "install-tools.sh")); err == nil {
		t.Fatal("changed")
	}
	if _, err := os.Stat(filepath.Join(h.home, ".local", "state", "aibox", "migrations")); err == nil {
		t.Fatal("state created")
	}
	// the production query without a policy has no runtime to ask
	h.engine = nil
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json"); code != 4 {
		t.Fatalf("no policy: exit %d\n%s", code, h.stdout.String())
	}
}

func TestMigrateFormatsAndFlagRules(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	for _, format := range []string{"human", "yaml"} {
		if code := h.run("migrate", "preview", "--project", root, "--format", format); code != 0 {
			t.Fatalf("%s: exit %d %s", format, code, h.stderr.String())
		}
		out := h.stdout.String()
		if !strings.Contains(out, "migrate_preview") || !strings.Contains(out, "mg-") || (format == "human" && !strings.Contains(out, "digest: sha256:")) {
			t.Errorf("%s: %s", format, out)
		}
	}
	for _, argv := range [][]string{
		{"migrate", "preview", "--decisions", "relative.json"},
		{"migrate", "rollback", "--plan-id", "mg-1", "--digest", "sha256:" + strings.Repeat("1", 64), "--yes", "--decisions", "/abs/d.json"},
		{"migrate", "preview", "--yes"},
		{"migrate", "preview", "--plan-id", "mg-1"},
		{"migrate", "apply", "--plan-id", "mg-1", "--yes"},
		{"migrate", "apply", "--digest", "sha256:" + strings.Repeat("1", 64), "--yes"},
		{"migrate", "apply", "--plan-id", "mg-1", "--digest", "nope", "--yes"},
		{"migrate", "preview", "--config", "x"}, {"migrate", "preview", "--policy", "/x"}, {"migrate", "preview", "--force"},
		{"migrate", "preview", "--force", "--format", "json"}, {"migrate", "prune"}, {"migrate", "preview", "--project"},
	} {
		h2 := newHarness(t)
		code := h2.run(argv...)
		if code != 2 {
			t.Errorf("%v: exit %d", argv, code)
		}
	}
	// a usage error with --format json is an envelope, never a half result
	h3 := newHarness(t)
	if code := h3.run("migrate", "apply", "--yes", "--format", "json"); code != 2 {
		t.Fatalf("exit %d", code)
	}
}

func TestMigrateDecisionsFileIsReadFromOutsideTheProject(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	inside := filepath.Join(root, "decisions.json")
	os.WriteFile(inside, []byte(`{"schemaVersion":"aibox.migration-decisions/v1","home":{"mode":"retain"}}`), 0o600)
	if code := h.run("migrate", "preview", "--project", root, "--decisions", inside, "--format", "json"); code != 6 {
		t.Fatalf("inside: exit %d\n%s", code, h.stdout.String())
	}
	outside := filepath.Join(h.work, "decisions.json")
	os.WriteFile(outside, []byte(`{"schemaVersion":"aibox.migration-decisions/v1","home":{"mode":"retain"}}`), 0o600)
	if code := h.run("migrate", "preview", "--project", root, "--decisions", outside, "--format", "json"); code != 0 {
		t.Fatalf("outside: exit %d\n%s", code, h.stdout.String())
	}
}
