package main

import (
	"regexp"
	"slices"
	"strconv"
	"time"

	"github.com/projectious-work/aibox/internal/settings"
)

var logsDigest = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

// logsArgs are the options of aibox logs (cli.commands logs).
type logsArgs struct {
	context, source, since string
	tail                   int
	tailGiven              bool
}

func init() {
	// aibox logs shares the common flags and the selectors with the lifecycle
	// commands; its own flags follow.
	shared := []string{"--format", "--color", "--log-level", "--log-format", "--log-file", "--timeout", "--context", "--settings-file",
		"--env-file", "--project", "--config", "--runtime-context", "--policy", "--request-id", "--resource-id", "--expected-input-digest"}
	for i := range extraFlags {
		if slices.Contains(shared, extraFlags[i].name) {
			extraFlags[i].commands = append(slices.Clone(extraFlags[i].commands), commandLogs)
		}
	}
	extraFlags = append(extraFlags,
		flagSpec{name: "--source", takesValue: true, commands: []string{commandLogs}},
		flagSpec{name: "--tail", takesValue: true, commands: []string{commandLogs}},
		flagSpec{name: "--since", takesValue: true, commands: []string{commandLogs}})
}

// applyLogs records one of the flags of logs that applyExtra does not know.
func (line *commandLine) applyLogs(name, value string) bool {
	switch name {
	case "--source":
		line.logs.source = value
	case "--tail":
		n, err := strconv.Atoi(value)
		if err != nil {
			n = -1
		}
		line.logs.tail, line.logs.tailGiven = n, true
	case "--since":
		line.logs.since = value
	default:
		return false
	}
	return true
}

// checkLogs applies the rules of cli.commands logs. A violation is reported as
// an invalid_request result (exit 2), not as a usage error, because the
// command line itself is well formed.
func (line *commandLine) checkLogs() *settings.Rejection {
	l := &line.logs
	if l.context == "" {
		l.context = "local"
	}
	invalid := func(msg string) *settings.Rejection { line.valueError = true; return settings.Usage(msg) }
	if l.tailGiven && (l.tail < 1 || l.tail > 1000) {
		return invalid("The tail must be a number from 1 to 1000.")
	}
	if !l.tailGiven {
		l.tail = 100
	}
	if l.since != "" {
		if _, err := time.Parse(time.RFC3339Nano, l.since); err != nil {
			return invalid("The since value must be an RFC 3339 timestamp.")
		}
	}
	switch {
	case len([]rune(line.project)) > 4096 || len([]rune(line.life.config)) > 4096 || len([]rune(line.life.policy)) > 4096:
		return invalid("A path is longer than 4096 characters.")
	case line.life.resourceID != "" && !idPattern.MatchString(line.life.resourceID),
		line.life.runtimeContext != "" && !idPattern.MatchString(line.life.runtimeContext):
		return invalid("The resource ID and the runtime context must match the ID pattern.")
	case line.life.digest != "" && !logsDigest.MatchString(line.life.digest):
		return invalid("The expected input digest must be sha256: and 64 hexadecimal digits.")
	case l.source == "":
		return invalid("The source is required: aibox, session or runtime.")
	case l.source != "aibox" && l.source != "session" && l.source != "runtime":
		return invalid("The source is not available; use aibox, session or runtime.")
	case l.source == "runtime" && l.context == "local":
		return invalid("The source runtime is not available in the local context; use the operator context or the sources aibox and session.")
	case l.source != "runtime" && l.context == "operator":
		return invalid("The source " + l.source + " is not available in the operator context; use the context local or the source runtime.")
	case l.source == "runtime" && line.life.resourceID == "":
		return invalid("The source runtime needs a resource ID; read the ID with the status command or inspect_environment.")
	case l.source != "runtime" && (line.life.resourceID != "" || line.life.runtimeContext != "" || line.life.policy != ""):
		return invalid("The sources aibox and session take no resource ID, runtime context or policy.")
	}
	return line.life.check(commandLogs)
}
