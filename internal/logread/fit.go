package logread

import (
	"encoding/json"

	"github.com/projectious-work/aibox/internal/contract"
)

// Fit drops the oldest entries until the single compact serialization of
// the envelope is at most ResultBytes, and then reports bytes in
// truncatedBy (readLogs.limits.resultBytes).
func Fit(result contract.Result) contract.Result {
	data, ok := result.Data.(Data)
	if !ok {
		return result
	}
	size := func(d Data) int {
		r := result
		r.Data = d
		return len(Compact(r))
	}
	// The budget keeps room for the warning that an adapter may still add
	// (log_sink_degraded), so the final envelope is within ResultBytes.
	const reserve = 32
	if size(data) <= ResultBytes-reserve {
		return result
	}
	all := data.Entries
	// the least number of oldest entries to drop (size shrinks with each one)
	lo, hi := 0, len(all)
	for lo < hi {
		mid := (lo + hi) / 2
		trial := data
		trial.Entries, trial.Returned = all[mid:], len(all)-mid
		trial.Truncated, trial.TruncatedBy = true, append(append([]string{}, data.TruncatedBy...), ByBytes)
		if size(trial) <= ResultBytes-reserve {
			hi = mid
		} else {
			lo = mid + 1
		}
	}
	entries := all[lo:]
	data.Entries = append([]Entry{}, entries...)
	data.Returned = len(data.Entries)
	data.Truncated = true
	data.TruncatedBy = append(data.TruncatedBy, ByBytes)
	result.Data = data
	return result
}

// Compact is the single compact, non-HTML-escaping serialization of an
// envelope (protocol.messageLimit.outbound).
func Compact(result any) []byte {
	var buf []byte
	w := &byteWriter{buf: &buf}
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(result); err != nil {
		return nil
	}
	if n := len(buf); n > 0 && buf[n-1] == '\n' {
		buf = buf[:n-1]
	}
	return buf
}

type byteWriter struct{ buf *[]byte }

func (w *byteWriter) Write(p []byte) (int, error) { *w.buf = append(*w.buf, p...); return len(p), nil }
