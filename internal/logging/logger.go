package logging

import (
	"io"
	"strconv"
	"sync"
	"time"

	"github.com/projectious-work/aibox/internal/redact"
)

// Limits is logging.queue.
type Limits struct {
	// Capacity is the number of queued events.
	Capacity int
	// Flush bounds the shutdown flush and every wait on a sink.
	Flush time.Duration
	// DirectWrite bounds a warn or error event written past a full queue.
	DirectWrite time.Duration
}

// DefaultLimits are the values of logging.queue.
var DefaultLimits = Limits{Capacity: 1024, Flush: 2 * time.Second, DirectWrite: 100 * time.Millisecond}

// FileAppender is the port of the file sink: it appends one complete JSON
// line or fails.
type FileAppender interface {
	Append(line []byte) error
}

// Config configures one Logger.
type Config struct {
	// Level is logging.level.
	Level string
	// Format is logging.format of the stderr sink.
	Format Format
	// Stderr receives every emitted event.
	Stderr io.Writer
	// File is the file sink, or nil when logging.file is unset or the sink
	// failed to open; FileFailure then holds the reason.
	File FileAppender
	// FileFailure is open_failed or insecure_mode when the file sink could
	// not be opened, otherwise empty.
	FileFailure string
	// Redactor is applied to every member and field before an event is
	// queued; fields also get the home prefix written as ~.
	Redactor *redact.Redactor
	// Now is the clock.
	Now func() time.Time
	// Limits are the queue limits.
	Limits Limits
}

// queued is one redacted event on its way to the sinks. It is numbered and
// encoded when it is written, so the emitted sequence has no gaps and
// agrees with the written order (LOG-003).
type queued struct {
	event      Event
	scope      *Scope
	stderrOnly bool
}

// Logger fans events out to the sinks through a bounded queue.
type Logger struct {
	config  Config
	minimum Severity
	stderr  *stderrSink
	done    chan struct{}

	// send guards the queue against Close: emitters hold it for reading.
	send   sync.RWMutex
	closed bool

	// queue state; space is closed and replaced whenever an item leaves.
	queueMu      sync.Mutex
	wake         *sync.Cond
	items        []queued
	space        chan struct{}
	queueClosed  bool
	directToFile [][]byte
	// directInFlight counts direct writes whose file line is not handed
	// over yet; the writer stays until it is zero (LOG-012, LOG-034).
	directInFlight int

	state       sync.Mutex
	dropped     int
	fileFailed  bool
	failure     string
	failureSent bool
}

// Start creates the logger and its writer.
func Start(config Config) *Logger {
	if config.Now == nil {
		config.Now = time.Now
	}
	if config.Limits.Capacity <= 0 {
		config.Limits = DefaultLimits
	}
	logger := &Logger{
		config: config, minimum: threshold(config.Level), stderr: &stderrSink{out: config.Stderr},
		done: make(chan struct{}), space: make(chan struct{}),
		fileFailed: config.FileFailure != "", failure: config.FileFailure,
	}
	logger.wake = sync.NewCond(&logger.queueMu)
	go logger.write()
	return logger
}

// Scope numbers the events of one request or of the process.
type Scope struct {
	logger    *Logger
	requestID string
	mu        sync.Mutex
	next      int
}

// Scope returns the event scope of a request ID; its sequence starts at 0.
func (l *Logger) Scope(requestID string) *Scope {
	return &Scope{logger: l, requestID: requestID}
}

func (s *Scope) sequence() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	value := s.next
	s.next++
	return value
}

// Emit sends an event of this scope, if its severity passes logging.level.
// It never blocks longer than the direct-write limit.
func (s *Scope) Emit(event Event) {
	s.logger.emit(s, event, false)
}

// FileSinkFailed reports whether the file sink has failed (LOG-030).
func (l *Logger) FileSinkFailed() bool {
	l.state.Lock()
	defer l.state.Unlock()
	return l.fileFailed
}

// FileSinkOpen reports whether the file sink was opened and has not failed:
// the condition under which a required sink exists (LC-205). At level off, or
// without logging.file, no sink is opened and this is false.
func (l *Logger) FileSinkOpen() bool {
	l.state.Lock()
	defer l.state.Unlock()
	return l.config.File != nil && !l.fileFailed
}

// ReportOpenFailure emits logging.sink_degraded once when the file sink
// could not be opened at start.
func (l *Logger) ReportOpenFailure(scope *Scope) {
	l.state.Lock()
	reason, send := l.failure, l.fileFailed && !l.failureSent
	l.failureSent = l.failureSent || send
	l.state.Unlock()
	if send {
		l.emit(scope, degradedEvent(reason), true)
	}
}

func degradedEvent(reason string) Event {
	return Event{Severity: Warn, Name: "logging.sink_degraded", Component: "logging",
		Fields: map[string]string{"sink": "file", "reason": reason}}
}

// prepare stamps and redacts an event. The sequence is assigned later, when
// the line is written.
func (l *Logger) prepare(scope *Scope, event Event) (Event, bool) {
	if event.Severity < l.minimum {
		return event, false
	}
	event.Timestamp = l.config.Now()
	if event.Executor == "" {
		event.Executor = Executor
	}
	event.RequestID = scope.requestID
	return l.redact(event), true
}

// redact applies RED-001 and RED-002 to every member and field and RED-003
// to fields, before the event reaches a queue or a sink.
func (l *Logger) redact(event Event) Event {
	r := l.config.Redactor
	event.Name, event.Component, event.Operation = r.Secrets(event.Name), r.Secrets(event.Component), r.Secrets(event.Operation)
	event.RequestID, event.Initiator, event.Executor = r.Secrets(event.RequestID), r.Secrets(event.Initiator), r.Secrets(event.Executor)
	event.Outcome, event.ErrorCategory = r.Secrets(event.Outcome), r.Secrets(event.ErrorCategory)
	event.ChildTool = r.Secrets(event.ChildTool)
	if event.Fields != nil {
		fields := make(map[string]string, len(event.Fields))
		for name, value := range event.Fields {
			// redact, remove escape and control characters, redact again
			// (LC-377)
			fields[r.Secrets(name)] = r.All(redact.Clean(r.All(r.SecretsSplit(value))))
		}
		event.Fields = fields
	}
	return event
}

// encode returns the stderr line and the file line of an event.
func (l *Logger) encode(event Event) (stderr, file []byte) {
	event = event.fit()
	file = event.encodeJSON()
	if l.config.Format == Plain {
		return event.encodePlain(), file
	}
	return file, file
}

// number assigns the next sequence of the scope and encodes the event. It
// runs inside the stderr sink's lock, so sequence and written order agree.
func (l *Logger) number(item queued) (stderr, file []byte) {
	item.event.Sequence = item.scope.sequence()
	return l.encode(item.event)
}

func (l *Logger) emit(scope *Scope, event Event, stderrOnly bool) {
	l.send.RLock()
	defer l.send.RUnlock()
	if l.closed || event.Severity < l.minimum {
		return
	}
	l.reportDropped(scope)
	prepared, ok := l.prepare(scope, event)
	if !ok {
		return
	}
	l.submit(queued{event: prepared, scope: scope, stderrOnly: stderrOnly})
}

// submit queues an item. When the queue is full (LOG-033): queued trace and
// debug events are dropped first to make room for info; trace and debug are
// dropped; info waits for room up to the direct-write limit; warn and error
// go to stderr directly within that limit.
func (l *Logger) submit(item queued) {
	var timer *time.Timer
	for {
		l.queueMu.Lock()
		if len(l.items) < l.config.Limits.Capacity {
			l.push(item)
			l.queueMu.Unlock()
			return
		}
		severity := item.event.Severity
		if severity == Info && l.evictLow() {
			l.push(item)
			l.queueMu.Unlock()
			return
		}
		space := l.space
		l.queueMu.Unlock()
		switch {
		case severity >= Warn:
			l.writeDirect(item)
			return
		case severity < Info:
			l.countDropped(1)
			return
		}
		if timer == nil {
			timer = time.NewTimer(l.config.Limits.DirectWrite)
			defer timer.Stop()
		}
		select {
		case <-space:
		case <-timer.C:
			l.countDropped(1)
			return
		}
	}
}

// push appends an item; the caller holds queueMu.
func (l *Logger) push(item queued) {
	l.items = append(l.items, item)
	l.wake.Signal()
}

// evictLow removes the oldest queued trace event, else the oldest debug
// event, and counts it as dropped; the caller holds queueMu.
func (l *Logger) evictLow() bool {
	for _, severity := range []Severity{Trace, Debug} {
		for index, queuedItem := range l.items {
			if queuedItem.event.Severity == severity {
				l.items = append(l.items[:index], l.items[index+1:]...)
				l.countDropped(1)
				return true
			}
		}
	}
	return false
}

func (l *Logger) countDropped(n int) {
	l.state.Lock()
	l.dropped += n
	l.state.Unlock()
}

// reportDropped queues one logging.dropped event with the count once the
// queue has room. The caller holds the send lock for reading.
func (l *Logger) reportDropped(scope *Scope) {
	l.queueMu.Lock()
	full := len(l.items) >= l.config.Limits.Capacity
	l.queueMu.Unlock()
	if full || Warn < l.minimum {
		return
	}
	l.state.Lock()
	count := l.dropped
	l.dropped = 0
	l.state.Unlock()
	if count == 0 {
		return
	}
	prepared, _ := l.prepare(scope, Event{Severity: Warn, Name: "logging.dropped", Component: "logging",
		Fields: map[string]string{"count": strconv.Itoa(count)}})
	l.submit(queued{event: prepared, scope: scope})
}

// writeDirect writes an item to stderr past the queue, waiting at most the
// direct-write limit for a sink that blocks. The file line is handed to the
// writer, which appends it to the file (LOG-012). The writer does not exit
// while a direct write is in flight; Close's flush limit bounds that wait.
func (l *Logger) writeDirect(item queued) {
	written := make(chan struct{})
	l.queueMu.Lock()
	l.directInFlight++
	l.queueMu.Unlock()
	go func() {
		defer close(written)
		file := l.stderr.write(func() ([]byte, []byte) { return l.number(item) })
		l.queueMu.Lock()
		if file != nil && !item.stderrOnly {
			l.directToFile = append(l.directToFile, file)
		}
		l.directInFlight--
		l.wake.Signal()
		l.queueMu.Unlock()
	}()
	timer := time.NewTimer(l.config.Limits.DirectWrite)
	defer timer.Stop()
	select {
	case <-written:
	case <-timer.C:
	}
}

// write is the single consumer of the queue. A file sink failure is
// reported once, directly on stderr, with the next sequence of the request
// whose event failed.
func (l *Logger) write() {
	defer close(l.done)
	var scope *Scope
	for {
		l.queueMu.Lock()
		for len(l.items) == 0 && len(l.directToFile) == 0 && (!l.queueClosed || l.directInFlight > 0) {
			l.wake.Wait()
		}
		if len(l.items) == 0 && len(l.directToFile) == 0 {
			l.queueMu.Unlock()
			return
		}
		var item queued
		haveItem := len(l.items) > 0
		if haveItem {
			item = l.items[0]
			l.items = l.items[1:]
			close(l.space)
			l.space = make(chan struct{})
		}
		l.queueMu.Unlock()
		if haveItem {
			scope = item.scope
			file := l.stderr.write(func() ([]byte, []byte) { return l.number(item) })
			l.appendFile(item.scope, file, item.stderrOnly)
		}
		// Events written directly meanwhile are appended after the item in
		// progress. Usually that item has the lower sequence; if a direct
		// write took the stderr lock first, the two lines are in the file in
		// the opposite order. Every line carries its sequence (LOG-003).
		l.queueMu.Lock()
		pending := l.directToFile
		l.directToFile = nil
		l.queueMu.Unlock()
		for _, line := range pending {
			l.appendFile(scope, line, false)
		}
	}
}

func (l *Logger) appendFile(scope *Scope, line []byte, stderrOnly bool) {
	if stderrOnly || line == nil || l.config.File == nil || l.FileSinkFailed() {
		return
	}
	if err := l.config.File.Append(line); err != nil {
		l.failWrite(scope, err)
	}
}

func (l *Logger) failWrite(scope *Scope, err error) {
	reason := "write_failed"
	if err == ErrInsecureMode {
		reason = "insecure_mode"
	}
	l.state.Lock()
	send := !l.failureSent
	l.fileFailed, l.failure, l.failureSent = true, reason, true
	l.state.Unlock()
	if !send || scope == nil {
		return
	}
	if prepared, ok := l.prepare(scope, degradedEvent(reason)); ok {
		item := queued{event: prepared, scope: scope, stderrOnly: true}
		l.stderr.write(func() ([]byte, []byte) { return l.number(item) })
	}
}

// Close flushes the sinks for at most the flush limit (LOG-034). If the
// flush does not complete, it writes logging.flush_incomplete directly to
// stderr. Events emitted after Close are discarded.
func (l *Logger) Close(scope *Scope) {
	l.send.RLock()
	if !l.closed {
		l.reportDropped(scope)
	}
	l.send.RUnlock()
	l.send.Lock()
	if l.closed {
		l.send.Unlock()
		return
	}
	l.closed = true
	l.queueMu.Lock()
	l.queueClosed = true
	l.wake.Broadcast()
	l.queueMu.Unlock()
	l.send.Unlock()
	timer := time.NewTimer(l.config.Limits.Flush)
	defer timer.Stop()
	select {
	case <-l.done:
		return
	case <-timer.C:
	}
	prepared, ok := l.prepare(scope, Event{Severity: Warn, Name: "logging.flush_incomplete", Component: "logging",
		Fields: map[string]string{"sink": "file"}})
	if ok {
		l.writeDirect(queued{event: prepared, scope: scope, stderrOnly: true})
	}
}

// stderrSink writes whole lines to stderr. A closed stderr or a reader that
// has gone ends stderr output silently: no event, no warning (LOG-032).
type stderrSink struct {
	mu     sync.Mutex
	out    io.Writer
	failed bool
}

// write numbers and writes one event. build runs inside the sink's lock and
// returns the stderr line and the file line; write returns the file line.
func (s *stderrSink) write(build func() (stderr, file []byte)) []byte {
	s.mu.Lock()
	defer s.mu.Unlock()
	stderr, file := build()
	if s.failed || s.out == nil {
		return file
	}
	if _, err := s.out.Write(stderr); err != nil {
		s.failed = true
	}
	return file
}

// WriteRejection writes one settings.rejected event directly to stderr in
// the format of logging.rejectionFormat, with sequence 0 (LOG-006).
func WriteRejection(out io.Writer, format Format, requestID string, fields map[string]string, redactor *redact.Redactor, now time.Time) {
	logger := &Logger{config: Config{Redactor: redactor, Format: format}}
	event := RejectedEvent(fields)
	event.Timestamp, event.RequestID = now, requestID
	stderr, _ := logger.encode(logger.redact(event))
	_, _ = out.Write(stderr)
}

// EmitStderr sends an event of this scope to stderr only, as LOG-006
// requires for settings.rejected.
func (s *Scope) EmitStderr(event Event) {
	s.logger.emit(s, event, true)
}

// RejectedEvent is the settings.rejected event with the given fields.
func RejectedEvent(fields map[string]string) Event {
	return Event{Severity: Error, Name: "settings.rejected", Component: "settings", Executor: Executor,
		Outcome: "failed", ErrorCategory: "invalid_input", Fields: fields}
}
