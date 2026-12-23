package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/process"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

func mustParse(t *testing.T, args ...string) commandLine {
	t.Helper()
	line := parseCommandLine(args)
	if line.usage != nil {
		t.Fatalf("%v: %v", args, line.usage.Message)
	}
	return line
}

func TestLifecycleCommandsAndFlagsParse(t *testing.T) {
	digest := "sha256:" + strings.Repeat("a", 64)
	line := mustParse(t, "remove", "--project", "/p", "--config", "c.json", "--runtime-context", "fake", "--policy", "/pol.json",
		"--request-id", "req-1", "--no-input", "--resource-id", "abc", "--expected-input-digest", digest, "--yes",
		"--purge-home", "--home-volume", "aibox-home-x", "--format=json", "--timeout", "9", "--context", "operator")
	l := line.life
	if line.command != commandRemove || line.project != "/p" || l.config != "c.json" || l.runtimeContext != "fake" || l.policy != "/pol.json" ||
		l.requestID != "req-1" || !l.noInput || l.resourceID != "abc" || l.digest != digest || !l.yes || !l.purgeHome ||
		l.homeVolume != "aibox-home-x" || len(line.flags) != 2 {
		t.Fatalf("%+v %+v", line, l)
	}
	line = mustParse(t, "build", "--no-cache", "--no-frozen-lockfile", "--expected-input-digest", digest, "--yes")
	if !line.life.noCache || !line.life.noFrozen || !line.life.yes {
		t.Fatalf("%+v", line.life)
	}
	for _, command := range []string{"up", "stop", "status", "rebuild"} {
		mustParse(t, command)
	}
	line = mustParse(t, "operation", "status", "op-1", "--project", "/p")
	if line.command != commandOperationStatus || line.life.operationID != "op-1" {
		t.Fatalf("%+v", line)
	}
	line = mustParse(t, "attach", "--resource-id", "abc", "--harness", "claude", "--format", "human")
	if line.command != commandAttach || line.life.harness != "claude" || line.life.resourceID != "abc" {
		t.Fatalf("%+v", line)
	}
	line = mustParse(t, "mcp", "serve", "--context", "operator", "--policy", "/p.json", "--requester", "ops-1")
	if line.operator.context != "operator" || line.operator.policy != "/p.json" || line.operator.requester != "ops-1" {
		t.Fatalf("%+v", line.operator)
	}
	mustParse(t, "mcp", "serve", "--context", "local")
}

func TestLifecycleUsageErrors(t *testing.T) {
	digest := "sha256:" + strings.Repeat("a", 64)
	cases := map[string][]string{
		"unknown flag":              {"build", "--bogus"},
		"flag of another command":   {"stop", "--no-cache"},
		"yes on stop":               {"stop", "--yes"},
		"purge on rebuild":          {"rebuild", "--purge-home", "--home-volume", "v"},
		"repeated flag":             {"status", "--project", "/a", "--project", "/b"},
		"positional":                {"build", "extra"},
		"operation id missing":      {"operation", "status"},
		"operation id twice":        {"operation", "status", "a", "b"},
		"operation id invalid":      {"operation", "status", "-x"},
		"operation word":            {"operation", "list"},
		"both frozen flags":         {"up", "--frozen-lockfile", "--no-frozen-lockfile"},
		"yes without digest":        {"build", "--yes"},
		"yes without id (remove)":   {"remove", "--yes", "--expected-input-digest", digest},
		"yes without digest (up)":   {"up", "--yes", "--resource-id", "x"},
		"purge without volume":      {"remove", "--purge-home"},
		"volume without purge":      {"remove", "--home-volume", "v"},
		"bad request id":            {"status", "--request-id", "-bad"},
		"relative policy":           {"status", "--policy", "pol.json"},
		"context other":             {"status", "--context", "local"},
		"attach json":               {"attach", "--format", "json"},
		"attach yaml":               {"attach", "--format=yaml"},
		"attach timeout":            {"attach", "--timeout", "5"},
		"attach digest":             {"attach", "--expected-input-digest", digest},
		"value missing":             {"stop", "--resource-id"},
		"operator without policy":   {"mcp", "serve", "--context", "operator"},
		"operator relative policy":  {"mcp", "serve", "--context", "operator", "--policy", "p"},
		"policy in local context":   {"mcp", "serve", "--policy", "/p.json"},
		"requester in local":        {"mcp", "serve", "--requester", "x"},
		"effective-config on build": {"build", "--effective-config"},
	}
	for name, args := range cases {
		t.Run(name, func(t *testing.T) {
			if line := parseCommandLine(args); line.usage == nil {
				t.Fatalf("%v was accepted: %+v", args, line)
			}
		})
	}
	// Existing behaviour: inspect still takes only the local context.
	if parseCommandLine([]string{"inspect", "--context", "operator"}).usage == nil {
		t.Fatal("inspect accepted the operator context")
	}
}

func TestLifecycleRequestMapping(t *testing.T) {
	h := host{workDir: "/w"}
	digest := "sha256:" + strings.Repeat("b", 64)
	line := mustParse(t, "rebuild", "--resource-id", "abc", "--expected-input-digest", digest, "--no-cache", "--yes", "--no-input")
	req := h.lifecycleRequest(line, "r1", "/w/p", nil)
	if req.Operation != "rebuild_environment" || req.Initiator != lifecycle.InitiatorCLI || !req.FrozenLockfile || !req.NoCache ||
		!req.Yes || !req.NoInput || req.ResourceID != "abc" || req.ExpectedInputDigest != digest || req.Confirm != nil {
		t.Fatalf("%+v", req)
	}
	line = mustParse(t, "up", "--no-frozen-lockfile")
	if h.lifecycleRequest(line, "r1", "/w", nil).FrozenLockfile {
		t.Fatal("--no-frozen-lockfile kept the lockfile frozen")
	}
	line = mustParse(t, "operation", "status", "op-9")
	if req := h.lifecycleRequest(line, "r1", "/w", nil); req.Operation != "inspect_operation" || req.OperationID != "op-9" {
		t.Fatalf("%+v", req)
	}
}

// miniBox answers the reads of an environment that does not exist.
type miniBox struct {
	mu    sync.Mutex
	calls []string
}

func (m *miniBox) Run(_ context.Context, req process.Request) (process.Output, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	line := filepath.Base(req.Executable) + " " + strings.Join(req.Arguments, " ")
	m.calls = append(m.calls, line)
	out := ""
	switch {
	case strings.HasSuffix(line, "--version"):
		out = lifecycle.DevcontainerVersion + "\n"
	case strings.Contains(line, "info --format {{.ID}}"):
		out = "FAKE:ENGN:0001\n"
	case strings.Contains(line, "context inspect"):
		out = "unix:///var/run/docker.sock\n"
	}
	return process.Output{Stdout: out, StdoutBytes: uint64(len(out))}, nil
}

// lifecycleHarness is a CLI harness with a policy, a fake runner and state
// directories under the test's HOME.
func lifecycleHarness(t *testing.T) (*harness, string) {
	h := newHarness(t)
	policy := lifecycle.PolicyDocument{
		SchemaVersion: lifecycle.PolicySchemaVersion, Principal: lifecycle.EffectiveUserName(), AllowedRoots: []string{filepath.Dir(h.project)},
		Executables:     lifecycle.Executables{Devcontainer: "/fake/bin/devcontainer", Runtime: "/fake/bin/docker", Compose: "/fake/bin/docker-compose"},
		RuntimeContexts: []lifecycle.RuntimeContext{{Name: "fake", Kind: "docker", EndpointFingerprint: lifecycle.EndpointFingerprint("FAKE:ENGN:0001")}},
		Operations: []string{"build_environment", "start_environment", "stop_environment", "remove_environment",
			"rebuild_environment", "inspect_environment", "inspect_operation", "check_environment"},
		Grants: []lifecycle.Grant{},
	}
	encoded, err := json.Marshal(policy)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "policy.json")
	if err := os.WriteFile(path, encoded, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := lifecycle.LoadPolicy(path, lifecycle.EffectiveUserName()); err != nil {
		t.Fatalf("test policy: %v", err)
	}
	return h, path
}

func (h *harness) runLifecycle(box *miniBox, args ...string) int {
	h.stdout.Reset()
	h.stderr.Reset()
	return run(host{args: args, environ: h.environ, workDir: h.work, stdout: &h.stdout, stderr: &h.stderr, files: settings.OSFileSystem{},
		now: time.Now, goos: "linux", serveMCP: mcpserver.Serve, stdin: bytes.NewReader(nil),
		seams: func(cfg *lifecycle.Config) {
			cfg.Runner = box
			cfg.Resolve = func(path, _ string, _ process.Search) (process.ExecutableIdentity, error) {
				sum := sha256.Sum256([]byte(path))
				return process.ExecutableIdentity{Path: path, Digest: "sha256:" + hex.EncodeToString(sum[:])}, nil
			}
		}})
}

func TestStatusEndToEndWithFakeRunner(t *testing.T) {
	h, policy := lifecycleHarness(t)
	box := &miniBox{}
	code := h.runLifecycle(box, "status", "--project", h.project, "--policy", policy, "--format", "json", "--log-format", "jsonl", "--request-id", "req-status-1")
	if code != 0 {
		t.Fatalf("exit %d stdout %s stderr %s", code, h.stdout.String(), h.stderr.String())
	}
	result := h.result()
	if result["operation"] != "inspect_environment" || result["outcome"] != "succeeded" || result["requestId"] != "req-status-1" {
		t.Fatalf("%v", result)
	}
	if len(box.calls) == 0 {
		t.Fatal("the fake runner was not used")
	}
	// The default human output names operation and outcome.
	if code := h.runLifecycle(box, "status", "--project", h.project, "--policy", policy); code != 0 || !strings.Contains(h.stdout.String(), "inspect_environment succeeded") {
		t.Fatalf("exit %d %q", code, h.stdout.String())
	}
}

func TestRemoveWithoutConfirmationIsRefused(t *testing.T) {
	h, policy := lifecycleHarness(t)
	box := &miniBox{}
	// No terminal, no --yes: not_authorized, exit 3 or the code of errors, never an effect.
	code := h.runLifecycle(box, "remove", "--project", h.project, "--policy", policy, "--format", "json")
	result := h.result()
	failure, _ := result["error"].(map[string]any)
	if code == 0 || result["outcome"] != "refused" || failure == nil {
		t.Fatalf("exit %d %v", code, result)
	}
	for _, call := range box.calls {
		if strings.Contains(call, " rm ") || strings.Contains(call, " stop ") {
			t.Fatalf("effect: %s", call)
		}
	}
}

func TestMissingPolicyIsNotAuthorized(t *testing.T) {
	h, _ := lifecycleHarness(t)
	code := h.runLifecycle(&miniBox{}, "status", "--project", h.project, "--policy", filepath.Join(t.TempDir(), "absent.json"), "--format", "json")
	result := h.result()
	failure, _ := result["error"].(map[string]any)
	if code == 0 || failure["code"] != "not_authorized" {
		t.Fatalf("exit %d %v", code, result)
	}
}

func TestUsageErrorExitsTwoWithEnvelope(t *testing.T) {
	h := newHarness(t)
	code := h.run("build", "--yes", "--format", "json", "--log-format", "jsonl")
	if code != 2 || h.result()["operation"] != "invalid_request" {
		t.Fatalf("exit %d %q", code, h.stdout.String())
	}
	if code := h.run("attach", "--format", "json"); code != 2 || h.stdout.Len() != 0 {
		t.Fatalf("attach json exit %d stdout %q stderr %q", code, h.stdout.String(), h.stderr.String())
	}
}

func TestTerminalConfirmer(t *testing.T) {
	h := newHarness(t)
	redactor := redact.New(h.environ, h.home)
	for input, want := range map[string]bool{"abc123\n": true, "abc12\n": false, "": false, "ABC123\n": false} {
		var out bytes.Buffer
		c := &terminalConfirmer{in: bufio.NewReader(strings.NewReader(input)), out: &out, redactor: redactor}
		got := c.Confirm(lifecycle.Summary{Operation: "remove_environment", ContainerID: "abc123", Consequence: "It removes the container."}, "abc123")
		if got != want || !strings.Contains(out.String(), "Type abc123 to continue") || !strings.Contains(out.String(), "container:") {
			t.Fatalf("%q: %v %q", input, got, out.String())
		}
	}
}

func TestMCPServeOperatorContextBuildsTheOperatorRegistry(t *testing.T) {
	h, policy := lifecycleHarness(t)
	var got mcpserver.Dependencies
	serve := func(args ...string) int {
		h.stdout.Reset()
		h.stderr.Reset()
		return run(host{args: args, environ: h.environ, workDir: h.work, stdout: &h.stdout, stderr: &h.stderr, files: settings.OSFileSystem{},
			now: time.Now, goos: "linux", serveMCP: func(_ context.Context, deps mcpserver.Dependencies) error { got = deps; return nil }})
	}
	if code := serve("mcp", "serve", "--context", "operator", "--policy", policy, "--requester", "ops-1"); code != 0 {
		t.Fatalf("exit %d %s", code, h.stderr.String())
	}
	op := got.Operator
	if op == nil || op.Requester != "ops-1" || op.Unavailable != nil || op.Config.Policy == nil || op.Config.Policy.Path != policy ||
		op.Config.Store == nil || op.Config.LockDir == "" || op.Config.Sink == nil || op.MutatingLimit != time.Hour || op.ReadLimit != 30*time.Second {
		t.Fatalf("%+v", op)
	}
	if code := serve("mcp", "serve", "--context", "local"); code != 0 || got.Operator != nil {
		t.Fatalf("local context: exit %d operator %v", code, got.Operator)
	}
	if code := serve("mcp", "serve", "--context", "operator"); code != 2 {
		t.Fatalf("operator without a policy: exit %d", code)
	}
}

func TestAttachDiagnosticIsTheLastLineOfStandardError(t *testing.T) { // P11, output.attach.diagnostic
	h, policy := lifecycleHarness(t)
	box := &miniBox{}
	code := h.runLifecycle(box, "attach", "--project", h.project, "--policy", policy, "--log-format", "jsonl", "--log-level", "debug")
	lines := strings.Split(strings.TrimRight(h.stderr.String(), "\n"), "\n")
	if code == 0 || len(lines) < 2 {
		t.Fatalf("exit %d stderr %q", code, h.stderr.String())
	}
	if last := lines[len(lines)-1]; !strings.HasPrefix(last, "aibox: identity_changed: ") {
		t.Fatalf("last line %q of %q", last, h.stderr.String())
	}
	for _, line := range lines[:len(lines)-1] {
		if strings.HasPrefix(line, "aibox: ") {
			t.Fatalf("a second diagnostic: %q", line)
		}
	}
}
