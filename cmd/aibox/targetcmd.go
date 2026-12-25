package main

import (
	"context"
	"fmt"
	"os/signal"
	"path/filepath"
	"slices"
	"syscall"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/output"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/usecase"
)

// commandTargetVerify is verify_target of target-handover@v1.
const commandTargetVerify = "target verify"

// targetArgs are the arguments of aibox target verify.
type targetArgs struct{ directory, policy string }

const targetHelp = `aibox target verify: check a target handover of ainfra before you use a target.

Usage: aibox target verify DIRECTORY --target-policy FILE [--project PATH] [--request-id ID]
                           [--format human|json|yaml] [--color auto|always|never]
                           [--log-level trace|debug|info|warn|error|off] [--log-format plain|jsonl]
                           [--log-file PATH] [--timeout SECONDS] [--settings-file PATH] [--env-file PATH]...

  DIRECTORY        the directory that ainfra target export wrote.
  --target-policy  your policy: trusted signers, allowed deployments and the maximum age. Required. Keep it outside
                   the handover. It is not the operator policy of the other commands.
The command needs no ainfra, network, container or credential, and it changes nothing.
A success confirms what the producer recorded. It does not prove that the infrastructure still exists unchanged, and
it gives no permission.
`

func init() {
	shared := []string{"--format", "--color", "--log-level", "--log-format", "--log-file", "--timeout", "--settings-file",
		"--env-file", "--project", "--request-id"}
	for i := range extraFlags {
		// A flag has several rows in the table; the row of status has each of these.
		if slices.Contains(shared, extraFlags[i].name) && slices.Contains(extraFlags[i].commands, commandStatus) {
			extraFlags[i].commands = append(slices.Clone(extraFlags[i].commands), commandTargetVerify)
		}
	}
	extraFlags = append(extraFlags, flagSpec{name: "--target-policy", takesValue: true, commands: []string{commandTargetVerify}})
}

// checkTarget applies the rules of the command after its flags were read.
func (line *commandLine) checkTarget() *settings.Rejection {
	switch {
	case line.target.directory == "":
		return settings.Usage("target verify needs the DIRECTORY of the handover")
	case line.target.policy == "":
		return settings.Usage("target verify needs --target-policy")
	}
	return line.life.check(line.command)
}

func (h host) runTargetVerify(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	project := h.anchored(line.project)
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
	result := usecase.Targets{Health: logger, Now: h.now}.VerifyTarget(ctx, resolved, usecase.VerifyTargetRequest{
		RequestID: requestID, Initiator: "cli", ProjectRoot: project,
		Directory: filepath.Clean(h.anchored(line.target.directory)), Policy: filepath.Clean(h.anchored(line.target.policy)),
	}, scope)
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
	if err := output.Write(h.stdout, result, output.Options{Format: format, Color: color, Redactor: redactor}); err != nil {
		return 5
	}
	return result.ExitCode()
}
