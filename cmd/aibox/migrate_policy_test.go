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
