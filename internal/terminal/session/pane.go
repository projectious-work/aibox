package session

import (
	"errors"
	"os/exec"
	"regexp"
)

var harnessID = regexp.MustCompile(`^[a-z][a-z0-9-]{0,31}$`)

// ValidHarness reports whether id has the shape of a harness ID.
func ValidHarness(id string) bool { return harnessID.MatchString(id) }

// PaneRun is the lifecycle of a harness pane (TW-056): unknown first, then the
// harness, then done on exit status 0 and error otherwise (a missing binary
// included). The caller replaces the process by an interactive bash after it.
type PaneRun struct {
	// Signal runs `aibox-agent-signal ARGS...`.
	Signal func(args ...string)
	// Launch runs `aibox-harness launch ID` and waits for it.
	Launch func(id string) error
}

// Run executes the lifecycle.
func (p PaneRun) Run(id string) {
	p.Signal("unknown", "--harness", id)
	err := p.Launch(id)
	if err == nil {
		p.Signal("done", "--harness", id)
		return
	}
	var exit *exec.ExitError
	_ = errors.As(err, &exit)
	p.Signal("error", "--harness", id)
}
