package main

import (
	"io"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/sidebar"
)

// ingest limits (records.ingestLimits).
const (
	ingestStdinWait = time.Second
	ingestTotal     = 2 * time.Second
)

// cmdIngest reads one status-line document from standard input and keeps the mapped values in the records (SB-040 to
// SB-049). It prints nothing and exits 0 in every case; a refusal is logged.
func cmdIngest(p process, args []string) int {
	l := p.logger()
	defer l.Close()
	failed := func(reason string) int {
		l.EmitOnce("sidebar.source_failed", map[string]string{"source": sidebar.SourceClaude, "reason": reason}, time.Minute)
		return 0
	}
	f, err := parseFlags(args, []string{"--source"}, nil)
	if err != nil || f["--source"] != sidebar.SourceClaude {
		l.EmitOnce("sidebar.refused", map[string]string{"code": "usage_error"}, time.Minute)
		return 0
	}
	deadline := time.AfterFunc(ingestTotal, func() { os.Exit(0) })
	defer deadline.Stop()

	type readResult struct {
		data []byte
		err  error
	}
	done := make(chan readResult, 1)
	go func() {
		data, err := io.ReadAll(io.LimitReader(p.stdin, sidebar.PayloadMaxBytes+1))
		done <- readResult{data, err}
	}()
	var raw []byte
	select {
	case r := <-done:
		raw = r.data
	case <-time.After(ingestStdinWait):
		return failed("timeout")
	}
	payload, why := sidebar.ParsePayload(raw)
	if why != "" {
		return failed(why)
	}
	env := sidebar.IngestEnv{}
	if pane := p.env("TMUX_PANE"); paneRe.MatchString(pane) {
		env.PaneID = pane
	}
	if parts := strings.Split(p.env("TMUX"), ","); len(parts) >= 2 {
		if pid, err := strconv.Atoi(parts[1]); err == nil && pid > 0 && pid <= 4194304 {
			env.ServerPid = pid
		}
	}
	dir := p.dirs().Records()
	now := p.nowSeconds()
	existing := map[string]sidebar.Record{}
	if env.PaneID != "" {
		if r := sidebar.ReadRecord(dir, sidebar.SessionFile(env.PaneID)); r != nil {
			existing["session"] = r
		}
	}
	if r := sidebar.ReadRecord(dir, sidebar.AccountFile("claude")); r != nil {
		existing["account"] = r
	}
	res := sidebar.Ingest(sidebar.SourceClaude, payload, env, now, existing)
	if res.Outcome == "refused" && res.Reason != nil {
		return failed(*res.Reason) // a document that is no object is invalid_json (fixtures/ingest not-an-object)
	}
	if len(res.Records) == 0 {
		if res.NoPane {
			return failed("no_pane")
		}
		return failed("no_mapped_field")
	}
	if res.NoPane {
		l.EmitOnce("sidebar.source_failed", map[string]string{"source": sidebar.SourceClaude, "reason": "no_pane"}, time.Minute)
	}
	for _, rec := range res.Records {
		name := sidebar.AccountFile(rec.Harness)
		if rec.Scope == "session" {
			name = sidebar.SessionFile(rec.PaneID)
		} else if !sidebar.MergeAccount(existing["account"], rec) {
			continue // SB-045: an older observation never replaces a newer one
		}
		if err := sidebar.WriteRecord(dir, name, rec); err != nil {
			return failed("write_failed")
		}
	}
	return 0
}
