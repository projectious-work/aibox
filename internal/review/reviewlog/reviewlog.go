// Package reviewlog appends the events of workspace-review@v1 (logs.events) to
// ${XDG_STATE_HOME:-$HOME/.local/state}/aibox/logs/review.log with the append rules and the fixed rotation of
// settings-and-logging@v1. The log holds names, counts and fixed identifiers; no credential value, no URL, no content.
package reviewlog

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/logging"
)

// Component is the component of every review event.
const Component = "aibox-review"

var spec = map[string]struct {
	severity string
	fields   []string
}{
	"review.rendered":          {"info", []string{"generation", "files"}},
	"review.diff":              {"info", []string{"kind", "selector", "files", "truncated"}},
	"review.pr_fetched":        {"info", []string{"host", "outcome"}},
	"review.web_url":           {"info", []string{"kind", "host"}},
	"review.dash_acknowledged": {"info", []string{"host", "categories", "tool", "version"}},
	"review.dash_refused":      {"warn", []string{"reason", "tool", "categories", "host"}},
	"review.doctor":            {"info", []string{"categories"}},
}

// Events lists the event names of logs.events.
func Events() []string {
	var out []string
	for k := range spec {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// Path returns the review log file for the given state directory.
func Path(stateHome, home string) string {
	if stateHome == "" {
		stateHome = filepath.Join(home, ".local", "state")
	}
	return filepath.Join(stateHome, "aibox", "logs", "review.log")
}

// Logger appends events; its zero value discards them.
type Logger struct {
	sink      *logging.FileSink
	sequence  int
	now       func() time.Time
	requestID string
}

// Open prepares a logger. A failure to open the file never fails the caller: the returned logger then discards events
// (RV-052).
func Open(stateHome, home string, pid int, now func() time.Time) *Logger {
	l := &Logger{now: now, requestID: fmt.Sprintf("review:%d", pid)}
	if l.now == nil {
		l.now = time.Now
	}
	sink, reason := logging.OpenFileSink(logging.FileSinkConfig{
		Path: Path(stateHome, home), RotationMiB: 10, RetentionFiles: 7, RetentionDays: 7, LockWait: 2 * time.Second, Now: l.now,
	})
	if reason == "" {
		l.sink = sink
	}
	return l
}

func clean(s string) string {
	s = strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return -1
		}
		return r
	}, s)
	if len(s) > 256 {
		s = s[:256]
	}
	return s
}

// Emit appends one event of logs.events; an unknown event or field is dropped (the table is closed). It never returns
// an error and never fails the command.
func (l *Logger) Emit(name string, fields map[string]string) {
	if l == nil || l.sink == nil {
		return
	}
	def, ok := spec[name]
	if !ok {
		return
	}
	allowed := map[string]bool{}
	for _, f := range def.fields {
		allowed[f] = true
	}
	keys := make([]string, 0, len(fields))
	for k := range fields {
		if allowed[k] {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	var b strings.Builder
	q := func(s string) string { e, _ := json.Marshal(s); return string(e) }
	fmt.Fprintf(&b, `{"schemaVersion":%s,"timestamp":%s,"severity":%s,"event":%s,"component":%s,"requestId":%s,"sequence":%d`,
		q(logging.SchemaVersion), q(l.now().UTC().Format(time.RFC3339Nano)), q(def.severity), q(name), q(Component), q(l.requestID), l.sequence)
	l.sequence++
	if len(keys) > 0 {
		b.WriteString(`,"fields":{`)
		for i, k := range keys {
			if i > 0 {
				b.WriteByte(',')
			}
			fmt.Fprintf(&b, "%s:%s", q(k), q(clean(fields[k])))
		}
		b.WriteByte('}')
	}
	b.WriteString("}\n")
	_ = l.sink.Append([]byte(b.String()))
}

// Close releases the lock descriptor.
func (l *Logger) Close() {
	if l != nil && l.sink != nil {
		_ = l.sink.Close()
	}
}

var _ = os.Getpid
