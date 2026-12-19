package refresh

import (
	"context"
	"os"
	"path/filepath"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/inspection"
	"github.com/projectious-work/aibox/internal/logging"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"github.com/projectious-work/aibox/internal/usecase"
)

// FeatureVersion is the version of the Feature workspace/terminal that this
// executable belongs to (interfaces.json delivery.feature.featureVersion);
// the marker must name it (TW-019).
const FeatureVersion = "1.1.0"

// Deps are the ports and fixed paths of the use case. The zero value of
// every member has a production default (NewService).
type Deps struct {
	// Home is the actual user home; ConfigHome is $XDG_CONFIG_HOME (default
	// $HOME/.config); StateHome is $XDG_STATE_HOME (default
	// $HOME/.local/state). They are inputs of refresh only (TW-004 applies to
	// the helpers).
	Home, ConfigHome, StateHome string
	// FeatureVersion is the running executable's Feature version.
	FeatureVersion string
	// Marker is the path of the marker file; default
	// <seam.MarkerRoot()>/terminal/feature.json (TW-019).
	Marker string
	// Tmux is the tmux executable (seam.TmuxBinary()).
	Tmux string
	// Socket is the tmux socket of the workspace ($HOME/.tmux/aibox.sock).
	Socket string
	// Runner runs child processes as argument vectors.
	Runner Runner
	// Observe reads the installed value of a marker item (TW-020).
	Observe Observer
	// Inspect is the read-only workspace inspection (inspection.Workspace).
	Inspect usecase.Inspector
	// Health reports the log file sink state.
	Health usecase.SinkHealth
	// ThemeMarker is the path of the theme marker; default <seam.MarkerRoot()>/theme/feature.json (TW-281).
	ThemeMarker string
	// PreviewRoot replaces /usr/local/share/aibox for the marker and the assets of the preview Feature (default seam.PreviewRoot()).
	PreviewRoot string
	// AssetOwner is the user ID that must own the preview assets (default seam.AssetOwner(), root).
	AssetOwner *int
	// Now is the clock (seam.Now()).
	Now func() time.Time
	// LockWait overrides execution.lockWaitSeconds where positive.
	LockWait time.Duration
}

// Service is the Port implementation.
type Service struct {
	d Deps
	// events receives the log events of the refresh in progress (set by Refresh).
	events usecase.Events
}

// note emits an informational log event of the refresh in progress.
func (s *Service) note(name string, fields map[string]string) {
	if s.events == nil {
		return
	}
	e := member(name, logging.Info, contract.RefreshWorkspace, "")
	e.Fields = fields
	s.events.Emit(e)
}

var _ Port = (*Service)(nil)

type noHealth struct{}

func (noHealth) FileSinkFailed() bool { return false }

// NewService fills every unset dependency with its production value.
func NewService(d Deps) *Service {
	if d.Home == "" {
		if home, err := os.UserHomeDir(); err == nil {
			d.Home = home
		}
	}
	if d.ConfigHome == "" {
		d.ConfigHome = filepath.Join(d.Home, ".config")
		if env := os.Getenv("XDG_CONFIG_HOME"); filepath.IsAbs(env) {
			d.ConfigHome = env
		}
	}
	if d.StateHome == "" {
		d.StateHome = filepath.Join(d.Home, ".local", "state")
		if env := os.Getenv("XDG_STATE_HOME"); filepath.IsAbs(env) {
			d.StateHome = env
		}
	}
	if d.FeatureVersion == "" {
		d.FeatureVersion = FeatureVersion
	}
	if d.Marker == "" {
		d.Marker = filepath.Join(seam.MarkerRoot(), "terminal", "feature.json")
	}
	if d.ThemeMarker == "" {
		d.ThemeMarker = filepath.Join(seam.MarkerRoot(), "theme", "feature.json")
	}
	if d.PreviewRoot == "" {
		d.PreviewRoot = seam.PreviewRoot()
	}
	if d.AssetOwner == nil {
		owner := seam.AssetOwner()
		d.AssetOwner = &owner
	}
	if d.Tmux == "" {
		d.Tmux = seam.TmuxBinary()
	}
	if d.Socket == "" {
		d.Socket = filepath.Join(d.Home, ".tmux", "aibox.sock")
	}
	if d.Runner == nil {
		d.Runner = ExecRunner{}
	}
	if d.Observe == nil {
		d.Observe = observeInstalled
	}
	if d.Inspect == nil {
		d.Inspect = inspection.Workspace
	}
	if d.Health == nil {
		d.Health = noHealth{}
	}
	if d.Now == nil {
		d.Now = seam.Now
	}
	return &Service{d: d}
}

// IncludeLine is the exact line that the starter must contain for the
// managed integration to be active (TW-016); the adapters print it with the
// warning managed_integration_inactive.
func (s *Service) IncludeLine() string {
	return "source-file -q " + filepath.Join(s.d.ConfigHome, "aibox", "generated", "current", "tmux", "tmux.conf")
}

func member(name string, severity logging.Severity, op contract.Operation, initiator string) logging.Event {
	return logging.Event{Severity: severity, Name: name, Component: "usecase", Operation: string(op), Initiator: initiator}
}

// Refresh is refresh_workspace in the context local.
func (s *Service) Refresh(ctx context.Context, resolved *settings.Resolved, request Request, events usecase.Events) contract.Result {
	s.events = events
	started := member("operation.started", logging.Info, contract.RefreshWorkspace, request.Initiator)
	started.Fields = map[string]string{"projectRoot": request.ProjectRoot}
	events.Emit(started)
	operation := usecase.Operation{
		Name: contract.RefreshWorkspace, Class: usecase.Mutating, RequestID: request.RequestID, Initiator: request.Initiator,
		TimeLimit:       time.Duration(resolved.TimeLimitSeconds(settings.MutatingLimitSeconds)) * time.Second,
		LoggingRequired: resolved.Flag(settings.LoggingRequired),
	}
	result := usecase.Execute(ctx, operation, s.d.Health, func(ctx context.Context) contract.Result {
		return s.refresh(ctx, resolved, request)
	})
	return s.finish(events, request.Initiator, contract.RefreshWorkspace, result)
}

func (s *Service) finish(events usecase.Events, initiator string, op contract.Operation, result contract.Result) contract.Result {
	if result.Outcome == contract.Succeeded || result.Outcome == contract.NoChange {
		events.Emit(member("operation.validated", logging.Debug, op, initiator))
	}
	switch result.Outcome {
	case contract.TimedOut:
		e := member("operation.timed_out", logging.Warn, op, initiator)
		e.Outcome, e.ErrorCategory = string(result.Outcome), result.Error.Category
		events.Emit(e)
	case contract.Cancelled:
		e := member("operation.cancelled", logging.Warn, op, initiator)
		e.Outcome, e.ErrorCategory = string(result.Outcome), result.Error.Category
		events.Emit(e)
	}
	finished := member("operation.finished", logging.Info, op, initiator)
	finished.Outcome = string(result.Outcome)
	if result.Error != nil {
		finished.ErrorCategory = result.Error.Category
	}
	events.Emit(finished)
	if s.d.Health.FileSinkFailed() {
		result.AddWarning(contract.WarningLogSinkDegraded)
	}
	return result
}
