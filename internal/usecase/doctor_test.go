package usecase

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// m36 (DR-013): the findings of check_workspace pass through the redaction; a secret shape that a project
// puts into a subject never reaches the result.
func TestCheckWorkspaceRedactsTheFindings(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, ".devcontainer"), 0o755); err != nil {
		t.Fatal(err)
	}
	secret := "ghp_" + strings.Repeat("a", 36)
	definition := `{"features": {"UPPER/` + secret + `": {}}}`
	if err := os.WriteFile(filepath.Join(root, ".devcontainer", "devcontainer.json"), []byte(definition), 0o644); err != nil {
		t.Fatal(err)
	}
	canonical, _ := filepath.EvalSymlinks(root)
	events := &recordedEvents{}
	result := Doctor{Redactor: redact.New(nil, t.TempDir())}.CheckWorkspace(context.Background(), settings.Diagnostic{}, CheckRequest{
		RequestID: "r-1", Initiator: "cli", ProjectRoot: canonical, Checks: []string{"feature.reference"}}, events)
	if result.Outcome != contract.Succeeded {
		t.Fatalf("%+v", result)
	}
	encoded, _ := json.Marshal(result.Data)
	if strings.Contains(string(encoded), secret) || !strings.Contains(string(encoded), "[redacted]") {
		t.Fatalf("the secret reached the result, or nothing was redacted: %s", encoded)
	}
}
