// Package sessionlog appends the session events of terminal-workspace@v1
// (logs.events, TW-250) to ${XDG_STATE_HOME:-$HOME/.local/state}/aibox/logs/session.log
// with the append rules and the fixed rotation of settings-and-logging@v1.
// The helpers read no settings, so no level gate applies.
package sessionlog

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

// Component is the component of every session event (both helpers).
const Component = "aibox-tmux"

// spec is logs.events: severity and the permitted fields.
var spec = map[string]struct {
	severity string
	fields   []string
}{
	"session.created":         {"info", []string{"session", "layout"}},
	"session.attached":        {"info", []string{"session"}},
	"session.layout_switched": {"info", []string{"session", "layout"}},
	"session.killed":          {"info", []string{"session"}},
	"refresh.started":         {"info", []string{"scope"}},
	"refresh.completed":       {"info", []string{"outcome", "changed"}},
	"attention.changed":       {"debug", []string{"state"}},
	"attention.notified":      {"info", []string{"state", "protocol"}},
	"status.collector_failed": {"warn", []string{"collector"}},
}

// Path returns the session log file for the given state directory.
func Path(stateHome, home string) string {
	if stateHome == "" {
		stateHome = filepath.Join(home, ".local", "state")
	}
	return filepath.Join(stateHome, "aibox", "logs", "session.log")
}

// Logger appends events; its zero value discards them.
type Logger struct {
	sink      *logging.FileSink
	session   string
	pid       int
	sequence  int
	now       func() time.Time
	requestID string
}

// Open prepares a logger. A failure to open the file never fails the caller:
// the returned logger then discards events.
func Open(stateHome, home, session string, now func() time.Time) *Logger {
	l := &Logger{session: session, pid: os.Getpid(), now: now}
	if l.now == nil {
		l.now = time.Now
	}
	l.requestID = fmt.Sprintf("session:%s:%d", clean(session), l.pid)
	sink, reason := logging.OpenFileSink(logging.FileSinkConfig{
		Path: Path(stateHome, home), RotationMiB: 10, RetentionFiles: 7, RetentionDays: 7,
		LockWait: 2 * time.Second, Now: l.now,
	})
	if reason == "" {
		l.sink = sink
	}
	return l
}

func clean(s string) string {
	return strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return -1
		}
		return r
	}, s)
}

// Emit appends one event of logs.events; an unknown event or field is
// dropped (the table is closed). It never returns an error.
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
