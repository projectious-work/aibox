package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

func TestCredentialDeliveryCLIAndMCPAgree(t *testing.T) {
	// CT-090, CT-092, CT-093, CT-072 (J-CT-05 at component level): the same
	// data on both adapters, no canary in any output, no side effect.
	binary := buildPreview(t)
	home, project := t.TempDir(), t.TempDir()
	marker := filepath.Join(project, "host-hook-ran")
	canary := "AIBOX-CANARY-" + strings.Repeat("7", 32)
	declaration := `{
	  "initializeCommand": "touch host-hook-ran # ` + canary + `",
	  "mounts": ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume",
	             "type=bind,source=${localEnv:EXAMPLE_CREDENTIAL_FILE},target=/run/secrets/example-credential,readonly"],
	  "containerEnv": {"EXAMPLE_FIXTURE_NOTE": "` + canary + `"}
	}`
	if err := os.MkdirAll(filepath.Join(project, ".devcontainer"), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(project, ".devcontainer", "devcontainer.json"), []byte(declaration), 0o600); err != nil {
		t.Fatal(err)
	}
	environ := []string{"HOME=" + home, "PATH=" + os.Getenv("PATH"), "EXAMPLE_API_TOKEN=" + canary, "EXAMPLE_FIXTURE_NOTE=" + canary,
		"EXAMPLE_CREDENTIAL_FILE=/nonexistent/" + canary}

	run := func(args ...string) (map[string]any, string) {
		command := exec.Command(binary, args...)
		command.Env = environ
		var stdout, stderr bytes.Buffer
		command.Stdout, command.Stderr = &stdout, &stderr
		if err := command.Run(); err != nil {
			t.Fatalf("%v: %s", err, stderr.String())
		}
		var result map[string]any
		if err := json.Unmarshal(stdout.Bytes(), &result); err != nil {
			t.Fatal(err)
		}
		validate(t, "schemas/operation-result.schema.json", stdout.Bytes())
		return result["data"].(map[string]any), stdout.String() + stderr.String()
	}
	plain, text := run("inspect", "--context", "local", "--project", project, "--format", "json", "--log-level", "debug")
	if _, found := plain["credentialDelivery"]; found || strings.Contains(text, canary) {
		t.Fatalf("view not requested: %s", text)
	}
	cliData, text := run("inspect", "--context", "local", "--project", project, "--effective-config", "--format", "json", "--log-level", "debug")
	if strings.Contains(text, canary) || strings.Contains(text, "nonexistent") || strings.Contains(text, "EXAMPLE_CREDENTIAL_FILE") {
		t.Fatalf("a credential reaches the output: %s", text)
	}
	delivery, _ := cliData["credentialDelivery"].([]any)
	if len(delivery) != 4 || delivery[0].(map[string]any)["kind"] != "host_hook" || delivery[3].(map[string]any)["kind"] != "container_env" {
		t.Fatalf("%v", cliData["credentialDelivery"])
	}

	server := exec.Command(binary, "mcp", "serve", "--context", "local", "--log-level", "debug")
	server.Env = environ
	stderr := &lockedBuffer{}
	server.Stderr = stderr
	client := mcp.NewClient(&mcp.Implementation{Name: "aibox-v1-07-test", Version: "1"}, nil)
	session, err := client.Connect(t.Context(), &mcp.CommandTransport{Command: server}, nil)
	if err != nil {
		t.Fatal(err)
	}
	response, err := session.CallTool(t.Context(), &mcp.CallToolParams{Name: "inspect_workspace",
		Arguments: map[string]any{"requestId": "ct-1", "projectRoot": project, "effectiveConfig": true}})
	if err != nil || response.IsError {
		t.Fatalf("%v %+v", err, response)
	}
	encoded, _ := json.Marshal(response.StructuredContent)
	validate(t, "schemas/operation-result.schema.json", encoded)
	_ = session.Close()
	var mcpResult map[string]any
	_ = json.Unmarshal(encoded, &mcpResult)
	mcpData := mcpResult["data"].(map[string]any)
	if jsonText(mcpData["credentialDelivery"]) != jsonText(cliData["credentialDelivery"]) {
		t.Fatalf("cli %v mcp %v", cliData["credentialDelivery"], mcpData["credentialDelivery"])
	}
	if strings.Contains(string(encoded)+stderr.String(), canary) {
		t.Fatal("a canary reaches the MCP output")
	}
	if _, err := os.Stat(marker); err == nil {
		t.Fatal("the host hook ran")
	}
}
