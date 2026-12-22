package main

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// LC-080: a policy that lies inside the project authorizes no migration.
func TestAPolicyInsideTheProjectAuthorizesNoMigration(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	if code := h.run("migrate", "preview", "--project", root, "--format", "json"); code != 0 {
		t.Fatalf("preview: %s", h.stdout.String())
	}
	cli := h.envelope()
	planID, digest := cli["data"].(map[string]any)["planId"].(string), cli["inputDigest"].(string)
	outside := migrationPolicyFile(t, h, []string{root}, migrationOps, [3]string{"migrate_apply", root, digest})
	raw, err := os.ReadFile(outside)
	if err != nil {
		t.Fatal(err)
	}
	inside := filepath.Join(root, "policy.json")
	h.write(inside, string(raw))
	before := names(t, root)
	h.mcp(func(client *mcp.ClientSession) {
		got := callTool(t, client, "migrate_apply", map[string]any{"requestId": "r1", "projectRoot": root, "planId": planID, "expectedInputDigest": digest})
		if got["outcome"] != "refused" || errorCodeOf(got) != "not_authorized" {
			t.Errorf("migrate_apply: %v", got)
		}
	}, "--context", "operator", "--policy", inside)
	if after := names(t, root); after != before {
		t.Errorf("the project changed:\n%s", after)
	}
}

// Minor 8: the CLI takes no runtime from a policy that lies inside the project, as `up` does.
func TestTheCLIRefusesAPolicyInsideTheProject(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	if code := h.run("migrate", "preview", "--project", root, "--format", "json"); code != 0 {
		t.Fatalf("preview: %s", h.stdout.String())
	}
	cli := h.envelope()
	planID, digest := cli["data"].(map[string]any)["planId"].(string), cli["inputDigest"].(string)
	raw, err := os.ReadFile(migrationPolicyFile(t, h, []string{root}, migrationOps))
	if err != nil {
		t.Fatal(err)
	}
	h.write(filepath.Join(root, "cfg", "aibox", "operator-policy.json"), string(raw))
	h.environ = append(h.environ, "XDG_CONFIG_HOME="+filepath.Join(root, "cfg"))
	before := names(t, root)
	for _, command := range []string{"apply", "rollback"} {
		h.run("migrate", command, "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json", "--log-level", "off")
		if got := h.envelope(); got["outcome"] != "refused" || errorCodeOf(got) != "not_authorized" {
			t.Errorf("%s: %v", command, got)
		}
	}
	if after := names(t, root); after != before {
		t.Errorf("the project changed:\n%s", after)
	}
}

// Minor 6: a state directory that cannot be written is an input/output error, a code of the migration (MG-111).
func TestAnUnusableStateDirectoryIsAnIOError(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	if code := h.run("migrate", "preview", "--project", root, "--format", "json"); code != 0 {
		t.Fatalf("preview: %s", h.stdout.String())
	}
	cli := h.envelope()
	planID, digest := cli["data"].(map[string]any)["planId"].(string), cli["inputDigest"].(string)
	file := filepath.Join(h.home, "state-is-a-file")
	h.write(file, "x")
	h.environ = append(h.environ, "XDG_STATE_HOME="+file)
	code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json", "--log-level", "off")
	if got := h.envelope(); code != 5 || got["outcome"] != "failed" || errorCodeOf(got) != "io_error" {
		t.Errorf("exit %d %v", code, got)
	}
}
