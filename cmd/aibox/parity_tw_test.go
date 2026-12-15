package main

import (
	"context"
	"encoding/json"
	"io/fs"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

// noServer is a tmux that has no server: every command fails as tmux does.
type noServer struct{}

func (noServer) Run(_ context.Context, _ []string) (refresh.Output, error) {
	return refresh.Output{ExitCode: 1, Stderr: "no server running on the socket"}, nil
}

type twSide struct {
	home    string
	service *refresh.Service
}

func newTWSide(t *testing.T) twSide {
	t.Helper()
	home := t.TempDir()
	marker := filepath.Join(home, "marker", "feature.json")
	if err := os.MkdirAll(filepath.Dir(marker), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(marker, []byte(`{"featureVersion":"`+refresh.FeatureVersion+`","configPath":"","assetRoot":"","items":[]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	return twSide{home: home, service: refresh.NewService(refresh.Deps{Home: home, ConfigHome: filepath.Join(home, ".config"),
		StateHome: filepath.Join(home, ".local", "state"), Marker: marker, Runner: noServer{}})}
}

func copyTree(t *testing.T, from, to string) {
	t.Helper()
	err := filepath.WalkDir(from, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(from, path)
		target := filepath.Join(to, rel)
		if d.IsDir() {
			return os.MkdirAll(target, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(target, data, 0o644)
	})
	if err != nil {
		t.Fatal(err)
	}
}

// cliSide runs the CLI with its own home and service.
func (s twSide) cli(t *testing.T, project string, args ...string) (int, map[string]any) {
	t.Helper()
	h := newHarness(t)
	h.home = s.home
	h.environ = []string{"HOME=" + s.home, "PATH=/usr/bin:/bin"}
	h.refresh = s.service
	code := h.run(args...)
	var result map[string]any
	if err := json.Unmarshal(h.stdout.Bytes(), &result); err != nil {
		t.Fatalf("stdout %q stderr %q", h.stdout.String(), h.stderr.String())
	}
	return code, result
}

func (s twSide) mcpSession(t *testing.T) *mcp.ClientSession {
	t.Helper()
	environ := []string{"HOME=" + s.home, "PATH=/usr/bin:/bin"}
	loaded := settings.Load(settings.OSFileSystem{}, settings.Request{Mode: settings.ModeMCP, GOOS: "linux", Environ: environ, WorkDir: s.home})
	logger := logging.Start(logging.Config{Level: "off", Format: logging.JSONL, Stderr: discardWriter{}, Redactor: redact.New(environ, s.home), Limits: logging.DefaultLimits})
	deps := mcpserver.Dependencies{Version: "v1.0.0-dev", Context: mcpserver.ContextLocal, Settings: loaded, Logger: logger, Refresh: s.service,
		Workspace: usecase.Workspace{Health: logger, Redactor: redact.New(environ, s.home)}}
	server := mcpserver.New(deps)
	st, ct := mcp.NewInMemoryTransports()
	ss, err := server.Connect(t.Context(), st, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = ss.Close() })
	cs, err := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "1"}, nil).Connect(t.Context(), ct, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = cs.Close() })
	return cs
}

type discardWriter struct{}

func (discardWriter) Write(p []byte) (int, error) { return len(p), nil }

func mcpResult(t *testing.T, s *mcp.ClientSession, tool string, args map[string]any) (bool, map[string]any) {
	t.Helper()
	res, err := s.CallTool(t.Context(), &mcp.CallToolParams{Name: tool, Arguments: args})
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	if err := json.Unmarshal([]byte(res.Content[0].(*mcp.TextContent).Text), &out); err != nil {
		t.Fatal(err)
	}
	return res.IsError, out
}

// records reads the local records of a home, with the members that parity.record exempts removed.
func records(t *testing.T, home string) map[string]map[string]any {
	t.Helper()
	out := map[string]map[string]any{}
	dir := filepath.Join(home, ".local", "state", "aibox", "local-operations")
	files, _ := filepath.Glob(filepath.Join(dir, "*.json"))
	for _, f := range files {
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		var rec map[string]any
		if err := json.Unmarshal(raw, &rec); err != nil {
			t.Fatal(err)
		}
		for _, k := range []string{"operationId", "createdAt", "updatedAt"} {
			delete(rec, k)
		}
		if res, ok := rec["result"].(map[string]any); ok {
			delete(res, "requestId")
			delete(res["actors"].(map[string]any), "initiator")
		}
		out[filepath.Base(f)] = rec
	}
	return out
}

func stripIdentity(m map[string]any) map[string]any {
	delete(m, "requestId")
	if a, ok := m["actors"].(map[string]any); ok {
		delete(a, "initiator")
	}
	return m
}

func inspectDigest(t *testing.T, s twSide, project string) string {
	t.Helper()
	_, inspected := s.cli(t, project, "inspect", "--project", project, "--format", "json")
	digest, _ := inspected["inputDigest"].(string)
	if !strings.HasPrefix(digest, "sha256:") {
		t.Fatalf("no input digest: %v", inspected)
	}
	return digest
}

// TestParityRefreshAndLocalInspectOperation runs p33 to p35 of the parity
// cases in process with the scenario tw:refresh-workspace: a copy of
// examples/customized, a tmux without a server, a marker at the running version.
func TestParityRefreshAndLocalInspectOperation(t *testing.T) {
	project := t.TempDir()
	copyTree(t, "../../examples/customized", project)
	cliSide, mcpSide := newTWSide(t), newTWSide(t)
	session := mcpSide.mcpSession(t)
	digest := inspectDigest(t, cliSide, project)
	root, _ := filepath.EvalSymlinks(project)

	// p33: the same logical request through both transports.
	code, cliResult := cliSide.cli(t, project, "refresh", "--scope", "tmux", "--project", project, "--format", "json", "--request-id", "p33-id", "--expected-input-digest", digest)
	isError, mcpRes := mcpResult(t, session, "refresh_workspace", map[string]any{"requestId": "p33-id", "projectRoot": root, "scope": "tmux", "expectedInputDigest": digest})
	if code != 0 || isError || cliResult["outcome"] != "succeeded" {
		t.Fatalf("p33: exit %d isError %v result %v", code, isError, cliResult)
	}
	// The target path differs only by the root spelling the two sides pass.
	if !reflect.DeepEqual(stripIdentity(cliResult), stripIdentity(mcpRes)) {
		a, _ := json.MarshalIndent(stripIdentity(cliResult), "", " ")
		b, _ := json.MarshalIndent(stripIdentity(mcpRes), "", " ")
		t.Fatalf("p33 results differ\ncli %s\nmcp %s", a, b)
	}
	if got, want := records(t, cliSide.home), records(t, mcpSide.home); len(got) != 1 || !reflect.DeepEqual(got, want) {
		t.Fatalf("p33 records differ or are not one: %v %v", got, want)
	}

	// p35: the local inspect_operation of that record, both transports.
	code, cliInspect := cliSide.cli(t, project, "operation", "status", "p33-id", "--context", "local", "--project", project, "--format", "json", "--request-id", "p35-id")
	isError, mcpInspect := mcpResult(t, session, "inspect_operation", map[string]any{"requestId": "p35-id", "projectRoot": root, "operationId": "p33-id"})
	if code != 0 || isError || cliInspect["outcome"] != "succeeded" || !reflect.DeepEqual(stripIdentity(cliInspect), stripIdentity(mcpInspect)) {
		t.Fatalf("p35: exit %d isError %v\ncli %v\nmcp %v", code, isError, cliInspect, mcpInspect)
	}

	// p34: a stale digest is refused with input_changed and no effect.
	stale := "sha256:" + strings.Repeat("0", 64)
	other := newTWSide(t)
	otherSession := other.mcpSession(t)
	code, cliStale := other.cli(t, project, "refresh", "--scope", "tmux", "--project", project, "--format", "json", "--request-id", "p34-id", "--expected-input-digest", stale)
	isError, mcpStale := mcpResult(t, otherSession, "refresh_workspace", map[string]any{"requestId": "p34-id", "projectRoot": root, "scope": "tmux", "expectedInputDigest": stale})
	errCode := func(m map[string]any) any { return m["error"].(map[string]any)["code"] }
	if code != 2 || !isError || errCode(cliStale) != "input_changed" || errCode(mcpStale) != "input_changed" || cliStale["outcome"] != "refused" {
		t.Fatalf("p34: exit %d isError %v %v %v", code, isError, cliStale, mcpStale)
	}
	if _, err := os.Stat(filepath.Join(other.home, ".config", "aibox", "generated")); err == nil {
		t.Fatal("p34: a refused refresh wrote a generation")
	}
}
