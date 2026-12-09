package usecase

import (
	"bytes"
	"context"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logread"
)

func TestFitLogsDropsOldestEntriesAndReportsBytes(t *testing.T) {
	var entries []logread.Entry
	for i := 0; i < 200; i++ {
		entries = append(entries, logread.Entry{Text: strings.Repeat("a<b>&", 400), Event: "x.y"})
	}
	res := contract.NewResult(contract.ReadLogs, "r1", "cli")
	res.Outcome = contract.Succeeded
	res.Target = &contract.Target{Scope: "local", WorkspaceRoot: "/p"}
	res.InputDigest = FileDigest("/x")
	res.Data = logread.Data{Source: "aibox", Entries: entries, Returned: len(entries), TruncatedBy: []string{}, Untrusted: true, ObservedAt: "2026-01-01T00:00:00Z"}
	fit := logread.Fit(res)
	data := fit.Data.(logread.Data)
	if n := len(logread.Compact(fit)); n > logread.ResultBytes || n < logread.ResultBytes-4096 {
		t.Fatalf("envelope %d bytes", n)
	}
	if !data.Truncated || data.TruncatedBy[len(data.TruncatedBy)-1] != logread.ByBytes || data.Returned != len(data.Entries) || data.Returned >= 200 {
		t.Fatalf("%+v", data.TruncatedBy)
	}
	if bytes.Contains(logread.Compact(fit), []byte("\\u003c")) {
		t.Fatal("serialization escapes HTML")
	}
}

type okHealth struct{}

func (okHealth) FileSinkFailed() bool { return false }

func TestExecuteRecoversAPanickingBody(t *testing.T) {
	op := Operation{Name: contract.ReadLogs, Class: Read, RequestID: "r1", Initiator: "mcp", TimeLimit: time.Second}
	res := Execute(context.Background(), op, okHealth{}, func(context.Context) contract.Result { panic("boom") })
	if res.Outcome != contract.Failed || res.Error == nil || res.Error.Code != contract.CodeInternalError {
		t.Fatalf("%+v", res)
	}
}
