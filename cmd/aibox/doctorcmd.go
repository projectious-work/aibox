package main

import (
	"context"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor/seam"
	"github.com/projectious-work/aibox/internal/doctorfacts"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/output"
	projectpkg "github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/settings"
	"github.com/projectious-work/aibox/internal/usecase"
)

// doctorArgs are the arguments of aibox doctor (doctor@v3 cli).
type doctorArgs struct {
	checks []string
	online bool
}

// checkDoctor applies the rules of cli.commands doctor: --runtime-context and
// --policy belong to the context operator, --check is an ID pattern at most 64
// times, and the request ID, the digest and the policy have their shapes.
func (line *commandLine) checkDoctor() *settings.Rejection {
	l := line.life
	switch {
	case line.opContext != "operator" && (l.runtimeContext != "" || l.policy != ""):
		return settings.Usage("--runtime-context and --policy belong to --context operator")
	case l.requestID != "" && !idPattern.MatchString(l.requestID):
		return settings.Usage("--request-id does not match the request ID pattern")
	case l.policy != "" && !filepath.IsAbs(l.policy):
		return settings.Usage("--policy needs an absolute path")
	case len(line.doctor.checks) > 64:
		return settings.Usage("at most 64 --check flags may be given")
	}
	for _, code := range line.doctor.checks {
		if !idPattern.MatchString(code) {
			return settings.Usage("--check does not name a check code")
		}
	}
	return nil
}

// runDoctor runs aibox doctor: the settings resolve diagnostically (DR-062),
// the operation is the same use case as the MCP tool of the context, and the
// exit code is derived from the findings.
func (h host) runDoctor(line commandLine, requestID string, loaded *settings.Loaded, redactor *redact.Redactor) int {
	project := h.anchored(line.project)
	canonical := project
	if root, err := projectpkg.CanonicalRoot(project); err == nil {
		canonical = root
	}
	diagnostic := loaded.ResolveDiagnostic(settings.ReadProject(canonical))
	if diagnostic.Fatal != nil {
		return h.reject(line, requestID, diagnostic.Fatal, redactor)
	}
	resolved := diagnostic.Resolved
	logger, release := h.startLogger(resolved, redactor)
	defer release()
	scope := logger.Scope(requestID)
	scope.Emit(resolvedEvent(resolved))
	logger.ReportOpenFailure(scope)
	online := line.doctor.online || !resolved.Flag(settings.DiagnosticsOffline)
	limit := time.Duration(resolved.TimeLimitSeconds(settings.ReadClassLimitSeconds)) * time.Second
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	var result contract.Result
	if line.opContext == "operator" {
		cfg, _ := h.doctorConfig(resolved, logger, line.life.policy)
		defer func() {
			if cfg.Store != nil {
				_ = cfg.Store.Close()
			}
		}()
		cfg.Events, cfg.Redactor, cfg.Clock = scope, redactor, seam.Now
		cfg.Registry = registryReader()
		ctx, cancel := context.WithTimeout(ctx, limit)
		req := h.lifecycleRequest(line, requestID, project, nil)
		req.Operation, req.Checks, req.Online = contract.CheckEnvironment, line.doctor.checks, online
		req.DoctorSettings = doctorfacts.SettingsOf(diagnostic, redactor, canonical)
		result = *lifecycle.New(cfg).Execute(ctx, req)
		cancel()
	} else {
		doctorCase := usecase.Doctor{Health: logger, Redactor: redactor}
		result = doctorCase.CheckWorkspace(ctx, diagnostic, usecase.CheckRequest{
			RequestID: requestID, Initiator: "cli", ProjectRoot: project, ConfigPath: line.life.config,
			Checks: line.doctor.checks, Online: online, ExpectedInputDigest: line.life.digest,
		}, scope)
	}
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
	exit := doctorfacts.ExitOf(result, len(line.doctor.checks) > 0)
	if err := output.Write(h.stdout, result, output.Options{Format: format, Color: color, Redactor: redactor, Exit: exit}); err != nil {
		return 5
	}
	return exit
}

// doctorConfig is lifecycleConfig without the creation of any directory
// (doctor@v3 DR-010): the record store is opened only where it exists, and no
// lock directory is needed.
func (h host) doctorConfig(resolved *settings.Resolved, logger interface{ FileSinkFailed() bool }, policyPath string) (lifecycle.Config, error) {
	cfg := lifecycle.Config{Environ: h.environ, Home: resolved.Paths.Home}
	if policyPath == "" {
		policyPath = lifecycle.DefaultPolicyPath(h.environ)
	}
	if policy, err := lifecycle.LoadPolicy(policyPath, lifecycle.EffectiveUserName()); err == nil {
		cfg.Policy = policy
	} else {
		cfg.PolicyReason = lifecycle.PolicyReason(err)
	}
	if h.seams != nil {
		h.seams(&cfg)
	}
	if cfg.Store != nil {
		return cfg, nil
	}
	if records := resolved.Paths.OperationRecordDirectory(); records != "" {
		// No directory means that no operation was ever recorded; a directory that cannot be opened, or a
		// path that cannot be examined, is a store that was not read (doctor@v3 DR-078), never a healthy one.
		_, err := os.Stat(records)
		switch {
		case err == nil:
			if store, openErr := operation.OpenOperationRecordStore(records); openErr == nil {
				cfg.Store = store
			} else {
				cfg.RecordsUnreadable = true
			}
		case !errors.Is(err, fs.ErrNotExist):
			cfg.RecordsUnreadable = true
		}
	}
	return cfg, nil
}

func registryReader() func(context.Context, []string, map[string]string) map[string]string {
	client := doctorfacts.Registry{HostOverride: seam.RegistryHost(), Roots: seam.Roots()}
	return client.States
}
