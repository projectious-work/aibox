package output

import (
	"encoding/json"
	"fmt"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
)

// writeLocal adds what a person needs of read_logs (the entries), refresh_workspace (the changed files and what
// has to be restarted or rebuilt) and inspect_operation (the state of the recorded operation). Its wording is not
// a contract (D6). The strings are those of the cleaned result: a log entry cannot break a line.
func writeLocal(b *strings.Builder, result contract.Result, encoded []byte) {
	var write func(*strings.Builder, []byte)
	switch result.Operation {
	case contract.ReadLogs:
		write = writeLogs
	case contract.RefreshWorkspace:
		write = writeRefresh
	case contract.InspectOperation:
		write = writeOperation
	default:
		return
	}
	var envelope struct {
		Data json.RawMessage `json:"data"`
	}
	if json.Unmarshal(encoded, &envelope) == nil && len(envelope.Data) > 0 && string(envelope.Data) != "null" {
		write(b, envelope.Data)
	}
}

func writeLogs(b *strings.Builder, encoded []byte) {
	var data struct {
		Source  string `json:"source"`
		Entries []struct {
			Text      string `json:"text"`
			Timestamp string `json:"timestamp"`
			Stream    string `json:"stream"`
			Event     string `json:"event"`
		} `json:"entries"`
		Returned     int      `json:"returned"`
		TruncatedBy  []string `json:"truncatedBy"`
		SkippedLines int      `json:"skippedLines"`
	}
	if json.Unmarshal(encoded, &data) != nil {
		return
	}
	fmt.Fprintf(b, "  source: %s\n  entries: %d (untrusted text)\n", data.Source, data.Returned)
	for _, entry := range data.Entries {
		b.WriteString("   ")
		for _, part := range []string{entry.Timestamp, entry.Stream, entry.Event, entry.Text} {
			if part != "" {
				b.WriteString(" " + part)
			}
		}
		b.WriteString("\n")
	}
	if len(data.TruncatedBy) > 0 {
		fmt.Fprintf(b, "  truncated by: %s\n", strings.Join(data.TruncatedBy, ", "))
	}
	if data.SkippedLines > 0 {
		fmt.Fprintf(b, "  skipped lines: %d\n", data.SkippedLines)
	}
}

func writeRefresh(b *strings.Builder, encoded []byte) {
	var data struct {
		ChangedFiles           []string `json:"changedFiles"`
		RebuildRequired        bool     `json:"rebuildRequired"`
		SessionRestartRequired bool     `json:"sessionRestartRequired"`
	}
	if json.Unmarshal(encoded, &data) != nil {
		return
	}
	for _, file := range data.ChangedFiles {
		fmt.Fprintf(b, "  changed: %s\n", file)
	}
	fmt.Fprintf(b, "  rebuild required: %t\n  session restart required: %t\n", data.RebuildRequired, data.SessionRestartRequired)
}

func writeOperation(b *strings.Builder, encoded []byte) {
	var data struct {
		OperationID       string            `json:"operationId"`
		OriginalOperation string            `json:"originalOperation"`
		State             string            `json:"state"`
		LastConfirmedStep string            `json:"lastConfirmedStep"`
		CompletedEffects  []contract.Effect `json:"completedEffects"`
		UnknownEffects    []contract.Effect `json:"unknownEffects"`
		NextAction        string            `json:"nextAction"`
		Stale             bool              `json:"stale"`
	}
	if json.Unmarshal(encoded, &data) != nil {
		return
	}
	fmt.Fprintf(b, "  recorded operation: %s %s (%s)\n", data.OriginalOperation, data.OperationID, data.State)
	if data.Stale {
		b.WriteString("  the record is stale\n")
	}
	if data.LastConfirmedStep != "" {
		fmt.Fprintf(b, "  last confirmed step: %s\n", data.LastConfirmedStep)
	}
	fmt.Fprintf(b, "  completed effects: %d, unknown effects: %d\n", len(data.CompletedEffects), len(data.UnknownEffects))
	if data.NextAction != "" {
		fmt.Fprintf(b, "  recorded next action: %s\n", data.NextAction)
	}
}
