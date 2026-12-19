package main

import (
	"context"
	"fmt"
	"os/signal"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/output"
	projectpkg "github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

var layoutPattern = regexp.MustCompile(`^[a-z][a-z0-9-]{0,31}$`)

// refreshArgs are the options of aibox refresh (cli.commands refresh).
type refreshArgs struct {
	scope, layout string
	layoutGiven   bool // --layout was present, so an empty value is not the same as no flag
}

func init() {
	// refresh shares the common flags and the selectors with the other
	// commands (cli.commands refresh: --project, --config, --request-id).
	shared := []string{"--format", "--color", "--log-level", "--log-format", "--log-file", "--timeout", "--settings-file",
		"--env-file", "--project", "--config", "--request-id", "--expected-input-digest"}
	for i := range extraFlags {
		if slices.Contains(shared, extraFlags[i].name) {
			extraFlags[i].commands = append(slices.Clone(extraFlags[i].commands), commandRefresh)
		}
	}
	extraFlags = append(extraFlags,
		flagSpec{name: "--scope", takesValue: true, commands: []string{commandRefresh}},
		flagSpec{name: "--layout", takesValue: true, commands: []string{commandRefresh}})
}

// applyRefresh records one of the flags of refresh.
func (line *commandLine) applyRefresh(name, value string) bool {
	switch name {
	case "--scope":
		line.refresh.scope = value
	case "--layout":
		line.refresh.layout, line.refresh.layoutGiven = value, true
	default:
		return false
	}
	return true
}

// checkRefresh applies the rules of cli.commands refresh: the scopes are tmux
// (default) and all; theme is not offered (TW-199, usage_error, exit 2).
func (line *commandLine) checkRefresh() *settings.Rejection {
	r := &line.refresh
	if r.scope == "" {
		r.scope = "tmux"
	}
	switch {
	case r.scope != "tmux" && r.scope != "all":
		return settings.Usage("--scope offers tmux and all; the scope theme is not available")
	case r.layoutGiven && !layoutPattern.MatchString(r.layout):
		return settings.Usage("--layout does not match the layout name pattern")
	case line.life.digest != "" && !logsDigest.MatchString(line.life.digest):
		return settings.Usage("--expected-input-digest must be sha256: and 64 hexadecimal digits")
	case len([]rune(line.project)) > 4096 || len([]rune(line.life.config)) > 4096:
		return settings.Usage("a path is longer than 4096 characters")
	}
	return line.life.check(commandRefresh)
}

// checkLocalOperationStatus applies OI-331: the local variant takes no policy.
func (line *commandLine) checkLocalOperationStatus() *settings.Rejection {
	if line.life.policy != "" {
		return settings.Usage("--policy does not belong to operation status --context local")
	}
	return nil
}

// unavailablePort is the refresh port of a build without the terminal
// workspace service; it never changes anything.
type unavailablePort struct{}

func (unavailablePort) Refresh(_ context.Context, _ *settings.Resolved, request refresh.Request, _ usecase.Events) contract.Result {
	result := contract.NewResult(contract.RefreshWorkspace, request.RequestID, request.Initiator)
	result.Outcome = contract.Refused
	result.Error = &contract.Error{Code: "unsupported_definition", Category: "incompatible", Message: "the terminal workspace service is not part of this build", NextAction: "edit_configuration"}
	return result
}

func (unavailablePort) InspectOperation(_ context.Context, _ *settings.Resolved, request refresh.InspectRequest, _ usecase.Events) contract.Result {
	result := contract.NewResult(contract.InspectOperation, request.RequestID, request.Initiator)
	result.Outcome = contract.Failed
	result.Error = &contract.Error{Code: "unknown_operation", Category: "invalid_input", Message: "no local operation record with this ID for this project root", NextAction: "none"}
	return result
}

func (h host) refreshPort() refresh.Port {
	if h.refresh != nil {
		return h.refresh
	}
	return unavailablePort{}
}

// runRefresh runs aibox refresh: the same use case as the MCP tool
// refresh_workspace of the context local (OI-330).
func (h host) runRefresh(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	return h.runLocal(line, requestID, loaded, redactor, func(ctx context.Context, resolved *settings.Resolved, project string, events usecase.Events) contract.Result {
		return h.refreshPort().Refresh(ctx, resolved, refresh.Request{
			RequestID: requestID, Initiator: "cli", ProjectRoot: project, ConfigPath: h.configPath(project, line.life.config),
			Scope: line.refresh.scope, Layout: line.refresh.layout, ExpectedInputDigest: line.life.digest,
		}, events)
	})
}

// runLocalOperationStatus runs operation status --context local (OI-331).
func (h host) runLocalOperationStatus(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	return h.runLocal(line, requestID, loaded, redactor, func(ctx context.Context, resolved *settings.Resolved, project string, events usecase.Events) contract.Result {
		return h.refreshPort().InspectOperation(ctx, resolved, refresh.InspectRequest{
			RequestID: requestID, Initiator: "cli", ProjectRoot: project, ConfigPath: h.configPath(project, line.life.config),
			OperationID: line.life.operationID,
		}, events)
	})
}

func (h host) configPath(project, given string) string {
	if given == "" || filepath.IsAbs(given) {
		return given
	}
	return filepath.Join(project, given)
}

// runLocal is the shared body of the local commands: settings of the
// project, logger, one result on standard output.
func (h host) runLocal(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor,
	body func(context.Context, *settings.Resolved, string, usecase.Events) contract.Result) int {
	project := h.anchored(line.project)
	if root, err := projectpkg.CanonicalRoot(project); err == nil {
		project = root
	}
	resolved, rejection := loaded.Resolve(settings.ReadProject(project))
	if rejection != nil {
		return h.reject(line, requestID, rejection, redactor)
	}
	logger, release := h.startLogger(resolved, redactor)
	defer release()
	scope := logger.Scope(requestID)
	scope.Emit(resolvedEvent(resolved))
	logger.ReportOpenFailure(scope)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	result := body(ctx, resolved, project, scope)
	stop()
	logger.Close(scope)
	if logger.FileSinkFailed() || resolved.Flag(settings.LoggingRequired) && !logger.FileSinkOpen() {
		result.AddWarning(contract.WarningLogSinkDegraded)
	}
	if err := result.ValidateEnvelope(); err != nil {
		fmt.Fprintf(h.stderr, "aibox: invalid operation result: %v\n", err)
		return 5
	}
	format := resolved.Text(settings.OutputFormat)
	color := output.ColorEnabled(format, resolved.Text(settings.OutputColor), environValue(h.environ, "NO_COLOR"), h.stdoutTerminal)
	if err := output.Write(h.stdout, result, output.Options{Format: format, Color: color, Redactor: redactor, Notes: h.notes(result)}); err != nil {
		return 5
	}
	return result.ExitCode()
}

// notes are the lines that only the human output carries: the exact include line of TW-016 where
// the managed integration is inactive.
func (h host) notes(result contract.Result) []string {
	if result.Operation != contract.RefreshWorkspace {
		return nil
	}
	var notes []string
	for _, warning := range result.Warnings {
		if warning == "managed_integration_inactive" {
			if s, ok := h.refresh.(interface{ IncludeLine() string }); ok {
				notes = append(notes, "add this line to ~/.config/tmux/tmux.conf to activate the managed integration:", "  "+s.IncludeLine())
			}
		}
	}
	// TW-194, J-TW-29: a theme or preview part never sets sessionRestartRequired; Yazi reads its configuration when it starts, so the
	// human output names the restart of a running Yazi where the generation holds yazi files that this refresh changed.
	if data, ok := result.Data.(refresh.Data); ok {
		for _, f := range data.ChangedFiles {
			if strings.Contains(f, "/yazi/") {
				notes = append(notes, "a running Yazi uses the new files in yazi/ when it is restarted (aibox-theme restart-tools restarts it with your consent)")
				break
			}
		}
	}
	return notes
}
