// Package refresh is the RefreshWorkspace and local InspectOperation use
// case of terminal-workspace@v1 (TW-190 to TW-199, TW-220 to TW-233). The
// adapters (CLI command refresh, MCP tool refresh_workspace, CLI command
// operation status --context local, MCP tool inspect_operation in the
// context local) depend only on the Port below.
package refresh

import (
	"context"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/usecase"
)

// Request is the normalized request of refresh_workspace in the context local.
type Request struct {
	RequestID, Initiator string
	// ProjectRoot is the canonical project root; ConfigPath is the optional
	// absolute definition path (empty: discovered as inspect_workspace does).
	ProjectRoot, ConfigPath string
	// Scope is "tmux" or "all" (the adapters reject "theme" before this point).
	Scope string
	// Layout is the invocation-only layout override (empty: not given).
	Layout string
	// ExpectedInputDigest is empty on the CLI when the flag is absent.
	ExpectedInputDigest string
}

// InspectRequest is the normalized request of the local inspect_operation.
type InspectRequest struct {
	RequestID, Initiator string
	ProjectRoot          string
	ConfigPath           string
	OperationID          string
}

// Port is what the adapters call. Both methods return a complete result
// valid against schemas/local-operation-result.schema.json of
// terminal-workspace@v1; the adapter renders or serializes it.
type Port interface {
	Refresh(ctx context.Context, resolved *settings.Resolved, request Request, events usecase.Events) contract.Result
	InspectOperation(ctx context.Context, resolved *settings.Resolved, request InspectRequest, events usecase.Events) contract.Result
}
