package sidebar

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/logging"
)

// logSpec is logs.events: severity and the permitted fields of each event.
var logSpec = map[string]struct {
	severity string
	fields   []string
}{
	"sidebar.opened":            {"info", []string{"window", "state"}},
	"sidebar.closed":            {"info", []string{"window"}},
	"sidebar.folded":            {"info", []string{"window", "state"}},
	"sidebar.refused":           {"warn", []string{"code"}},
	"sidebar.source_failed":     {"warn", []string{"source", "reason"}},
	"sidebar.collection_failed": {"warn", []string{"reason"}},
}

// Logger appends events of logs.events to the sidebar log; a nil or unopened Logger discards them.
type Logger struct {
	sink      *logging.FileSink
	path      string
	pid       int
	sequence  int
	now       func() time.Time
	requestID string
}

// OpenLog prepares the logger; a failure to open the file never fails the caller.
func OpenLog(path string, now func() time.Time) *Logger { return OpenLogWait(path, now, 2*time.Second) }

// OpenLogWait is OpenLog with a bound on the wait for the lock of the log; ingest uses a short one (SB-040).
func OpenLogWait(path string, now func() time.Time, lockWait time.Duration) *Logger {
	l := &Logger{path: path, pid: os.Getpid(), now: now}
	if path == "" {
		return l // no state directory (SB-124): nothing is written
	}
	if l.now == nil {
		l.now = time.Now
	}
	l.requestID = fmt.Sprintf("sidebar:%d", l.pid)
	sink, reason := logging.OpenFileSink(logging.FileSinkConfig{
		Path: path, RotationMiB: 10, RetentionFiles: 7, RetentionDays: 7, LockWait: lockWait, Now: l.now,
	})
	if reason == "" {
		l.sink = sink
	}
	return l
}

func cleanField(s string) string {
	var b strings.Builder
	for _, r := range s {
		switch {
		case r >= 'A' && r <= 'Z', r >= 'a' && r <= 'z', r >= '0' && r <= '9', r == '_', r == '@', r == '%', r == '.', r == '-':
			b.WriteRune(r)
		}
	}
	out := b.String()
	if len(out) > 64 {
		out = out[:64]
	}
	return out
}

// Emit appends one event; an unknown event or field is dropped (the table is closed). Values keep only the
// characters of the pattern of schemas/log-event.schema.json.
func (l *Logger) Emit(name string, fields map[string]string) {
	if l == nil || l.sink == nil {
		return
	}
	def, ok := logSpec[name]
	if !ok {
		return
	}
	allowed := map[string]bool{}
	for _, f := range def.fields {
		allowed[f] = true
	}
	keys := []string{}
	for k := range fields {
		if allowed[k] {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	q := func(s string) string { e, _ := json.Marshal(s); return string(e) }
	var b strings.Builder
	fmt.Fprintf(&b, `{"schemaVersion":%s,"timestamp":%s,"severity":%s,"event":%s,"component":%s,"requestId":%s,"sequence":%d`,
		q(logging.SchemaVersion), q(l.now().UTC().Format(time.RFC3339Nano)), q(def.severity), q(name), q(Component), q(l.requestID), l.sequence)
	l.sequence++
	if len(keys) > 0 {
		b.WriteString(`,"fields":{`)
		for i, k := range keys {
			if i > 0 {
				b.WriteByte(',')
			}
			fmt.Fprintf(&b, "%s:%s", q(k), q(cleanField(fields[k])))
		}
		b.WriteByte('}')
	}
	b.WriteString("}\n")
	_ = l.sink.Append([]byte(b.String()))
}

// EmitOnce is Emit for ingest: a repeated pair of event and reason is written at most once per period seconds
// (SB-046). It looks at the tail of the log file that this helper wrote itself.
func (l *Logger) EmitOnce(name string, fields map[string]string, period time.Duration) {
	if l == nil || l.sink == nil {
		return
	}
	if l.recent(name, cleanField(fields["reason"]), cleanField(fields["code"]), period) {
		return
	}
	l.Emit(name, fields)
}

func (l *Logger) recent(event, reason, code string, period time.Duration) bool {
	f, err := os.Open(l.path)
	if err != nil {
		return false
	}
	defer f.Close()
	if fi, err := f.Stat(); err == nil && fi.Size() > 65536 {
		_, _ = f.Seek(-65536, io.SeekEnd)
	}
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 4096), 65536)
	now := l.now()
	for sc.Scan() {
		line := sc.Bytes()
		if !bytes.Contains(line, []byte(`"`+event+`"`)) {
			continue
		}
		var e struct {
			Timestamp string            `json:"timestamp"`
			Event     string            `json:"event"`
			Fields    map[string]string `json:"fields"`
		}
		if json.Unmarshal(line, &e) != nil || e.Event != event || e.Fields["reason"] != reason || e.Fields["code"] != code {
			continue
		}
		if ts, err := time.Parse(time.RFC3339Nano, e.Timestamp); err == nil && now.Sub(ts) < period && now.Sub(ts) > -period {
			return true
		}
	}
	return false
}

// Close releases the lock descriptor.
func (l *Logger) Close() {
	if l != nil && l.sink != nil {
		_ = l.sink.Close()
	}
}
