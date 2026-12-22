package mcpserver

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/google/jsonschema-go/jsonschema"
	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/knowledge"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/logread"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

// Context names of mcp serve --context.
const (
	ContextKnowledge = "knowledge"
	ContextLocal     = "local"
	ContextOperator  = "operator"
)

const (
	invalidInput  = "invalid_input"
	idPattern     = `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`
	slugPattern   = `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`
	versionPatter = `^v[0-9]+$`
)

// toolDef is one tool of a registry: its closed schema, its annotations and
// the function that runs it.
type toolDef struct {
	name     string
	schema   json.RawMessage
	resolved *jsonschema.Resolved
	ann      *mcp.ToolAnnotations
	output   json.RawMessage
	// class is the time class: "read", "mutating" or "none".
	class string
	// proto returns the struct the arguments decode into; a decode error
	// after schema validation (a number such as 1.0 for an integer) is -32602.
	proto func() any
	run   func(ctx context.Context, c *call) callResult
}

// callResult is what a tool produces: the envelope value, which is serialized
// once, and whether the call is an error (isError).
type callResult struct {
	value   any
	isError bool
}

// call is one tool call after validation.
type call struct {
	srv     *Server
	args    json.RawMessage
	token   any
	session *mcp.ServerSession
	tool    string
}

func (s *Server) description(name, context string) string {
	d := descriptions[name]
	if v, ok := d[context]; ok {
		return v
	}
	return d[""]
}

func closedSchema(required, optional []string, props map[string]string, extra string) json.RawMessage {
	var b strings.Builder
	b.WriteString(`{"$schema":"https://json-schema.org/draft/2020-12/schema","type":"object","additionalProperties":false,"properties":{`)
	for i, name := range append(append([]string{}, required...), optional...) {
		if i > 0 {
			b.WriteString(",")
		}
		fmt.Fprintf(&b, "%q:%s", name, props[name])
	}
	b.WriteString(`},"required":[`)
	for i, name := range required {
		if i > 0 {
			b.WriteString(",")
		}
		fmt.Fprintf(&b, "%q", name)
	}
	b.WriteString("]" + extra + "}")
	return json.RawMessage(b.String())
}

var knowledgeProps = map[string]string{
	"topic":    `{"type":"string","pattern":"` + slugPattern + `","maxLength":64}`,
	"template": `{"type":"string","pattern":"` + slugPattern + `","maxLength":64}`,
	"version":  `{"type":"string","pattern":"` + versionPatter + `","default":"v1"}`,
}

// refreshProps are the members of refresh_workspace (refresh.request: scope
// tmux or all, no theme and no mode; the layout is a name, never a path).
var refreshProps = map[string]string{
	"requestId":           memberSchemas["requestId"],
	"projectRoot":         memberSchemas["projectRoot"],
	"configPath":          memberSchemas["configPath"],
	"scope":               `{"enum":["tmux","all"]}`,
	"layout":              `{"type":"string","pattern":"^[a-z][a-z0-9-]{0,31}$"}`,
	"expectedInputDigest": memberSchemas["expectedInputDigest"],
	"operationId":         memberSchemas["operationId"],
}

// checkProps are the members of check_workspace (doctor@v3 request).
var checkProps = map[string]string{
	"requestId":           memberSchemas["requestId"],
	"projectRoot":         memberSchemas["projectRoot"],
	"configPath":          memberSchemas["configPath"],
	"expectedInputDigest": memberSchemas["expectedInputDigest"],
	"checks":              memberSchemas["checks"],
	"offline":             memberSchemas["offline"],
}

func logProps(source string, operator bool) map[string]string {
	p := map[string]string{
		"requestId":           memberSchemas["requestId"],
		"projectRoot":         memberSchemas["projectRoot"],
		"configPath":          memberSchemas["configPath"],
		"source":              `{"enum":[` + source + `]}`,
		"tailLines":           `{"type":"integer","minimum":1,"maximum":1000}`,
		"expectedInputDigest": memberSchemas["expectedInputDigest"],
		"since":               `{"type":"string","format":"date-time"}`,
		"runtimeContext":      memberSchemas["runtimeContext"],
		"resourceId":          memberSchemas["resourceId"],
	}
	return p
}

func ann(readOnly, destructive, idempotent bool) *mcp.ToolAnnotations {
	closed, d := false, destructive
	return &mcp.ToolAnnotations{ReadOnlyHint: readOnly, DestructiveHint: &d, IdempotentHint: idempotent, OpenWorldHint: &closed}
}

// toolsFor builds the fixed registry of a context (registry.fixed).
func (s *Server) toolsFor(contextName string) ([]*toolDef, error) {
	var defs []*toolDef
	knowledgeSchema := s.store.SchemaText("knowledge-result")
	defs = append(defs,
		&toolDef{name: "get_guide", schema: closedSchema([]string{"topic"}, []string{"version"}, knowledgeProps, ""), ann: ann(true, false, true),
			output: knowledgeSchema, class: "none", run: s.getGuide, proto: func() any { return &knowledgeInput{} }},
		&toolDef{name: "get_template", schema: closedSchema([]string{"template"}, []string{"version"}, knowledgeProps, ""), ann: ann(true, false, true),
			output: knowledgeSchema, class: "none", run: s.getTemplate, proto: func() any { return &knowledgeInput{} }})
	switch contextName {
	case ContextLocal:
		defs = append(defs,
			&toolDef{name: "check_workspace", ann: ann(true, false, true), output: s.checkOutput(), class: "read", run: s.checkWorkspace, proto: func() any { return &checkInput{} },
				schema: closedSchema([]string{"requestId", "projectRoot"}, []string{"checks", "configPath", "expectedInputDigest", "offline"}, checkProps, "")},
			&toolDef{name: "inspect_workspace", schema: inspectWorkspaceSchema, ann: &mcp.ToolAnnotations{ReadOnlyHint: true, DestructiveHint: boolPtr(false), OpenWorldHint: boolPtr(false)},
				output: workspaceResultSchema, class: "read", run: s.inspectWorkspace, proto: func() any { return &InspectWorkspaceInput{} }},
			&toolDef{name: "read_logs", ann: ann(true, false, true), output: s.store.SchemaText("read-logs-result"), class: "read", run: s.readLogsLocal, proto: func() any { return &logsInput{} },
				schema: closedSchema([]string{"requestId", "projectRoot", "source", "tailLines"}, []string{"configPath", "expectedInputDigest", "since"}, logProps(`"aibox","session"`, false), "")},
			&toolDef{name: "inspect_operation", ann: ann(true, false, true), output: localResultSchema, class: "read", run: s.inspectOperationLocal, proto: func() any { return &localOperationInput{} },
				schema: closedSchema([]string{"requestId", "projectRoot", "operationId"}, nil, refreshProps, "")},
			&toolDef{name: "refresh_workspace", ann: ann(false, false, true), output: localResultSchema, class: "mutating", run: s.refreshWorkspace, proto: func() any { return &localOperationInput{} },
				schema: closedSchema([]string{"requestId", "projectRoot", "scope", "expectedInputDigest"}, []string{"configPath", "layout"}, refreshProps, "")})
	case ContextOperator:
		for _, t := range operatorTools {
			t := t
			def := &toolDef{name: t.name, schema: t.inputSchema(), ann: t.tool().Annotations, class: "mutating", output: lifecycleResultSchema, proto: func() any { return &OperatorInput{} },
				run: func(ctx context.Context, c *call) callResult { return s.operatorCall(ctx, c, t) }}
			if t.readOnly {
				def.class = "read"
			}
			if t.operation == contract.CheckEnvironment {
				def.output = s.checkOutput()
			}
			defs = append(defs, def)
		}
		defs = append(defs, &toolDef{name: "read_logs", ann: ann(true, false, true), output: s.store.SchemaText("read-logs-result"), class: "read", run: s.readLogsOperator, proto: func() any { return &logsInput{} },
			schema: closedSchema([]string{"requestId", "projectRoot", "source", "tailLines", "runtimeContext", "resourceId"}, []string{"configPath", "expectedInputDigest", "since"}, logProps(`"runtime"`, true), "")})
		defs = append(defs, s.migrationTools()...)
	}
	for _, d := range defs {
		var sc jsonschema.Schema
		if err := json.Unmarshal(d.schema, &sc); err != nil {
			return nil, fmt.Errorf("tool %s: %w", d.name, err)
		}
		rs, err := sc.Resolve(nil)
		if err != nil {
			return nil, fmt.Errorf("tool %s: %w", d.name, err)
		}
		d.resolved = rs
	}
	sort.Slice(defs, func(i, j int) bool { return defs[i].name < defs[j].name })
	return defs, nil
}

func boolPtr(b bool) *bool { return &b }

func protocolError(code int64, message string) error {
	data, _ := json.Marshal(map[string]string{"code": invalidInput})
	return &jsonrpc.Error{Code: code, Message: message, Data: data}
}

// validate checks the arguments against the closed schema; a violation is
// the protocol error -32602 with data.code invalid_input (OI-014), never a
// tool result.
func (d *toolDef) validate(raw json.RawMessage) error {
	var args any = map[string]any{}
	if len(raw) > 0 && string(raw) != "null" {
		if err := json.Unmarshal(raw, &args); err != nil {
			return protocolError(-32602, "the arguments are not a JSON object")
		}
	}
	if err := d.resolved.Validate(args); err != nil {
		return protocolError(-32602, "the arguments do not match the input schema of "+d.name)
	}
	if d.proto != nil {
		if err := json.Unmarshal(raw, d.proto()); err != nil {
			return protocolError(-32602, "the arguments do not match the input schema of "+d.name)
		}
	}
	if obj, ok := args.(map[string]any); ok {
		if since, ok := obj["since"].(string); ok {
			if _, err := time.Parse(time.RFC3339Nano, since); err != nil {
				return protocolError(-32602, "since is not an RFC 3339 date-time")
			}
		}
	}
	return nil
}

// ---- serialization

// compact is the single compact, non-HTML-escaping serialization of an envelope.
func compact(v any) []byte { return logread.Compact(v) }

// serialize makes the CallToolResult: the same bytes are the structuredContent
// and content[0].text. Where the message would exceed 1 MiB, data and warnings
// are removed (protocol.messageLimit.outbound).
func serialize(res callResult) *mcp.CallToolResult {
	return serializeWithin(res, MaxLineBytes-4096)
}

// serializeWithin is serialize with an explicit budget for the whole message.
func serializeWithin(res callResult, budget int) *mcp.CallToolResult {
	body := compact(res.value)
	if wireBytes(body) > budget {
		switch v := res.value.(type) {
		case contract.Result:
			v.Data, v.Warnings = nil, []string{}
			// A mutation with effects keeps its outcome (LC-161); a read with
			// no effect becomes failed with internal_error.
			if !mutatingOperation(v.Operation) && (v.Outcome == contract.Succeeded || v.Outcome == contract.NoChange) {
				v.Outcome, v.Error = contract.Failed, contract.ReadError(contract.CodeInternalError, "The result was too large for one message and was dropped.")
				res.isError = true
			}
			body = compact(v)
		case knowledge.Result:
			v.Data, v.Warnings = nil, []string{}
			v.Outcome = "failed"
			v.Error = failedKnowledge(v.Kind, "The result was too large for one message and was dropped; this is a limit of the server, not an error of the request.").Error
			res.isError = true
			body = compact(v)
		}
	}
	return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: string(body)}}, StructuredContent: json.RawMessage(body), IsError: res.isError}
}

// wireBytes is the size of the tools/call response that carries the body twice:
// as structuredContent and as the JSON string of content[0].text.
func wireBytes(body []byte) int {
	var text bytes.Buffer
	enc := json.NewEncoder(&text)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(string(body))
	return len(body) + text.Len() + 256
}

func mutatingOperation(op contract.Operation) bool {
	switch op {
	case contract.BuildEnvironment, contract.StartEnvironment, contract.StopEnvironment, contract.RemoveEnvironment, contract.RebuildEnvironment, contract.RefreshWorkspace,
		contract.MigrateApply, contract.MigrateRollback:
		return true
	}
	return false
}

func operationFailed(r contract.Result) bool {
	return r.Outcome != contract.Succeeded && r.Outcome != contract.NoChange
}

func wrapOperation(r contract.Result) callResult {
	return callResult{value: r, isError: operationFailed(r)}
}

// ---- the tools

type knowledgeInput struct {
	Topic    string `json:"topic"`
	Template string `json:"template"`
	Version  string `json:"version"`
}

func (s *Server) getGuide(_ context.Context, c *call) callResult {
	var in knowledgeInput
	_ = json.Unmarshal(c.args, &in)
	r := s.cleanKnowledge(s.store.GetGuide(in.Topic, in.Version))
	s.toolEvent("get_guide", in.Topic, r)
	return callResult{value: r, isError: r.Failed()}
}

func (s *Server) getTemplate(_ context.Context, c *call) callResult {
	var in knowledgeInput
	_ = json.Unmarshal(c.args, &in)
	r := s.cleanKnowledge(s.store.GetTemplate(in.Template, in.Version))
	s.toolEvent("get_template", in.Template, r)
	return callResult{value: r, isError: r.Failed()}
}

func (s *Server) inspectWorkspace(ctx context.Context, c *call) callResult {
	var in InspectWorkspaceInput
	_ = json.Unmarshal(c.args, &in)
	return wrapOperation(s.deps.inspect(ctx, in))
}

type logsInput struct {
	RequestID           string `json:"requestId"`
	ProjectRoot         string `json:"projectRoot"`
	ConfigPath          string `json:"configPath"`
	Source              string `json:"source"`
	TailLines           int    `json:"tailLines"`
	ExpectedInputDigest string `json:"expectedInputDigest"`
	Since               string `json:"since"`
	RuntimeContext      string `json:"runtimeContext"`
	ResourceID          string `json:"resourceId"`
}

func (s *Server) readLogsLocal(ctx context.Context, c *call) callResult {
	var in logsInput
	_ = json.Unmarshal(c.args, &in)
	deps := s.deps
	invalid := func(msg string) callResult {
		return wrapOperation(contract.InvalidRequestResult(in.RequestID, "mcp", msg))
	}
	if filepath.Clean(in.ProjectRoot) != in.ProjectRoot {
		return invalid("The project root is not a canonical absolute path.")
	}
	scope := deps.Logger.Scope(in.RequestID)
	resolved, rejection := deps.Settings.Resolve(settings.ReadProject(in.ProjectRoot))
	if rejection != nil {
		scope.EmitStderr(logging.RejectedEvent(rejection.Fields()))
		return invalid("the settings were rejected: " + string(rejection.Reason))
	}
	logs := deps.Logs
	if logs.Health == nil {
		logs.Health = deps.Workspace.Health
	}
	if logs.Redactor == nil {
		logs.Redactor = deps.Workspace.Redactor
	}
	logs.Paths = deps.Settings.Paths()
	return wrapOperation(logs.ReadAibox(ctx, resolved, usecase.ReadLogsRequest{
		RequestID: in.RequestID, Initiator: "mcp", ProjectRoot: in.ProjectRoot, Tail: in.TailLines, Since: in.Since,
		ExpectedInputDigest: in.ExpectedInputDigest, Source: in.Source}, scope))
}

// localOperationInput is the input of refresh_workspace and of the local inspect_operation.
type localOperationInput struct {
	RequestID           string `json:"requestId"`
	ProjectRoot         string `json:"projectRoot"`
	ConfigPath          string `json:"configPath"`
	Scope               string `json:"scope"`
	Layout              string `json:"layout"`
	ExpectedInputDigest string `json:"expectedInputDigest"`
	OperationID         string `json:"operationId"`
}

// localProject resolves the settings of the project of a local call; a
// non-canonical root is invalid_request, as for read_logs.
func (s *Server) localProject(in localOperationInput) (*settings.Resolved, *logging.Scope, *callResult) {
	scope := s.deps.Logger.Scope(in.RequestID)
	if filepath.Clean(in.ProjectRoot) != in.ProjectRoot {
		r := wrapOperation(contract.InvalidRequestResult(in.RequestID, "mcp", "The project root is not a canonical absolute path."))
		return nil, scope, &r
	}
	resolved, rejection := s.deps.Settings.Resolve(settings.ReadProject(in.ProjectRoot))
	if rejection != nil {
		scope.EmitStderr(logging.RejectedEvent(rejection.Fields()))
		r := wrapOperation(contract.InvalidRequestResult(in.RequestID, "mcp", "the settings were rejected: "+string(rejection.Reason)))
		return nil, scope, &r
	}
	return resolved, scope, nil
}

func (s *Server) refreshWorkspace(ctx context.Context, c *call) callResult {
	var in localOperationInput
	_ = json.Unmarshal(c.args, &in)
	resolved, scope, failed := s.localProject(in)
	if failed != nil {
		return *failed
	}
	return wrapOperation(s.deps.refreshPort().Refresh(ctx, resolved, refresh.Request{
		RequestID: in.RequestID, Initiator: "mcp", ProjectRoot: in.ProjectRoot, ConfigPath: in.ConfigPath,
		Scope: in.Scope, Layout: in.Layout, ExpectedInputDigest: in.ExpectedInputDigest}, scope))
}

func (s *Server) inspectOperationLocal(ctx context.Context, c *call) callResult {
	var in localOperationInput
	_ = json.Unmarshal(c.args, &in)
	resolved, scope, failed := s.localProject(in)
	if failed != nil {
		return *failed
	}
	return wrapOperation(s.deps.refreshPort().InspectOperation(ctx, resolved, refresh.InspectRequest{
		RequestID: in.RequestID, Initiator: "mcp", ProjectRoot: in.ProjectRoot, ConfigPath: in.ConfigPath, OperationID: in.OperationID}, scope))
}

func (s *Server) readLogsOperator(ctx context.Context, c *call) callResult {
	var in logsInput
	_ = json.Unmarshal(c.args, &in)
	op := s.deps.Operator
	cfg := op.Config
	cfg.Events = s.deps.Logger.Scope(in.RequestID)
	if cfg.Redactor == nil {
		cfg.Redactor = s.deps.Workspace.Redactor
	}
	return wrapOperation(*lifecycle.New(cfg).Execute(ctx, lifecycle.Request{
		Operation: contract.ReadLogs, RequestID: in.RequestID, Initiator: lifecycle.InitiatorMCP, Requester: op.Requester,
		ProjectRoot: in.ProjectRoot, ConfigPath: in.ConfigPath, RuntimeContext: in.RuntimeContext, ResourceID: in.ResourceID,
		ExpectedInputDigest: in.ExpectedInputDigest, LogTail: in.TailLines, LogSince: in.Since}))
}

func (s *Server) operatorCall(ctx context.Context, c *call, t operatorTool) callResult {
	var in OperatorInput
	_ = json.Unmarshal(c.args, &in)
	deps := s.deps
	if c.token != nil && isMutating(t) {
		n := 0
		deps = deps.withProgress(func(message string) {
			n++
			_ = c.session.NotifyProgress(ctx, &mcp.ProgressNotificationParams{ProgressToken: c.token, Progress: float64(n), Message: message})
		})
	}
	return wrapOperation(deps.call(ctx, t, in))
}

func isMutating(t operatorTool) bool { return !t.readOnly }

// toolEvent is tool.knowledge: the tool, the topic or template it named, the outcome.
func (s *Server) toolEvent(tool, id string, r knowledge.Result) {
	outcome := "succeeded"
	if r.Failed() {
		outcome = "failed"
	}
	s.knowledgeEvent(logging.Debug, "tool.knowledge", map[string]string{"tool": tool, "id": s.bound(id, 128), "outcome": outcome})
}

// cleanKnowledge redacts and bounds the message of a failed knowledge result,
// which echoes the ID that the client sent (OI-250, OI-255).
func (s *Server) cleanKnowledge(r knowledge.Result) knowledge.Result {
	if r.Error != nil {
		e := *r.Error
		e.Message = s.bound(e.Message, 1024)
		r.Error = &e
	}
	return r
}

// refusingPort is the refresh port of a server built without the terminal
// workspace service; it changes nothing and says so.
type refusingPort struct{}

func (refusingPort) Refresh(_ context.Context, _ *settings.Resolved, request refresh.Request, _ usecase.Events) contract.Result {
	result := contract.NewResult(contract.RefreshWorkspace, request.RequestID, request.Initiator)
	result.Outcome = contract.Refused
	result.Error = &contract.Error{Code: "unsupported_definition", Category: "incompatible", Message: "the terminal workspace service is not part of this server", NextAction: "edit_configuration"}
	return result
}

func (refusingPort) InspectOperation(_ context.Context, _ *settings.Resolved, request refresh.InspectRequest, _ usecase.Events) contract.Result {
	result := contract.NewResult(contract.InspectOperation, request.RequestID, request.Initiator)
	result.Outcome = contract.Failed
	result.Error = &contract.Error{Code: "unknown_operation", Category: "invalid_input", Message: "no local operation record with this ID for this project root", NextAction: "none"}
	return result
}

// checkInput is the input of check_workspace.
type checkInput struct {
	RequestID           string   `json:"requestId"`
	ProjectRoot         string   `json:"projectRoot"`
	ConfigPath          string   `json:"configPath"`
	ExpectedInputDigest string   `json:"expectedInputDigest"`
	Checks              []string `json:"checks"`
	Offline             *bool    `json:"offline"`
}

// checkWorkspace is check_workspace: the same use case as aibox doctor --context local.
func (s *Server) checkWorkspace(ctx context.Context, c *call) callResult {
	var in checkInput
	_ = json.Unmarshal(c.args, &in)
	scope := s.deps.Logger.Scope(in.RequestID)
	if filepath.Clean(in.ProjectRoot) != in.ProjectRoot {
		return wrapOperation(contract.InvalidRequestResult(in.RequestID, "mcp", "The project root is not a canonical absolute path."))
	}
	diagnostic := s.deps.Settings.ResolveDiagnostic(settings.ReadProject(in.ProjectRoot))
	if diagnostic.Fatal != nil {
		scope.EmitStderr(logging.RejectedEvent(diagnostic.Fatal.Fields()))
		return wrapOperation(contract.InvalidRequestResult(in.RequestID, "mcp", "the settings were rejected: "+string(diagnostic.Fatal.Reason)))
	}
	online := in.Offline != nil && !*in.Offline || in.Offline == nil && !diagnostic.Resolved.Flag(settings.DiagnosticsOffline)
	d := usecase.Doctor{Health: s.deps.Workspace.Health, Redactor: s.deps.Workspace.Redactor}
	return wrapOperation(d.CheckWorkspace(ctx, diagnostic, usecase.CheckRequest{
		RequestID: in.RequestID, Initiator: "mcp", ProjectRoot: in.ProjectRoot, CanonicalOnly: true, ConfigPath: in.ConfigPath,
		Checks: in.Checks, Online: online, ExpectedInputDigest: in.ExpectedInputDigest}, scope))
}

// checkOutput is the outputSchema of the two check tools.
func (s *Server) checkOutput() []byte {
	if out, err := checkResultSchema(s.store.SchemaText("check-result")); err == nil {
		return out
	}
	return operationCoreResultSchema
}
