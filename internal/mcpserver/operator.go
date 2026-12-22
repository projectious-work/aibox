package mcpserver

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor/seam"
	"github.com/projectious-work/aibox/internal/doctorfacts"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
)

// Operator is the fixed configuration of the operator context of mcp serve
// (environment-lifecycle@v2 mcp). The policy is loaded once, at start, into
// Config; no tool input changes it and no tool approves, grants or edits it
// (LC-085). The adapter never sets Request.Confirm: an MCP request is
// authorized only by a policy grant.
type Operator struct {
	// Config is the shared lifecycle configuration without Events; each call
	// adds the event scope of its request ID.
	Config lifecycle.Config
	// Requester is --requester; empty means the policy principal.
	Requester string
	// Unavailable is set where no record store can be opened; every tool then
	// fails with operation_record_unavailable.
	Unavailable *contract.Error
	// ReadLimit and MutatingLimit are the time limits of the two operation classes.
	ReadLimit, MutatingLimit time.Duration
	// Migration runs the three migrate tools.
	Migration *Migration
}

// OperatorInput is the union of the members of the lifecycle tools of the operator context. The
// schema of each tool is closed and lists only its own members, so the
// server rejects any other member before the handler runs. Pointers tell an
// absent member from false.
type OperatorInput struct {
	RequestID             string `json:"requestId"`
	ProjectRoot           string `json:"projectRoot"`
	ConfigPath            string `json:"configPath,omitempty"`
	ExpectedInputDigest   string `json:"expectedInputDigest,omitempty"`
	RuntimeContext        string `json:"runtimeContext,omitempty"`
	ResourceID            string `json:"resourceId,omitempty"`
	AcknowledgeDisruption bool   `json:"acknowledgeDisruption,omitempty"`
	FrozenLockfile        *bool  `json:"frozenLockfile,omitempty"`
	NoCache               bool   `json:"noCache,omitempty"`
	PurgeHome             bool   `json:"purgeHome,omitempty"`
	HomeVolume            string `json:"homeVolume,omitempty"`
	EffectiveConfig       bool   `json:"effectiveConfig,omitempty"`
	OperationID           string `json:"operationId,omitempty"`
	// Checks and Offline are the members of check_environment (doctor@v3).
	Checks  []string `json:"checks,omitempty"`
	Offline *bool    `json:"offline,omitempty"`
}

// operatorTool is one row of mcp.tools.
type operatorTool struct {
	name        string
	operation   contract.Operation
	description string
	readOnly    bool
	destructive bool
	idempotent  bool
	// openWorld is true for the one tool that may read a registry (check_environment).
	openWorld bool
	required  []string
	optional  []string
}

const (
	idPatternText     = `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`
	digestPatternText = `^sha256:[0-9a-f]{64}$`
	homeVolumePattern = `^aibox-home-[0-9a-v]{52}$`
)

// operatorTools are the lifecycle tools of the operator context, in the order of
// interfaces.json mcp.contexts.operator.
var operatorTools = []operatorTool{
	{name: "build_environment", operation: contract.BuildEnvironment,
		description: "Build the exact Dev Container environment of a project through the native Dev Container CLI.",
		required:    []string{"requestId", "projectRoot", "expectedInputDigest", "runtimeContext"},
		optional:    []string{"configPath", "frozenLockfile", "noCache"}},
	{name: "start_environment", operation: contract.StartEnvironment, idempotent: true,
		description: "Create or start the exact Dev Container environment of a project through the native Dev Container CLI.",
		required:    []string{"requestId", "projectRoot", "expectedInputDigest", "runtimeContext"},
		optional:    []string{"configPath", "frozenLockfile"}},
	{name: "stop_environment", operation: contract.StopEnvironment, idempotent: true,
		description: "Stop the exact container of an environment; nothing is removed.",
		required:    []string{"requestId", "projectRoot", "expectedInputDigest", "runtimeContext", "resourceId"},
		optional:    []string{"configPath"}},
	{name: "remove_environment", operation: contract.RemoveEnvironment, destructive: true, idempotent: true,
		description: "Remove the exact container of an environment; the home volume and images are kept unless purgeHome with homeVolume names the proven home volume. A policy grant is required.",
		required:    []string{"requestId", "projectRoot", "expectedInputDigest", "runtimeContext", "resourceId", "acknowledgeDisruption"},
		optional:    []string{"configPath", "purgeHome", "homeVolume"}},
	{name: "rebuild_environment", operation: contract.RebuildEnvironment, destructive: true,
		description: "Replace the exact container of an environment by a newly built one. A policy grant is required.",
		required:    []string{"requestId", "projectRoot", "expectedInputDigest", "runtimeContext", "resourceId", "acknowledgeDisruption"},
		optional:    []string{"configPath", "frozenLockfile", "noCache"}},
	{name: "inspect_environment", operation: contract.InspectEnvironment, readOnly: true, idempotent: true,
		description: "Read the state of an environment: its resources, input digest and retained data. It starts no operation.",
		required:    []string{"requestId", "projectRoot", "runtimeContext"},
		optional:    []string{"configPath", "expectedInputDigest", "resourceId", "effectiveConfig"}},
	{name: "check_environment", operation: contract.CheckEnvironment, readOnly: true, idempotent: true, openWorld: true,
		description: "Run the read-only checks of one project and its environment through the operator context and return their findings; findings are data, the call changes nothing.",
		required:    []string{"requestId", "projectRoot", "runtimeContext"},
		optional:    []string{"checks", "configPath", "expectedInputDigest", "offline"}},
	{name: "inspect_operation", operation: contract.InspectOperation, readOnly: true, idempotent: true,
		description: "Read a durable operation record of a project by its operation ID.",
		required:    []string{"requestId", "projectRoot", "operationId"}},
}

// memberSchemas are the property schemas of the members of the request
// (schemas/operation-request.schema.json and LC-318).
var memberSchemas = map[string]string{
	"requestId":             `{"type":"string","pattern":"` + idPatternText + `"}`,
	"projectRoot":           `{"type":"string","pattern":"^/","maxLength":4096}`,
	"configPath":            `{"type":"string","pattern":"^/","maxLength":4096}`,
	"expectedInputDigest":   `{"type":"string","pattern":"` + digestPatternText + `"}`,
	"runtimeContext":        `{"type":"string","pattern":"` + idPatternText + `"}`,
	"resourceId":            `{"type":"string","pattern":"` + idPatternText + `"}`,
	"acknowledgeDisruption": `{"const":true}`,
	"frozenLockfile":        `{"type":"boolean","default":true}`,
	"noCache":               `{"type":"boolean","default":false}`,
	"purgeHome":             `{"const":true}`,
	"homeVolume":            `{"type":"string","pattern":"` + homeVolumePattern + `"}`,
	"effectiveConfig":       `{"type":"boolean","default":false}`,
	"operationId":           `{"type":"string","pattern":"` + idPatternText + `"}`,
	"checks":                `{"type":"array","items":{"type":"string","pattern":"` + idPatternText + `"},"maxItems":64}`,
	"offline":               `{"type":"boolean"}`,
}

// inputSchema is the closed object schema of one tool; remove_environment
// requires purgeHome and homeVolume together (LC-318).
func (t operatorTool) inputSchema() json.RawMessage {
	var b strings.Builder
	b.WriteString(`{"$schema":"https://json-schema.org/draft/2020-12/schema","type":"object","additionalProperties":false,"properties":{`)
	for i, name := range append(append([]string{}, t.required...), t.optional...) {
		if i > 0 {
			b.WriteString(",")
		}
		fmt.Fprintf(&b, "%q:%s", name, memberSchemas[name])
	}
	b.WriteString(`},"required":[`)
	for i, name := range t.required {
		if i > 0 {
			b.WriteString(",")
		}
		fmt.Fprintf(&b, "%q", name)
	}
	b.WriteString("]")
	if t.name == "remove_environment" {
		b.WriteString(`,"dependentRequired":{"purgeHome":["homeVolume"],"homeVolume":["purgeHome"]}`)
	}
	b.WriteString("}")
	return json.RawMessage(b.String())
}

func (t operatorTool) tool() *mcp.Tool {
	openWorld := t.openWorld // closedWorld: every tool but check_environment acts only on the policy runtime
	destructive := t.destructive
	return &mcp.Tool{
		Name: t.name, Description: t.description, InputSchema: t.inputSchema(),
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: t.readOnly, DestructiveHint: &destructive,
			IdempotentHint: t.idempotent, OpenWorldHint: &openWorld},
	}
}

// request maps the input of a tool to the one request of the use cases. It
// sets the initiator and the requester and never a confirmation (LC-085).
func (op *Operator) request(t operatorTool, in OperatorInput) lifecycle.Request {
	frozen := true
	if in.FrozenLockfile != nil {
		frozen = *in.FrozenLockfile
	}
	return lifecycle.Request{
		Operation: t.operation, RequestID: in.RequestID, Initiator: lifecycle.InitiatorMCP, Requester: op.Requester,
		ProjectRoot: in.ProjectRoot, ConfigPath: in.ConfigPath, RuntimeContext: in.RuntimeContext,
		ExpectedInputDigest: in.ExpectedInputDigest, ResourceID: in.ResourceID,
		FrozenLockfile: frozen, NoCache: in.NoCache, AcknowledgeDisruption: in.AcknowledgeDisruption,
		PurgeHome: in.PurgeHome, HomeVolume: in.HomeVolume, EffectiveConfig: in.EffectiveConfig, OperationID: in.OperationID,
		Checks: in.Checks,
	}
}

// call runs one tool call with the event scope and the time limit of its class.
func (deps Dependencies) call(ctx context.Context, t operatorTool, in OperatorInput) contract.Result {
	op := deps.Operator
	if op.Unavailable != nil && op.Config.Policy != nil { // without a valid policy the answer is not_authorized (OI-042)
		result := contract.NewResult(t.operation, in.RequestID, lifecycle.InitiatorMCP)
		result.Outcome, result.Error = contract.Failed, op.Unavailable
		return result
	}
	if in.EffectiveConfig {
		// interfaces.json mcp.tools inspect_environment note.
		return contract.InvalidRequestResult(in.RequestID, lifecycle.InitiatorMCP,
			"effectiveConfig true is not available for inspect_environment; use inspect_workspace.")
	}
	limit := op.MutatingLimit
	if t.readOnly {
		limit = op.ReadLimit
	}
	if limit > 0 {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, limit)
		defer cancel()
	}
	cfg := op.Config
	cfg.Events = deps.Logger.Scope(in.RequestID)
	request := op.request(t, in)
	if t.operation == contract.CheckEnvironment {
		// doctor@v3 DR-062: the settings resolve diagnostically; a defect of a layer is a finding.
		redactor := deps.Workspace.Redactor
		if redactor == nil {
			redactor = redact.New(nil, "")
		}
		diagnostic := deps.Settings.ResolveDiagnostic(settings.ReadProject(in.ProjectRoot))
		if diagnostic.Fatal != nil {
			return contract.InvalidRequestResult(in.RequestID, lifecycle.InitiatorMCP, "the settings were rejected: "+string(diagnostic.Fatal.Reason))
		}
		request.DoctorSettings = doctorfacts.SettingsOf(diagnostic, redactor, in.ProjectRoot)
		request.Online = in.Offline != nil && !*in.Offline || in.Offline == nil && !diagnostic.Resolved.Flag(settings.DiagnosticsOffline)
		cfg.Redactor, cfg.Clock = redactor, seam.Now
		cfg.Registry = doctorfacts.Registry{HostOverride: seam.RegistryHost(), Roots: seam.Roots()}.States
	}
	return *lifecycle.New(cfg).Execute(ctx, request)
}
