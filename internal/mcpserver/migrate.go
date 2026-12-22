package mcpserver

import (
	"context"
	"encoding/json"
	"path/filepath"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/migrate"
	"github.com/projectious-work/aibox/internal/project"
)

// Migration is what the composition root gives the migrate tools of the operator context: the same use cases as the CLI
// (MG-004). Without it the tools are registered and answer that they cannot run.
type Migration struct {
	// Open builds the service of one call. unavailable is set for a mutating call whose operation record cannot be kept.
	Open func(projectRoot string, mutating bool) (service *migrate.Service, release func(), unavailable *contract.Error, err error)
	// Run runs the use case; a build with the test seams ends the process where the crash seam stops it. Nil runs it.
	Run func(func() contract.Result) contract.Result
	// DecisionsPath is --migration-decisions of mcp serve; no tool input names a decisions file (OI-347).
	DecisionsPath string
}

// migrationInput is the union of the members of the three migrate tools.
type migrationInput struct {
	RequestID           string `json:"requestId"`
	ProjectRoot         string `json:"projectRoot"`
	SourceRoot          string `json:"sourceRoot"`
	DestinationRoot     string `json:"destinationRoot"`
	PlanID              string `json:"planId"`
	ExpectedInputDigest string `json:"expectedInputDigest"`
}

var migrationProps = map[string]string{
	"requestId":           memberSchemas["requestId"],
	"projectRoot":         memberSchemas["projectRoot"],
	"sourceRoot":          memberSchemas["projectRoot"],
	"destinationRoot":     memberSchemas["projectRoot"],
	"planId":              `{"type":"string","pattern":"` + idPatternText + `"}`,
	"expectedInputDigest": memberSchemas["expectedInputDigest"],
}

// migrationTools are the three tools of v0-migration@v1 MG-112; only the operator context registers them.
func (s *Server) migrationTools() []*toolDef {
	approved := []string{"requestId", "projectRoot", "planId", "expectedInputDigest"}
	def := func(op contract.Operation, class string, a *mcp.ToolAnnotations, required, optional []string) *toolDef {
		return &toolDef{name: string(op), ann: a, class: class, output: operationCoreResultSchema, proto: func() any { return &migrationInput{} },
			schema: closedSchema(required, optional, migrationProps, ""),
			run:    func(ctx context.Context, c *call) callResult { return wrapOperation(s.migrateCall(ctx, c, op)) }}
	}
	return []*toolDef{
		def(contract.MigratePreview, "read", ann(true, false, true), []string{"requestId", "projectRoot"}, []string{"sourceRoot", "destinationRoot"}),
		def(contract.MigrateApply, "mutating", ann(false, true, true), approved, nil),
		def(contract.MigrateRollback, "mutating", ann(false, true, true), approved, nil),
	}
}

func notAuthorized(message string) *contract.Error {
	return &contract.Error{Code: "not_authorized", Category: "denied", Message: message, NextAction: "request_authorization"}
}

// migrationPolicy applies the policy checks of LC-080 and LC-081 to the root: they need no read of the project.
func migrationPolicy(policy *lifecycle.Policy, op contract.Operation, root string) *contract.Error {
	switch {
	case policy == nil:
		return notAuthorized("No valid operator policy was loaded.")
	case !policy.Allows(op):
		return notAuthorized("The operator policy does not list this operation.")
	case !policy.RootAllowed(root):
		return notAuthorized("The project root is not under an allowed root of the operator policy.")
	case policy.CheckOutsideProject(root) != nil:
		return notAuthorized("The operator policy file lies inside the project.")
	}
	return nil
}

func (s *Server) migrateCall(ctx context.Context, c *call, op contract.Operation) contract.Result {
	var in migrationInput
	_ = json.Unmarshal(c.args, &in)
	deps := s.deps
	operator, mutating := deps.Operator, op != contract.MigratePreview
	root := in.ProjectRoot
	canonical, err := project.CanonicalRoot(root)
	if filepath.Clean(root) != root || err == nil && canonical != root {
		return contract.InvalidRequestResult(in.RequestID, lifecycle.InitiatorMCP, "The project root is not a canonical absolute path.")
	}
	policy := operator.Config.Policy
	if denied := migrationPolicy(policy, op, root); denied != nil {
		r := contract.NewResult(op, in.RequestID, lifecycle.InitiatorMCP)
		r.Outcome, r.Error = contract.Refused, denied
		return r
	}
	failed := func(e *contract.Error) contract.Result {
		r := contract.NewResult(op, in.RequestID, lifecycle.InitiatorMCP)
		r.Outcome, r.Error = contract.Failed, e
		return r
	}
	if mutating && operator.Unavailable != nil {
		return failed(operator.Unavailable)
	}
	m := operator.Migration
	if m == nil {
		return failed(contract.ReadError(contract.CodeInternalError, "The migration service is not part of this server."))
	}
	service, release, unavailable, err := m.Open(root, mutating)
	if err != nil {
		return failed(contract.ReadError(contract.CodeInternalError, "The migration service cannot be prepared."))
	}
	defer release()
	if unavailable != nil {
		return failed(unavailable)
	}
	limit := operator.ReadLimit
	if mutating {
		limit = operator.MutatingLimit
	}
	if limit > 0 {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, limit)
		defer cancel()
	}
	if c.token != nil && mutating {
		n := 0
		service.Progress = func(step string) {
			n++
			_ = c.session.NotifyProgress(ctx, &mcp.ProgressNotificationParams{ProgressToken: c.token, Progress: float64(n), Message: step})
		}
	}
	meta := migrate.Meta{RequestID: in.RequestID, Initiator: lifecycle.InitiatorMCP}
	authorize := s.authorization(op, meta.RequestID, root, in.ExpectedInputDigest)
	run := m.Run
	if run == nil {
		run = func(f func() contract.Result) contract.Result { return f() }
	}
	return run(func() contract.Result {
		switch op {
		case contract.MigratePreview:
			return service.Preview(ctx, migrate.PreviewRequest{Meta: meta, ProjectRoot: root, SourceRoot: in.SourceRoot,
				DestinationRoot: in.DestinationRoot, DecisionsPath: m.DecisionsPath})
		case contract.MigrateApply:
			return service.Apply(ctx, migrate.ApplyRequest{Meta: meta, ProjectRoot: root, PlanID: in.PlanID,
				ExpectedInputDigest: in.ExpectedInputDigest, DecisionsPath: m.DecisionsPath, Authorize: authorize})
		}
		return service.Rollback(ctx, migrate.RollbackRequest{Meta: meta, ProjectRoot: root, PlanID: in.PlanID,
			ExpectedInputDigest: in.ExpectedInputDigest, Authorize: authorize})
	})
}

// authorization is the grant of the policy loaded at start for the requester, the root, the operation and the input
// digest (MG-081, MG-112). An MCP request is authorized by nothing else (LC-085).
func (s *Server) authorization(op contract.Operation, requestID, root, digest string) migrate.Authorization {
	return func() (string, *contract.Error) {
		operator := s.deps.Operator
		requester := operator.Requester
		if requester == "" {
			requester = operator.Config.Policy.Principal
		}
		grant := operator.Config.Policy.MatchDigestGrant(lifecycle.GrantQuery{
			Requester: requester, ProjectRoot: root, Operation: op, InputDigest: digest, Now: time.Now()})
		if grant == nil {
			return "", notAuthorized("No grant of the operator policy matches this request.")
		}
		s.deps.Logger.Scope(requestID).Emit(logging.Event{Severity: logging.Info, Name: "operation.authorized", Component: "lifecycle",
			Fields: map[string]string{"via": "policy_grant", "grantId": grant.ID, "policyDigest": operator.Config.Policy.Digest}})
		return grant.ID, nil
	}
}
