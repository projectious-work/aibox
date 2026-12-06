package lifecycle

import (
	"context"
	"errors"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logread"
	"github.com/projectious-work/aibox/internal/redact"
)

// The messages of fixtures/results for read_logs with the source runtime.
const (
	msgLogsIdentity = "The container named by the request is not the container that carries the labels of this workspace; nothing was read."
	msgLogsChild    = "The runtime command that reads the log exited with a failure; inspect the environment."
	msgLogsCancel   = "The read was cancelled; it has no effect to inspect."
	msgLogsTimeout  = "The time limit ended during the read; it has no effect to inspect."
	msgLogsNoBox    = "The environment has no container whose log could be read; inspect the environment."
)

// parseReadLogs is the request validation of read_logs with the source runtime.
func (f *flow) parseReadLogs() *contract.Result {
	req := f.req
	f.op = contract.InvalidRequest
	if !requestIDPattern.MatchString(req.RequestID) {
		f.req.RequestID = "lc-invalid"
		return f.fail(CodeInvalidInput, contract.Failed, "The request could not be parsed.")
	}
	if req.Initiator != InitiatorCLI && req.Initiator != InitiatorMCP {
		f.req.Initiator = InitiatorMCP
		return f.fail(CodeInvalidInput, contract.Failed, "The request has no initiator.")
	}
	if req.ResourceID == "" {
		return f.fail(CodeInvalidInput, contract.Failed, "The source runtime needs a resource ID; read the ID with the status command or inspect_environment.")
	}
	if !ValidContainerID(req.ResourceID) {
		return f.fail(CodeInvalidInput, contract.Failed, "resourceId is not a full container ID.")
	}
	if req.ExpectedInputDigest != "" && !digestPattern.MatchString(req.ExpectedInputDigest) {
		return f.fail(CodeInvalidInput, contract.Failed, "expectedInputDigest is not a sha256 digest.")
	}
	if req.LogTail < 1 || req.LogTail > logread.MaxTail {
		return f.fail(CodeInvalidInput, contract.Failed, "tailLines is outside 1 to 1000.")
	}
	if req.LogSince != "" {
		if _, err := time.Parse(time.RFC3339Nano, req.LogSince); err != nil {
			return f.fail(CodeInvalidInput, contract.Failed, "since is not an RFC 3339 timestamp.")
		}
	}
	f.op = contract.ReadLogs
	return nil
}

// readLogs is the runtime source: the policy and digest checks, discovery and
// identity, then the one child. It takes no lock and writes no record.
func (f *flow) readLogs() *contract.Result {
	if res := f.prepare(); res != nil {
		return res
	}
	primary := f.disc.Primary()
	if primary == nil {
		return f.fail(CodeUnsupportedState, contract.Refused, msgLogsNoBox)
	}
	if primary.ID != f.req.ResourceID {
		return f.fail(CodeIdentityChanged, contract.Refused, msgLogsIdentity)
	}
	// The identity is read again just before the one child, so that a swap
	// between the discovery and the call cannot send the call to another
	// container (OI-106).
	if again, err := f.rt.Discover(f.ctx, f.envSpec); err != nil {
		switch {
		case errors.Is(f.ctx.Err(), context.DeadlineExceeded):
			return f.fail(CodeTimeout, contract.TimedOut, msgLogsTimeout)
		case f.ctx.Err() != nil:
			return f.fail(CodeCancelled, contract.Cancelled, msgLogsCancel)
		}
		return f.fromError(err)
	} else if p2 := again.Primary(); p2 == nil || p2.ID != f.req.ResourceID {
		return f.fail(CodeIdentityChanged, contract.Refused, msgLogsIdentity)
	}
	f.targetID = primary.ID
	observed := f.now()
	out, err := f.rt.Logs(f.ctx, primary.ID, f.req.LogTail+1, f.req.LogSince)
	switch {
	case errors.Is(err, context.DeadlineExceeded) || f.ctx.Err() == context.DeadlineExceeded:
		return f.fail(CodeTimeout, contract.TimedOut, msgLogsTimeout)
	case errors.Is(err, context.Canceled) || f.ctx.Err() != nil:
		return f.fail(CodeCancelled, contract.Cancelled, msgLogsCancel)
	case err != nil:
		return f.fail(CodeChildFailed, contract.Failed, msgLogsChild)
	}
	data := buildRuntimeLogs(f.s.cfg.Redactor, out, primary.ID, f.req.LogTail, observed)
	fitted := logread.Fit(*f.ok(contract.Succeeded, data, nil))
	return &fitted
}

type streamLine struct {
	ts     time.Time
	rawTS  string
	stream string
	order  int
	text   string
}

var tsPrefix = regexp.MustCompile(`^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})) ?`)

// streamLines splits one stream. A line without a leading RFC 3339 timestamp
// takes that of the previous line of its stream, and the first one the
// observation time. Where the retained tail dropped bytes, the first line is
// dropped (it may be partial).
func streamLines(text, stream string, truncated bool, observed time.Time) []streamLine {
	if text == "" {
		return nil
	}
	lines := strings.Split(strings.TrimSuffix(text, "\n"), "\n")
	if truncated && len(lines) > 0 {
		lines = lines[1:]
	}
	var out []streamLine
	prevTS, prevRaw := observed, observed.UTC().Format(time.RFC3339)
	for i, line := range lines {
		line = strings.TrimSuffix(line, "\r")
		entry := streamLine{ts: prevTS, rawTS: prevRaw, stream: stream, order: i, text: line}
		if m := tsPrefix.FindStringSubmatch(line); m != nil {
			if t, err := time.Parse(time.RFC3339Nano, m[1]); err == nil {
				entry.ts, entry.rawTS, entry.text = t, m[1], line[len(m[0]):]
				prevTS, prevRaw = t, m[1]
			}
		}
		out = append(out, entry)
	}
	return out
}

func buildRuntimeLogs(r *redact.Redactor, out CallResult, container string, tail int, observed time.Time) logread.Data {
	lines := append(streamLines(out.Stdout, "stdout", out.Truncated, observed), streamLines(out.Stderr, "stderr", out.StderrTruncated, observed)...)
	sort.SliceStable(lines, func(i, j int) bool {
		a, b := lines[i], lines[j]
		if !a.ts.Equal(b.ts) {
			return a.ts.Before(b.ts)
		}
		if a.stream != b.stream {
			return a.stream == "stdout"
		}
		return a.order < b.order
	})
	data := logread.Data{Source: "runtime", Container: container, Entries: []logread.Entry{}, TruncatedBy: []string{}, Untrusted: true,
		ObservedAt: observed.UTC().Format(time.RFC3339)}
	if len(lines) > tail {
		lines = lines[len(lines)-tail:]
		data.Truncated = true
		data.TruncatedBy = append(data.TruncatedBy, logread.ByLines)
	}
	cutAny := false
	for _, l := range lines {
		text, cut := logread.Process(r, l.text)
		cutAny = cutAny || cut
		data.Entries = append(data.Entries, logread.Entry{Text: text, Timestamp: l.rawTS, Stream: l.stream})
	}
	if cutAny {
		data.Truncated = true
		data.TruncatedBy = append(data.TruncatedBy, logread.ByLineLength)
	}
	if out.Truncated || out.StderrTruncated {
		data.Truncated = true
		data.TruncatedBy = append(data.TruncatedBy, logread.ByChildTail)
	}
	data.Returned = len(data.Entries)
	return data
}
