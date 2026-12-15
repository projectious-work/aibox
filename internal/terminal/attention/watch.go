package attention

import (
	"os"
	"time"
)

// WatchLimitSeconds is the longest a codex question is watched (TW-140).
const WatchLimitSeconds = 28800

// WatchCodexQuestion polls the transcript once per second and, when a record
// was appended after the start, signals working for the pane if its state is
// still the question with the same updated value. A changed or ended pane ends
// the watch.
func WatchCodexQuestion(e Env, pane, transcript string, updated int64, sleep func(time.Duration), limit int) bool {
	info, err := os.Stat(transcript)
	if err != nil || !info.Mode().IsRegular() {
		return false
	}
	offset := info.Size()
	for i := 0; i < limit; i++ {
		sleep(time.Second)
		ps, ok, err := e.Backend.Pane(pane)
		if err != nil || !ok || ps.State != "question" || !ps.HasUpdated || ps.Updated != updated {
			return false
		}
		if appended(transcript, &offset) {
			cfg, err := e.Backend.Config()
			if err != nil {
				return false
			}
			// the pane may have changed while the file was read
			again, ok, _ := e.Backend.Pane(pane)
			if !ok || again.State != "question" || again.Updated != updated {
				return false
			}
			Apply(&ps.Pane, Signal{State: "working", Harness: ps.Harness, HarnessSet: true, Agent: ps.AgentModel, Effort: ps.AgentEffort, Task: ps.Task}, cfg, e.Now().Unix())
			if err := e.Backend.SetPane(pane, ps.Pane); err != nil {
				return false
			}
			_ = evaluate(e, cfg, ps, true)
			return true
		}
	}
	return false
}

// appended reports whether a complete line was appended after offset (at most
// 64 KiB are read) and advances offset past the lines read.
func appended(path string, offset *int64) bool {
	f, err := os.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || info.Size() <= *offset {
		return false
	}
	buf := make([]byte, MaxPayload)
	n, _ := f.ReadAt(buf, *offset)
	if n == 0 {
		return false
	}
	for i := 0; i < n; i++ {
		if buf[i] == '\n' {
			*offset += int64(i + 1)
			return true
		}
	}
	return false
}
