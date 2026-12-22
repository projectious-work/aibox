// Package logread implements the read_logs data of operator-interface@v4:
// the entry processing order of readLogs.entry, the reader of the aibox log
// rotation set and the bound of the result envelope. Log text is untrusted
// data; this package never interprets it.
package logread

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"regexp"
	"strconv"
	"syscall"
	"time"
	"unicode/utf8"

	"github.com/projectious-work/aibox/internal/redact"
)

// Limits of readLogs.limits and readLogs.entry.
const (
	MaxTail        = 1000
	DefaultTail    = 100
	TextMaxChars   = 4096
	ResultBytes    = 262144
	ScanBytes      = 64 << 20
	maxRotated     = 99
	maxLineScanned = 1 << 20
)

// Truncation reasons (readLogs.truncatedBy).
const (
	ByLines      = "lines"
	ByBytes      = "bytes"
	ByLineLength = "line_length"
	ByChildTail  = "child_tail"
)

// WarningScanLimited is the warning of a rotation set that was not scanned whole.
const WarningScanLimited = "log_scan_limited"

// Entry is one entry of data.entries.
type Entry struct {
	Text      string `json:"text"`
	Timestamp string `json:"timestamp,omitempty"`
	Stream    string `json:"stream,omitempty"`
	Event     string `json:"event,omitempty"`
}

// Data is data of a read_logs result.
type Data struct {
	Source       string   `json:"source"`
	Container    string   `json:"container,omitempty"`
	Entries      []Entry  `json:"entries"`
	Returned     int      `json:"returned"`
	Truncated    bool     `json:"truncated"`
	TruncatedBy  []string `json:"truncatedBy"`
	SkippedLines int      `json:"skippedLines"`
	Untrusted    bool     `json:"untrusted"`
	ObservedAt   string   `json:"observedAt"`
}

var (
	csi = regexp.MustCompile("\x1b\\[[0-9;?]*[ -/]*[@-~]")
	osc = regexp.MustCompile("\x1b\\][^\x07\x1b]*(\x07|\x1b\\\\)")
	ctl = regexp.MustCompile("[\x00-\x1f\x7f]")
)

// StripControls removes escape sequences (CSI and OSC) and replaces every other
// C0 character and DEL by a space.
func StripControls(s string) string {
	return ctl.ReplaceAllString(osc.ReplaceAllString(csi.ReplaceAllString(s, ""), ""), " ")
}

// Process is the order of readLogs.entry.order: redact, strip, redact, cut at
// 4096 characters, redact. cut reports that the line was cut.
func Process(r *redact.Redactor, raw string) (text string, cut bool) {
	// the first step also finds a secret that a control or format character
	// splits (trust-boundary textRules.readLogs)
	t := r.Secrets(r.SecretsSplit(raw))
	t = StripControls(t)
	// The line is cut where the text without controls exceeds the bound, even
	// where the second redaction shortens it to the bound (r15: the greedy
	// secret shape consumes the tail of the line); the entry then does not
	// hold the whole line (OI-344, reading R-OI-r15-cut).
	// the first step must not change which lines count as cut
	long := utf8.RuneCountInString(StripControls(r.Secrets(raw))) > TextMaxChars
	t = r.Secrets(t)
	if long || utf8.RuneCountInString(t) > TextMaxChars {
		cut = true
		if runes := []rune(t); len(runes) > TextMaxChars {
			t = string(runes[:TextMaxChars])
		}
	}
	return r.Secrets(t), cut
}

var (
	timestampPattern = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$`)
	severities       = map[string]bool{"trace": true, "debug": true, "info": true, "warn": true, "error": true}
	eventMembers     = map[string]bool{"schemaVersion": true, "timestamp": true, "severity": true, "event": true, "component": true,
		"operation": true, "requestId": true, "sequence": true, "initiator": true, "executor": true, "targetId": true,
		"outcome": true, "errorCategory": true, "childTool": true, "fields": true}
	eventRequired = []string{"schemaVersion", "timestamp", "severity", "event", "component", "requestId", "sequence"}
)

// event is the part of a whole log event that the reader uses.
type event struct {
	Timestamp string
	Name      string
	RequestID string
}

// Whole reports whether line is one complete JSON object that is valid
// against log-event.schema.json (closed members, required members, types).
func Whole(line []byte) (event, bool) {
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(line, &raw); err != nil || raw == nil {
		return event{}, false
	}
	for name := range raw {
		if !eventMembers[name] {
			return event{}, false
		}
	}
	for _, name := range eventRequired {
		if _, ok := raw[name]; !ok {
			return event{}, false
		}
	}
	str := func(name string) (string, bool) {
		v, ok := raw[name]
		if !ok {
			return "", true
		}
		var s string
		if json.Unmarshal(v, &s) != nil || s == "" {
			return "", false
		}
		return s, true
	}
	var ev event
	var version string
	if json.Unmarshal(raw["schemaVersion"], &version) != nil || version != "aibox.log-event/v1" {
		return event{}, false
	}
	var ok bool
	if ev.Timestamp, ok = str("timestamp"); !ok || !timestampPattern.MatchString(ev.Timestamp) {
		return event{}, false
	}
	severity, ok := str("severity")
	if !ok || !severities[severity] {
		return event{}, false
	}
	if ev.Name, ok = str("event"); !ok {
		return event{}, false
	}
	if _, ok = str("component"); !ok {
		return event{}, false
	}
	if ev.RequestID, ok = str("requestId"); !ok {
		return event{}, false
	}
	var seq json.Number
	dec := json.NewDecoder(bytes.NewReader(raw["sequence"]))
	dec.UseNumber()
	if dec.Decode(&seq) != nil {
		return event{}, false
	}
	if n, err := strconv.ParseInt(seq.String(), 10, 64); err != nil || n < 0 {
		return event{}, false
	}
	for _, name := range []string{"operation", "initiator", "executor", "targetId", "outcome", "errorCategory", "childTool"} {
		if _, ok := str(name); !ok {
			return event{}, false
		}
	}
	if v, present := raw["fields"]; present {
		var fields map[string]string
		if json.Unmarshal(v, &fields) != nil || fields == nil {
			return event{}, false
		}
	}
	return ev, true
}

// SetMembers returns the files of the rotation set of file that exist as
// regular files, newest first: file, file.1 ... file.99. A member that is not
// a regular file is neither read nor counted.
func SetMembers(file string) []string {
	var out []string
	for n := 0; n <= maxRotated; n++ {
		name := file
		if n > 0 {
			name = file + "." + strconv.Itoa(n)
		}
		if info, err := os.Lstat(name); err == nil && info.Mode().IsRegular() {
			out = append(out, name)
		}
	}
	return out
}

// Window is the request of the aibox source.
type Window struct {
	Tail    int
	Since   string // RFC 3339, may be empty
	Current string // request ID of the call; its events are excluded
	// Context stops the scan where the call is cancelled or times out; nil never stops it.
	Context context.Context
}

// ErrNoSource is returned where the rotation set has no readable member.
var ErrNoSource = errors.New("the log has no readable file")

func before(a, b string) bool {
	ta, errA := time.Parse(time.RFC3339Nano, a)
	tb, errB := time.Parse(time.RFC3339Nano, b)
	if errA != nil || errB != nil {
		return a < b
	}
	return ta.Before(tb)
}

type kept struct {
	line string
	ev   event
}

// ReadAibox reads the rotation set of file and returns the entries of the
// window, oldest first (readLogs.sources.aibox). The caller has already
// confined file to the permitted root.
func ReadAibox(r *redact.Redactor, file string, w Window, now time.Time) (Data, []string, error) {
	return readSet(r, "aibox", file, w, now)
}

// ReadSession reads the rotation set of session.log, written by the helpers
// of terminal-workspace@v3 (TW-251); it processes entries exactly as ReadAibox.
func ReadSession(r *redact.Redactor, file string, w Window, now time.Time) (Data, []string, error) {
	return readSet(r, "session", file, w, now)
}

func readSet(r *redact.Redactor, source, file string, w Window, now time.Time) (Data, []string, error) {
	if w.Tail < 1 {
		w.Tail = 1
	}
	members := SetMembers(file)
	if len(members) == 0 {
		return Data{}, nil, ErrNoSource
	}
	var warnings []string
	// Newest first, as long as the bytes scanned so far plus the next file fit.
	var scanned []string
	var total int64
	for _, name := range members {
		info, err := os.Lstat(name)
		if err != nil || !info.Mode().IsRegular() { // a link or a special file is never read
			continue
		}
		if total+info.Size() > ScanBytes {
			warnings = append(warnings, WarningScanLimited)
			break
		}
		total += info.Size()
		scanned = append(scanned, name)
	}
	if len(scanned) == 0 && len(warnings) == 0 {
		return Data{}, nil, ErrNoSource
	}
	skipped := 0
	ring := make([]kept, 0, w.Tail)
	matching := 0
	for i := len(scanned) - 1; i >= 0; i-- { // oldest file first
		n, err := scanFile(w.Context, scanned[i], func(line string, ev event) {
			if ev.RequestID == w.Current {
				return
			}
			if w.Since != "" && before(ev.Timestamp, w.Since) {
				return
			}
			matching++
			if len(ring) == w.Tail {
				copy(ring, ring[1:])
				ring = ring[:w.Tail-1]
			}
			ring = append(ring, kept{line, ev})
		})
		if err != nil {
			return Data{}, nil, ErrNoSource
		}
		skipped += n
	}
	data := Data{Source: source, Entries: []Entry{}, TruncatedBy: []string{}, SkippedLines: skipped, Untrusted: true,
		ObservedAt: now.UTC().Format(time.RFC3339)}
	if matching > w.Tail {
		data.Truncated = true
		data.TruncatedBy = append(data.TruncatedBy, ByLines)
	}
	lineCut := false
	for _, k := range ring {
		text, cut := Process(r, k.line)
		lineCut = lineCut || cut
		data.Entries = append(data.Entries, Entry{Text: text, Timestamp: k.ev.Timestamp, Event: validEvent(k.ev.Name)})
	}
	if lineCut {
		data.Truncated = true
		data.TruncatedBy = append(data.TruncatedBy, ByLineLength)
	}
	data.Returned = len(data.Entries)
	return data, warnings, nil
}

// scanFile classifies every line of a file; skipped counts the lines that are
// not whole events (an empty line and an unterminated last line included).
func scanFile(ctx context.Context, name string, whole func(line string, ev event)) (skipped int, err error) {
	f, err := os.OpenFile(name, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return 0, err
	}
	defer f.Close()
	if info, err := f.Stat(); err != nil || !info.Mode().IsRegular() {
		return 0, errors.New("not a regular file")
	}
	rd := bufio.NewReaderSize(f, 64*1024)
	var line []byte
	oversize := false
	for {
		if ctx != nil && ctx.Err() != nil {
			return skipped, ctx.Err()
		}
		chunk, rerr := rd.ReadSlice('\n')
		if !oversize {
			if len(line)+len(chunk) > maxLineScanned {
				oversize, line = true, nil
			} else {
				line = append(line, chunk...)
			}
		}
		if errors.Is(rerr, bufio.ErrBufferFull) {
			continue
		}
		if rerr != nil && rerr != io.EOF {
			return skipped, rerr
		}
		terminated := rerr == nil
		if len(line) == 0 && !oversize && !terminated {
			return skipped, nil // end of file after the last LF
		}
		switch {
		case oversize || !terminated:
			skipped++
		default:
			body := bytes.TrimSuffix(line, []byte("\n"))
			if ev, ok := Whole(body); ok {
				whole(string(body), ev)
			} else {
				skipped++
			}
		}
		line, oversize = nil, false
		if rerr == io.EOF {
			return skipped, nil
		}
	}
}

var eventPattern = regexp.MustCompile(`^[a-z][a-z0-9_.]*$`)

// validEvent is the event member of an entry: only a name of the schema's
// shape is copied from the file; anything else is left out (OI-108, OI-250).
func validEvent(name string) string {
	if len(name) > 128 || !eventPattern.MatchString(name) {
		return ""
	}
	return name
}
