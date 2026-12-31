package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/contract"
)

// buildPreview exercises the actual executable, not only command helpers.
func buildPreview(t *testing.T) string {
	t.Helper()
	binary := filepath.Join(t.TempDir(), "aibox")
	build := exec.Command("go", "build", "-o", binary, ".")
	build.Env = append(os.Environ(), "CGO_ENABLED=0")
	if output, err := build.CombinedOutput(); err != nil {
		t.Fatalf("build preview: %v\n%s", err, output)
	}
	return binary
}

// cleanCommand runs the binary with only HOME and PATH, as the journeys do,
// so that the developer's own settings and AIBOX_* variables stay out.
func cleanCommand(t *testing.T, binary string, args ...string) *exec.Cmd {
	t.Helper()
	command := exec.Command(binary, args...)
	command.Env = []string{"HOME=" + t.TempDir(), "PATH=" + os.Getenv("PATH")}
	return command
}

func TestPreviewBinaryInspection(t *testing.T) {
	binary := buildPreview(t)
	for _, args := range [][]string{{"--version"}, {"--help"}} {
		if output, err := cleanCommand(t, binary, args...).CombinedOutput(); err != nil || len(output) == 0 {
			t.Fatalf("%v: %v %s", args, err, output)
		}
	}
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, ".devcontainer"), 0700); err != nil {
		t.Fatal(err)
	}
	config := filepath.Join(root, ".devcontainer", "devcontainer.json")
	if err := os.WriteFile(config, []byte(`{"image":"example.invalid/base:one"}`), 0600); err != nil {
		t.Fatal(err)
	}
	command := cleanCommand(t, binary, "inspect", "--context", "local", "--project", root, "--format", "json", "--log-level", "off")
	var stdout, stderr bytes.Buffer
	command.Stdout, command.Stderr = &stdout, &stderr
	if err := command.Run(); err != nil || stderr.Len() != 0 {
		t.Fatalf("inspect failed: %v stderr=%q", err, stderr.String())
	}
	var result contract.Result
	if err := json.Unmarshal(stdout.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if err := result.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	if result.Operation != contract.InspectWorkspace || result.Target.WorkspaceRoot != root || result.InputDigest == "" {
		t.Fatalf("unexpected inspect result: %s", stdout.String())
	}
	// Commands outside the lifecycle and inspection set stay unavailable;
	// the lifecycle commands are not (environment-lifecycle@v2).
	output, err := cleanCommand(t, binary, "migrate").CombinedOutput()
	if exit, ok := err.(*exec.ExitError); !ok || exit.ExitCode() != 2 || !strings.Contains(string(output), "usage_error") {
		t.Fatalf("migrate without a subcommand: %v %s", err, output)
	}
	output, err = cleanCommand(t, binary, "prune").CombinedOutput()
	if err == nil || !strings.Contains(string(output), "not available") {
		t.Fatalf("prune unexpectedly available: %v %s", err, output)
	}
	output, err = cleanCommand(t, binary, "build").CombinedOutput()
	if exit, ok := err.(*exec.ExitError); !ok || exit.ExitCode() != 3 || !strings.Contains(string(output), "not_authorized") {
		t.Fatalf("build without a policy: %v %s", err, output)
	}
}

func callInspect(t *testing.T, session *mcp.ClientSession, root string) (contract.Result, bool) {
	t.Helper()
	response, err := session.CallTool(t.Context(), &mcp.CallToolParams{
		Name: "inspect_workspace", Arguments: map[string]any{"requestId": "parity-1", "projectRoot": root},
	})
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(response.StructuredContent)
	if err != nil {
		t.Fatal(err)
	}
	var result contract.Result
	if err := json.Unmarshal(encoded, &result); err != nil {
		t.Fatalf("decode structured MCP result: %v: %s", err, encoded)
	}
	if err := result.ValidateEnvelope(); err != nil {
		t.Fatal(err)
	}
	return result, response.IsError
}

func TestPreviewBinaryMCPParity(t *testing.T) {
	binary := buildPreview(t)
	client := mcp.NewClient(&mcp.Implementation{Name: "aibox-test", Version: "1"}, nil)
	session, err := client.Connect(t.Context(), &mcp.CommandTransport{Command: cleanCommand(t, binary, "mcp", "serve", "--context", "local")}, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = session.Close() })
	listed, err := session.ListTools(t.Context(), nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(listed.Tools) != 7 || listed.Tools[4].Name != "inspect_workspace" || listed.Tools[4].Annotations == nil || !listed.Tools[4].Annotations.ReadOnlyHint {
		t.Fatalf("unexpected V1-03 MCP registry: %+v", listed.Tools)
	}
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, ".devcontainer"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, ".devcontainer", "devcontainer.json"), []byte(`{"image":"example.invalid/base:one"}`), 0600); err != nil {
		t.Fatal(err)
	}
	mcpResult, isError := callInspect(t, session, root)
	if isError || mcpResult.Outcome != contract.Succeeded || mcpResult.Target.WorkspaceRoot != root {
		t.Fatalf("MCP inspect: %+v error=%v", mcpResult, isError)
	}
	output, err := cleanCommand(t, binary, "inspect", "--context", "local", "--project", root, "--format", "json").Output()
	if err != nil {
		t.Fatal(err)
	}
	var cliResult contract.Result
	if err := json.Unmarshal(output, &cliResult); err != nil {
		t.Fatal(err)
	}
	if cliResult.Operation != mcpResult.Operation || cliResult.Outcome != mcpResult.Outcome || cliResult.InputDigest != mcpResult.InputDigest || *cliResult.Target != *mcpResult.Target {
		t.Fatalf("CLI/MCP result mismatch: cli=%+v mcp=%+v", cliResult, mcpResult)
	}
	cliData, _ := json.Marshal(cliResult.Data)
	mcpData, _ := json.Marshal(mcpResult.Data)
	var cliFields, mcpFields map[string]any
	if err := json.Unmarshal(cliData, &cliFields); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(mcpData, &mcpFields); err != nil {
		t.Fatal(err)
	}
	delete(cliFields, "observedAt")
	delete(mcpFields, "observedAt")
	cliData, _ = json.Marshal(cliFields)
	mcpData, _ = json.Marshal(mcpFields)
	if !bytes.Equal(cliData, mcpData) {
		t.Fatalf("CLI/MCP data mismatch: cli=%s mcp=%s", cliData, mcpData)
	}
	missing := filepath.Join(root, "missing")
	mcpFailure, isError := callInspect(t, session, missing)
	if !isError || mcpFailure.Outcome != contract.Failed || mcpFailure.Error.Code != "invalid_input" || mcpFailure.Target != nil {
		t.Fatalf("MCP refusal: %+v error=%v", mcpFailure, isError)
	}
	command := cleanCommand(t, binary, "inspect", "--context", "local", "--project", missing, "--format", "json")
	output, err = command.Output()
	if exit, ok := err.(*exec.ExitError); !ok || exit.ExitCode() != 2 {
		t.Fatalf("CLI refusal exit: %v", err)
	}
	if err := json.Unmarshal(output, &cliResult); err != nil {
		t.Fatal(err)
	}
	if cliResult.Outcome != mcpFailure.Outcome || *cliResult.Error != *mcpFailure.Error {
		t.Fatalf("CLI/MCP refusal mismatch: cli=%+v mcp=%+v", cliResult, mcpFailure)
	}
	symlink := filepath.Join(t.TempDir(), "linked")
	if err := os.Symlink(root, symlink); err != nil {
		t.Fatal(err)
	}
	symlinkFailure, isError := callInspect(t, session, symlink)
	if !isError || symlinkFailure.Error == nil || symlinkFailure.Error.Code != "invalid_input" || symlinkFailure.Target != nil {
		t.Fatalf("MCP symlink refusal: %+v error=%v", symlinkFailure, isError)
	}
	t.Logf("stdio MCP registry=%s success=%s refusal=%s parity=passed", listed.Tools[0].Name, mcpResult.Outcome, mcpFailure.Error.Code)
}

func TestV104StarterCLIMCPParity(t *testing.T) {
	binary := buildPreview(t)
	client := mcp.NewClient(&mcp.Implementation{Name: "aibox-v1-04-test", Version: "1"}, nil)
	session, err := client.Connect(t.Context(), &mcp.CommandTransport{Command: cleanCommand(t, binary, "mcp", "serve", "--context", "local")}, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = session.Close() })
	listed, err := session.ListTools(t.Context(), nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(listed.Tools) != 7 || listed.Tools[4].Name != "inspect_workspace" {
		t.Fatalf("unexpected V1-04 MCP registry: %+v", listed.Tools)
	}
	working, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	repoRoot := filepath.Clean(filepath.Join(working, "..", ".."))
	for _, name := range []string{"minimal", "customized", "custom-user", "bind-home"} {
		root := filepath.Join(repoRoot, "examples", name)
		cliOutput, err := cleanCommand(t, binary, "inspect", "--context", "local", "--project", root, "--format", "json").Output()
		if err != nil {
			t.Fatalf("%s CLI inspection: %v", name, err)
		}
		var cliResult contract.Result
		if err := json.Unmarshal(cliOutput, &cliResult); err != nil {
			t.Fatalf("%s CLI result: %v", name, err)
		}
		mcpResult, isError := callInspect(t, session, root)
		if isError || cliResult.Outcome != contract.Succeeded || mcpResult.Outcome != cliResult.Outcome ||
			mcpResult.Operation != cliResult.Operation || mcpResult.InputDigest != cliResult.InputDigest ||
			mcpResult.Target == nil || cliResult.Target == nil || *mcpResult.Target != *cliResult.Target {
			t.Fatalf("%s CLI/MCP envelope mismatch: cli=%+v mcp=%+v error=%v", name, cliResult, mcpResult, isError)
		}
		cliData, _ := json.Marshal(cliResult.Data)
		mcpData, _ := json.Marshal(mcpResult.Data)
		var cliFields, mcpFields map[string]any
		if err := json.Unmarshal(cliData, &cliFields); err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(mcpData, &mcpFields); err != nil {
			t.Fatal(err)
		}
		delete(cliFields, "observedAt")
		delete(mcpFields, "observedAt")
		cliData, _ = json.Marshal(cliFields)
		mcpData, _ = json.Marshal(mcpFields)
		if !bytes.Equal(cliData, mcpData) {
			t.Fatalf("%s CLI/MCP data mismatch: cli=%s mcp=%s", name, cliData, mcpData)
		}
		// AC-TOOLS/inspect: the selection is reported identically and without options.
		var features []any
		for _, entry := range cliFields["configuration"].([]any) {
			if fields := entry.(map[string]any); fields["key"] == "devcontainer.features" {
				features = append(features, fields)
			}
		}
		switch name {
		case "customized":
			want := map[string]any{
				"key": "devcontainer.features", "redacted": false, "layer": "project",
				"source": ".devcontainer/devcontainer.json", "domain": "native", "invocationOnly": false,
				"value": []any{"ghcr.io/devcontainers/features/github-cli@sha256:bd7ab48a832228f633239277552c30b353867fef2e5b037e064b4e64f0b843f2",
					"ghcr.io/devcontainers/features/hugo@sha256:15465c956810aa164c9644b6df5ca36f6cac3e7a86b7dcc474a1fb830b21c509",
					// workspace-review@v2 RV-095: the example also selects workspace/review, git-ui/lazygit and git-ui/gh (sorted).
					"ghcr.io/projectious-work/aibox-features/git-ui/lazygit:1",
					"ghcr.io/projectious-work/aibox-features/workspace/review:1",
					"ghcr.io/projectious-work/aibox-features/workspace/runtime:1", "ghcr.io/projectious-work/aibox-features/workspace/sidebar:1", "ghcr.io/projectious-work/aibox-features/workspace/terminal:1", "ghcr.io/projectious-work/aibox-features/workspace/theme:1"},
			}
			if len(features) != 1 || !reflect.DeepEqual(features[0], want) {
				t.Fatalf("customized Feature selection is not reported as specified: %s", cliData)
			}
			if bytes.Contains(cliData, []byte("0.165.0")) {
				t.Fatalf("customized inspection echoed a Feature option: %s", cliData)
			}
		case "minimal":
			if len(features) != 0 {
				t.Fatalf("minimal inspection reports a Feature selection: %s", cliData)
			}
		}
		t.Logf("starter=%s operation=%s outcome=%s digest=%s cli-mcp-parity=passed", name, cliResult.Operation, cliResult.Outcome, cliResult.InputDigest)
	}
}

func TestPreviewBinaryMissingProject(t *testing.T) {
	binary := buildPreview(t)
	command := cleanCommand(t, binary, "inspect", "--project", filepath.Join(t.TempDir(), "missing"), "--format", "json", "--log-level", "off")
	var stdout, stderr bytes.Buffer
	command.Stdout, command.Stderr = &stdout, &stderr
	err := command.Run()
	if exit, ok := err.(*exec.ExitError); !ok || exit.ExitCode() != 2 || stderr.Len() != 0 {
		t.Fatalf("unexpected invalid-project result: %v stderr=%q", err, stderr.String())
	}
	var result contract.Result
	if err := json.Unmarshal(stdout.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result.Outcome != contract.Failed || result.Error.Code != "invalid_input" || result.Target != nil {
		t.Fatalf("invalid project leaked success or target: %s", stdout.String())
	}
}

// AU-084 (audio-bridge@v1): aibox has no audio command; the help names none and
// `apply audio`, `doctor audio` and `audio` are usage errors that run nothing.
func TestNoAudioCommand(t *testing.T) {
	binary := buildPreview(t)
	help, err := cleanCommand(t, binary, "--help").CombinedOutput()
	if err != nil {
		t.Fatalf("help: %v %s", err, help)
	}
	if strings.Contains(strings.ToLower(string(help)), "audio") {
		t.Errorf("the help mentions audio:\n%s", help)
	}
	for _, args := range [][]string{{"apply", "audio"}, {"doctor", "audio"}, {"audio"}, {"audio", "check"}} {
		out, err := cleanCommand(t, binary, args...).CombinedOutput()
		exit, ok := err.(*exec.ExitError)
		if !ok || exit.ExitCode() != 2 {
			t.Errorf("%v: %v %s", args, err, out)
		}
	}
}
