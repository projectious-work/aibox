package logging

import (
	"sync"
	"testing"
	"time"
)

// gatedWriter blocks every write until release is called.
type gatedWriter struct {
	buf     syncBuffer
	mu      sync.Mutex
	gate    chan struct{}
	entered chan struct{}
}

func newGatedWriter() *gatedWriter {
	return &gatedWriter{gate: make(chan struct{}), entered: make(chan struct{}, 1)}
}

func (w *gatedWriter) Write(p []byte) (int, error) {
	w.mu.Lock()
	gate := w.gate
	w.mu.Unlock()
	if gate != nil {
		select {
		case w.entered <- struct{}{}:
		default:
		}
		<-gate
	}
	return w.buf.Write(p)
}

func (w *gatedWriter) release() {
	w.mu.Lock()
	gate := w.gate
	w.gate = nil
	w.mu.Unlock()
	close(gate)
}

func TestTimedOutDirectWriteReachesFileWhenCloseFollows(t *testing.T) {
	// LOG-012, LOG-033, LOG-034: a warn event written directly while the queue
	// is full and stderr is stalled reaches the file even when Close starts
	// before stderr recovers; otherwise Close reports logging.flush_incomplete.
	for run := range 50 {
		stderr := newGatedWriter()
		file := &recordingFile{}
		logger := Start(Config{Level: "trace", Format: JSONL, Stderr: stderr, File: file, Now: fixedClock,
			Limits: Limits{Capacity: 1, Flush: 2 * time.Second, DirectWrite: 20 * time.Millisecond}})
		scope := logger.Scope("r")
		scope.Emit(Event{Severity: Info, Name: "a", Component: "usecase"})
		<-stderr.entered
		scope.Emit(Event{Severity: Info, Name: "b", Component: "usecase"})
		scope.Emit(Event{Severity: Warn, Name: "w", Component: "usecase"}) // direct write; times out
		closed := make(chan struct{})
		go func() { logger.Close(scope); close(closed) }()
		time.Sleep(5 * time.Millisecond)
		stderr.release()
		<-closed

		file.mu.Lock()
		inFile := map[string]bool{}
		for _, line := range file.lines {
			inFile[line] = true
		}
		file.mu.Unlock()
		incomplete := false
		var missing []string
		for _, line := range stderr.buf.lines() {
			switch decode(t, line)["event"] {
			case "logging.flush_incomplete":
				incomplete = true
			default:
				if !inFile[line] {
					missing = append(missing, line)
				}
			}
		}
		if len(missing) > 0 && !incomplete {
			t.Fatalf("run %d: events on stderr but not in the file, and no flush_incomplete: %v", run, missing)
		}
	}
}
