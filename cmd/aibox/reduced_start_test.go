package main

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// TestMCPServeStartsReducedWithARejectedUserSettingsFile is J-OI-38 (OI-346): the three contexts start, emit one
// settings.rejected event, serve the resources, the knowledge tools and doctor, refuse every other tool and authorize
// nothing, even with a matching grant.
func TestMCPServeStartsReducedWithARejectedUserSettingsFile(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	if code := h.run("migrate", "preview", "--project", root, "--format", "json"); code != 0 {
		t.Fatalf("preview: %s", h.stdout.String())
	}
	cli := h.envelope()
	planID, digest := cli["data"].(map[string]any)["planId"].(string), cli["inputDigest"].(string)
	policy := migrationPolicyFile(t, h, []string{root, h.project}, append([]string{"check_environment"}, migrationOps...),
		[3]string{"migrate_apply", root, digest})
	h.userSettings(`{"schemaVersion":"1","nope":{}}`)
	for _, contextName := range []string{"knowledge", "local", "operator"} {
		args := []string{"--context", contextName}
		if contextName == "operator" {
			args = append(args, "--policy", policy)
		}
		h.mcp(func(client *mcp.ClientSession) {
			if got := callTool(t, client, "get_guide", map[string]any{"topic": "doctor"}); got["outcome"] != "succeeded" {
				t.Errorf("%s get_guide: %v", contextName, got)
			}
			if _, err := client.ReadResource(context.Background(), &mcp.ReadResourceParams{URI: "aibox://guides/v1/index"}); err != nil {
				t.Errorf("%s: %v", contextName, err)
			}
			var doctorArgs map[string]any
			doctorTool := ""
			switch contextName {
			case "local":
				doctorTool, doctorArgs = "check_workspace", map[string]any{"requestId": "r-doctor", "projectRoot": h.project}
				got := callTool(t, client, "inspect_workspace", map[string]any{"requestId": "r1", "projectRoot": h.project})
				if got["operation"] != "invalid_request" || errorCodeOf(got) != "invalid_input" || got["outcome"] != "failed" {
					t.Errorf("inspect_workspace: %v", got)
				}
			case "operator":
				doctorTool, doctorArgs = "check_environment", map[string]any{"requestId": "r-doctor", "projectRoot": h.project, "runtimeContext": "fake"}
				if got := callTool(t, client, "migrate_preview", map[string]any{"requestId": "r3", "projectRoot": root}); got["operation"] != "invalid_request" || errorCodeOf(got) != "invalid_input" {
					t.Errorf("migrate_preview is served in the reduced start: %v", got)
				}
				got := callTool(t, client, "migrate_apply", map[string]any{"requestId": "r2", "projectRoot": root, "planId": planID, "expectedInputDigest": digest})
				message := got["error"].(map[string]any)["message"].(string)
				if got["operation"] != "invalid_request" || errorCodeOf(got) != "invalid_input" || !strings.Contains(message, "user") || !strings.Contains(message, "unknown_key") {
					t.Errorf("migrate_apply: %v", got)
				}
			}
			if doctorTool != "" {
				res, err := client.CallTool(context.Background(), &mcp.CallToolParams{Name: doctorTool, Arguments: doctorArgs})
				if err != nil {
					t.Fatalf("%s: %v", doctorTool, err)
				}
				text := res.Content[0].(*mcp.TextContent).Text
				if !strings.Contains(text, "settings.resolve") || !strings.Contains(text, "unknown_key") {
					t.Errorf("%s does not report the rejection: %s", doctorTool, text)
				}
			}
		}, args...)
		if n := strings.Count(h.stderr.String(), `"settings.rejected"`); n != 1 {
			t.Errorf("%s: %d settings.rejected events\n%s", contextName, n, h.stderr.String())
		}
	}
	if _, err := os.Stat(filepath.Join(root, ".devcontainer", "install-tools.sh")); err == nil {
		t.Error("the project changed in the reduced start")
	}
	if _, err := h.record("r2"); err == nil {
		t.Error("the reduced start wrote a record")
	}
	// these still fail the start (CFG-054, the selection of files, the command line)
	for name, c := range map[string]struct {
		settings string
		args     []string
	}{
		"plain":           {`{"schemaVersion":"1","logging":{"format":"plain"}}`, nil},
		"plain behind":    {`{"schemaVersion":"1","nope":{},"logging":{"format":"plain"}}`, nil},
		"missing file":    {`{"schemaVersion":"1","nope":{}}`, []string{"--settings-file", "/does/not/exist.json"}},
		"relative env":    {`{"schemaVersion":"1","nope":{}}`, []string{"--env-file", "missing.env"}},
		"rejected flag":   {`{"schemaVersion":"1","nope":{}}`, []string{"--log-format", "plain"}},
		"rejected system": {`{"schemaVersion":"1","nope":{}}`, []string{"--log-file", "/outside/x.log"}},
	} {
		h.userSettings(c.settings)
		if code := h.run(append([]string{"mcp", "serve"}, c.args...)...); code != 2 || h.stdout.Len() != 0 {
			t.Errorf("%s: exit %d stdout %q", name, code, h.stdout.String())
		}
	}
}
