package audiodiag

import (
	"sort"
	"strings"
	"time"
)

// Probe is the result of one child. Its output never reaches a document: the
// checks read it and keep identifiers only (AU-054, AU-058).
type Probe struct {
	Exit     int
	Stdout   string
	Stderr   string
	TimedOut bool
	// Peak is the peak magnitude of a capture (Capture only).
	Peak int
}

// OK reports a normal exit within the limit.
func (p Probe) OK() bool { return p.Exit == 0 && !p.TimedOut }

// System is the port of every effect of a check: children, files, variables.
type System interface {
	Getenv(key string) (string, bool)
	// HasCommand looks a name up on PATH without running it.
	HasCommand(name string) bool
	// Run starts one argument vector (no shell). server, when set, is the
	// PULSE_SERVER of the child; the container checks pass their own.
	Run(argv []string, server *string, limit time.Duration) Probe
	// Capture starts the parec vector, reads at most `seconds` of raw s16le
	// samples in memory and stops the child (executable.parec).
	Capture(argv []string, seconds int) Probe
	ReadFile(path string) (string, bool)
	Exists(path string) bool
	// Platform is linux or darwin.
	Platform() string
	// InContainer reports /.dockerenv or /run/.containerenv.
	InContainer() bool
}

var causes = []struct{ needle, cause string }{
	{"access denied", "access_denied"},
	{"connection refused", "connection_refused"},
	{"name or service not known", "name_not_resolved"},
	{"failed to look up", "name_not_resolved"},
	{"temporary failure in name resolution", "name_not_resolved"},
	{"no such file", "socket_missing"},
	{"connection terminated", "connection_terminated"},
}

// classifyCause maps a failed probe to a cause of diagnostics.causes. Unmatched
// text is unknown, never a guess (AU-054).
func classifyCause(p Probe) string {
	if p.TimedOut {
		return "timeout"
	}
	stderr := strings.ToLower(p.Stderr)
	for _, c := range causes {
		if strings.Contains(stderr, c.needle) {
			return c.cause
		}
	}
	return "unknown"
}

func flavorOf(stdout string) string {
	if strings.Contains(strings.ToLower(stdout), "on pipewire") {
		return "pipewire"
	}
	return "pulseaudio"
}

func sortedKeys(m map[string]any) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
