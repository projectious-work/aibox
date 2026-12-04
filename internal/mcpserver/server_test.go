package mcpserver

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/usecase"
)

// TestRejectedCallIsInvalidRequest covers LOG-006, OUT-006 and N7: a call
// whose project layer is rejected returns an invalid_request result with the
// client's requestId and emits one settings.rejected event on stderr.
func TestRejectedCallIsInvalidRequest(t *testing.T) {
	home, root := t.TempDir(), t.TempDir()
	declaration := filepath.Join(root, ".devcontainer", "devcontainer.json")
	if err := os.MkdirAll(filepath.Dir(declaration), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(declaration, []byte(`{"image":"example.invalid/base:one","customizations":{"aibox":{"workspace":{"layout":"sideways"}}}}`), 0o600); err != nil {
		t.Fatal(err)
	}
	environ := []string{"HOME=" + home, "PATH=/usr/bin:/bin"}
	redactor := redact.New(environ, home)
	var stderr bytes.Buffer
	logger := logging.Start(logging.Config{Level: "info", Format: logging.JSONL, Stderr: &stderr, Redactor: redactor,
		Now: time.Now, Limits: logging.DefaultLimits})
	loaded := settings.Load(settings.OSFileSystem{}, settings.Request{Mode: settings.ModeMCP, GOOS: "linux", Environ: environ, WorkDir: home})
	server := New(Dependencies{Version: "test", Settings: loaded, Logger: logger,
		Workspace: usecase.Workspace{Redactor: redactor}})

	serverTransport, clientTransport := mcp.NewInMemoryTransports()
	serverSession, err := server.Connect(t.Context(), serverTransport, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer serverSession.Close()
	session, err := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "1"}, nil).Connect(t.Context(), clientTransport, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()

	response, err := session.CallTool(t.Context(), &mcp.CallToolParams{
		Name: "inspect_workspace", Arguments: map[string]any{"requestId": "client-req-7", "projectRoot": root},
	})
	if err != nil {
		t.Fatal(err)
	}
	logger.Close(logger.Scope("end"))
	encoded, err := json.Marshal(response.StructuredContent)
	if err != nil {
		t.Fatal(err)
	}
	var result map[string]any
	if err := json.Unmarshal(encoded, &result); err != nil {
		t.Fatal(err)
	}
	failure, _ := result["error"].(map[string]any)
	if !response.IsError || result["operation"] != "invalid_request" || result["outcome"] != "failed" ||
		result["requestId"] != "client-req-7" || failure["code"] != "invalid_input" {
		t.Fatalf("isError %v result %s", response.IsError, encoded)
	}
	var rejected []map[string]any
	for _, line := range strings.Split(strings.TrimSpace(stderr.String()), "\n") {
		var event map[string]any
		if json.Unmarshal([]byte(line), &event) == nil && event["event"] == "settings.rejected" {
			rejected = append(rejected, event)
		}
	}
	if len(rejected) != 1 || rejected[0]["requestId"] != "client-req-7" || rejected[0]["sequence"] != float64(0) {
		t.Fatalf("settings.rejected events %v in %q", rejected, stderr.String())
	}
}
