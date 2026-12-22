package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/google/jsonschema-go/jsonschema"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/settings"
)

// migrationPolicyFile writes an operator policy outside every project: the roots, the migrate operations and one grant per
// (operation, root, digest).
func migrationPolicyFile(t *testing.T, h *harness, roots []string, operations []string, grants ...[3]string) string {
	t.Helper()
	list := []map[string]any{}
	for i, g := range grants {
		list = append(list, map[string]any{"id": fmt.Sprintf("g%d", i+1), "requester": lifecycle.EffectiveUserName(), "projectRoot": g[1],
			"configPath": g[1] + "/.devcontainer/devcontainer.json", "operation": g[0], "inputDigest": g[2], "runtimeContext": "fake",
			"expiresAt": time.Now().Add(time.Hour).UTC().Format(time.RFC3339)})
	}
	raw, err := json.Marshal(map[string]any{"schemaVersion": "aibox.operator-policy/v1", "principal": lifecycle.EffectiveUserName(), "allowedRoots": roots,
		"executables":     map[string]string{"devcontainer": "/usr/bin/true", "runtime": "/usr/bin/true"},
		"runtimeContexts": []map[string]string{{"name": "fake", "kind": "docker", "endpointFingerprint": "sha256:" + strings.Repeat("a", 64)}},
		"operations":      operations, "grants": list})
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(h.home, "policy.json")
	h.write(path, string(raw))
	return path
}

// mcp runs `mcp serve` of the composition root and hands a client of the server to f.
func (h *harness) mcp(f func(*mcp.ClientSession), args ...string) {
	h.t.Helper()
	h.mcpWith(nil, f, args...)
}

func (h *harness) mcpWith(options *mcp.ClientOptions, f func(*mcp.ClientSession), args ...string) {
	h.t.Helper()
	h.stdout.Reset()
	h.stderr.Reset()
	code := run(host{args: append([]string{"mcp", "serve"}, args...), environ: h.environ, workDir: h.work, stdout: io.Discard, stderr: &h.stderr,
		files: settings.OSFileSystem{}, inspect: h.inspect, now: time.Now, goos: "linux", migrateEngine: h.engine,
		serveMCP: func(ctx context.Context, deps mcpserver.Dependencies) error {
			serverTransport, clientTransport := mcp.NewInMemoryTransports()
			session, err := mcpserver.New(deps).Connect(ctx, serverTransport, nil)
			if err != nil {
				return err
			}
			defer session.Close()
			client, err := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "1"}, options).Connect(ctx, clientTransport, nil)
			if err != nil {
				return err
			}
			defer client.Close()
			f(client)
			return nil
		}})
	if code != 0 {
		h.t.Fatalf("mcp serve: exit %d\n%s", code, h.stderr.String())
	}
}

// call returns the envelope of a tool call and checks it against the advertised output schema and isError.
func callTool(t *testing.T, client *mcp.ClientSession, name string, args map[string]any) map[string]any {
	t.Helper()
	res, err := client.CallTool(context.Background(), &mcp.CallToolParams{Name: name, Arguments: args})
	if err != nil {
		t.Fatalf("%s: %v", name, err)
	}
	raw, _ := json.Marshal(res.StructuredContent)
	var envelope map[string]any
	_ = json.Unmarshal(raw, &envelope)
	tools, err := client.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, tool := range tools.Tools {
		if tool.Name != name || tool.OutputSchema == nil {
			continue
		}
		text, _ := json.Marshal(tool.OutputSchema)
		var schema jsonschema.Schema
		if err := json.Unmarshal(text, &schema); err != nil {
			t.Fatal(err)
		}
		resolved, err := schema.Resolve(nil)
		if err != nil {
			t.Fatal(err)
		}
		if err := resolved.Validate(envelope); err != nil {
			t.Errorf("%s: the result does not match its output schema: %v\n%s", name, err, raw)
		}
	}
	outcome := envelope["outcome"]
	if res.IsError != (outcome != "succeeded" && outcome != "no_change") {
		t.Errorf("%s: isError %v with outcome %v", name, res.IsError, outcome)
	}
	return envelope
}

func errorCodeOf(envelope map[string]any) string {
	e, _ := envelope["error"].(map[string]any)
	code, _ := e["code"].(string)
	return code
}

// comparable drops the members that parity.ignored names.
func comparable(envelope map[string]any) string {
	out := map[string]any{}
	for k, v := range envelope {
		out[k] = v
	}
	delete(out, "actors")
	delete(out, "requestId")
	delete(out, "evidence")
	if data, ok := out["data"].(map[string]any); ok {
		if conflicts, ok := data["conflicts"].([]any); ok {
			for _, c := range conflicts {
				delete(c.(map[string]any), "observedAt")
			}
		}
	}
	raw, _ := json.Marshal(out)
	return string(raw)
}

func (h *harness) envelope() map[string]any {
	h.t.Helper()
	_, generic := h.migrationResult()
	return generic
}

func (h *harness) record(id string) (operation.OperationRecord, error) {
	store, err := operation.OpenOperationRecordStore(filepath.Join(h.home, ".local", "state", "aibox", "operations"))
	if err != nil {
		return operation.OperationRecord{}, err
	}
	defer store.Close()
	return store.Read(id)
}

var migrationOps = []string{"migrate_preview", "migrate_apply", "migrate_rollback"}

// TestMigrateMCPParityAndAuthorization runs the MCP side of the cases p45 to p51 of operator-interface@v5 against the CLI
// side on equal copies, and the authorization matrix of the three tools (MG-081, MG-112).
func TestMigrateMCPParityAndAuthorization(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	preview := []string{"migrate", "preview", "--project", root, "--format", "json"}
	if code := h.run(preview...); code != 0 {
		t.Fatalf("preview: %s", h.stdout.String())
	}
	cli := h.envelope()
	planID := cli["data"].(map[string]any)["planId"].(string)
	digest := cli["inputDigest"].(string)
	stale := "sha256:" + strings.Repeat("9", 64)
	apply := map[string]any{"requestId": "m-apply", "projectRoot": root, "planId": planID, "expectedInputDigest": digest}
	with := func(base map[string]any, id, key string, value any) map[string]any {
		out := map[string]any{}
		for k, v := range base {
			out[k] = v
		}
		out["requestId"] = id
		if key != "" {
			out[key] = value
		}
		return out
	}

	// without a grant: preview works, apply and rollback are refused with no effect and no record
	noGrant := migrationPolicyFile(t, h, []string{root, h.project}, migrationOps)
	h.mcp(func(client *mcp.ClientSession) {
		got := callTool(t, client, "migrate_preview", map[string]any{"requestId": "m1", "projectRoot": root})
		if comparable(got) != comparable(cli) {
			t.Errorf("p45 differs:\n%s\n%s", comparable(got), comparable(cli))
		}
		if got := callTool(t, client, "migrate_preview", map[string]any{"requestId": "m2", "projectRoot": h.project}); errorCodeOf(got) != "not_a_v0_project" {
			t.Errorf("p46: %v", got)
		}
		same := callTool(t, client, "migrate_preview", map[string]any{"requestId": "m3", "projectRoot": root, "sourceRoot": root, "destinationRoot": root})
		if same["outcome"] != "succeeded" {
			t.Errorf("the canonical root as source and destination: %v", same)
		}
		for _, key := range []string{"sourceRoot", "destinationRoot"} {
			got := callTool(t, client, "migrate_preview", map[string]any{"requestId": "m4", "projectRoot": root, key: h.project})
			if errorCodeOf(got) != "invalid_input" || got["operation"] != "migrate_preview" {
				t.Errorf("p51 %s: %v", key, got)
			}
		}
		if got := callTool(t, client, "migrate_preview", map[string]any{"requestId": "m5", "projectRoot": root + "/"}); got["operation"] != "invalid_request" {
			t.Errorf("a non-canonical root: %v", got)
		}
		got = callTool(t, client, "migrate_apply", apply)
		if errorCodeOf(got) != "not_authorized" || got["outcome"] != "refused" || len(got["evidence"].([]any)) != 0 {
			t.Errorf("apply without a grant: %v", got)
		}
		got = callTool(t, client, "migrate_apply", with(apply, "m-stale", "expectedInputDigest", stale))
		if errorCodeOf(got) != "input_changed" || got["outcome"] != "refused" {
			t.Errorf("p48: %v", got)
		}
		// a digest with the head of the plan and another tail is not the plan
		near := digest[:len(digest)-1] + map[bool]string{true: "1", false: "0"}[strings.HasSuffix(digest, "0")]
		if got := callTool(t, client, "migrate_apply", with(apply, "m-near", "expectedInputDigest", near)); errorCodeOf(got) != "input_changed" {
			t.Errorf("a near digest: %v", got)
		}
	}, "--context", "operator", "--policy", noGrant)
	if _, err := h.record("m-apply"); err == nil {
		t.Error("a refusal for want of a grant wrote a record")
	}
	if _, err := os.Stat(filepath.Join(root, ".devcontainer", "install-tools.sh")); err == nil {
		t.Fatal("the project changed")
	}

	// root or operation outside the policy
	for name, policy := range map[string]func() string{
		"root":      func() string { return migrationPolicyFile(t, h, []string{h.project}, migrationOps) },
		"operation": func() string { return migrationPolicyFile(t, h, []string{root}, []string{"migrate_apply"}) },
	} {
		h.mcp(func(client *mcp.ClientSession) {
			if got := callTool(t, client, "migrate_preview", map[string]any{"requestId": "m6", "projectRoot": root}); errorCodeOf(got) != "not_authorized" {
				t.Errorf("preview with %s outside the policy: %v", name, got)
			}
		}, "--context", "operator", "--policy", policy())
	}

	// p47 and p49 with grants, against the CLI on the same root; p50
	grants := migrationPolicyFile(t, h, []string{root}, migrationOps,
		[3]string{"migrate_apply", root, digest}, [3]string{"migrate_rollback", root, digest})
	snapshot := func(dir string) string {
		var b strings.Builder
		_ = filepath.WalkDir(dir, func(path string, d os.DirEntry, err error) error {
			if err == nil && !d.IsDir() {
				data, _ := os.ReadFile(path)
				fmt.Fprintf(&b, "%s %q\n", strings.TrimPrefix(path, dir), data)
			}
			return nil
		})
		return b.String()
	}
	before := snapshot(root)
	var viaMCP, rolledMCP map[string]any
	var applied string
	h.mcp(func(client *mcp.ClientSession) {
		viaMCP = callTool(t, client, "migrate_apply", apply)
		applied = snapshot(root)
		if got := callTool(t, client, "migrate_apply", with(apply, "m-again", "", nil)); got["outcome"] != "no_change" {
			t.Errorf("repeat: %v", got)
		}
		got := callTool(t, client, "migrate_rollback", with(apply, "m-unknown", "planId", "mg-"+strings.Repeat("0", 20)))
		if errorCodeOf(got) != "plan_not_found" {
			t.Errorf("p50: %v", got)
		}
		rolledMCP = callTool(t, client, "migrate_rollback", with(apply, "m-rollback", "", nil))
	}, "--context", "operator", "--policy", grants)
	if viaMCP["outcome"] != "succeeded" || rolledMCP["outcome"] != "succeeded" || snapshot(root) != before {
		t.Fatalf("apply and rollback over MCP: %v %v", viaMCP, rolledMCP)
	}
	mcpApply, err := h.record("m-apply")
	if err != nil {
		t.Fatal(err)
	}
	if err := os.RemoveAll(filepath.Join(h.home, ".local", "state")); err != nil {
		t.Fatal(err)
	}
	if code := h.run("migrate", "apply", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json", "--request-id", "c-apply"); code != 0 {
		t.Fatalf("apply: %s", h.stdout.String())
	}
	if got := h.envelope(); comparable(got) != comparable(viaMCP) || snapshot(root) != applied {
		t.Errorf("p47 differs:\n%s\n%s", comparable(got), comparable(viaMCP))
	}
	cliApply, err := h.record("c-apply")
	if err != nil {
		t.Fatal(err)
	}
	if cliApply.GrantID != "cli-c-apply" || mcpApply.GrantID != "g1" || cliApply.PolicyDigest != mcpApply.PolicyDigest ||
		cliApply.State != mcpApply.State || cliApply.LastConfirmedStep != mcpApply.LastConfirmedStep || cliApply.RequestFingerprint != mcpApply.RequestFingerprint {
		t.Errorf("records differ:\n%+v\n%+v", cliApply, mcpApply)
	}
	if code := h.run("migrate", "rollback", "--project", root, "--plan-id", planID, "--digest", digest, "--yes", "--format", "json"); code != 0 {
		t.Fatalf("rollback: %s", h.stdout.String())
	}
	if got := h.envelope(); comparable(got) != comparable(rolledMCP) {
		t.Errorf("p49 differs:\n%s\n%s", comparable(got), comparable(rolledMCP))
	}
}

// TestMigrationProgressNotifications: one notification per record step of progress.mapping (OI-148).
func TestMigrationProgressNotifications(t *testing.T) {
	h := newHarness(t)
	h.engine = engineUp
	root := v0Project(t, h, "c01-minimal")
	if code := h.run("migrate", "preview", "--project", root, "--format", "json"); code != 0 {
		t.Fatalf("preview: %s", h.stdout.String())
	}
	cli := h.envelope()
	planID, digest := cli["data"].(map[string]any)["planId"].(string), cli["inputDigest"].(string)
	policy := migrationPolicyFile(t, h, []string{root}, migrationOps, [3]string{"migrate_apply", root, digest})
	messages := make(chan string, 16)
	h.mcpWith(&mcp.ClientOptions{ProgressNotificationHandler: func(_ context.Context, r *mcp.ProgressNotificationClientRequest) {
		messages <- r.Params.Message
	}}, func(client *mcp.ClientSession) {
		params := &mcp.CallToolParams{Name: "migrate_apply", Arguments: map[string]any{"requestId": "p1", "projectRoot": root, "planId": planID, "expectedInputDigest": digest}}
		params.SetProgressToken("t")
		if _, err := client.CallTool(context.Background(), params); err != nil {
			t.Fatal(err)
		}
		var got []string
		for len(got) < 4 {
			select {
			case m := <-messages:
				got = append(got, m)
			case <-time.After(5 * time.Second):
				t.Fatalf("progress: %v", got)
			}
		}
		if strings.Join(got, " ") != "validated authorized executing inspected" {
			t.Errorf("progress: %v", got)
		}
	}, "--context", "operator", "--policy", policy)
}
