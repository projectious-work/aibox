package output

import (
	"encoding/json"
	"fmt"
	"maps"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
)

// writeLocal adds what a person needs of verify_target (the targets), read_logs (the entries), refresh_workspace (the changed files and what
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
	case contract.VerifyTarget:
		write = writeTargets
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

func writeTargets(b *strings.Builder, encoded []byte) {
	var data struct {
		Infrastructure struct {
			URI         string `json:"uri"`
			CompletedAt string `json:"completedAt"`
		} `json:"infrastructure"`
		Trust   string   `json:"trust"`
		Signers []string `json:"signers"`
		Targets map[string]struct {
			Capabilities []string `json:"capabilities"`
			Endpoints    []struct {
				Protocol   string `json:"protocol"`
				Network    string `json:"network"`
				Address    string `json:"address"`
				Port       int    `json:"port"`
				User       string `json:"user"`
				Credential string `json:"credential"`
				Trust      string `json:"trust"`
			} `json:"endpoints"`
		} `json:"targets"`
	}
	if json.Unmarshal(encoded, &data) != nil {
		return
	}
	fmt.Fprintf(b, "  infrastructure run: %s\n  completed: %s\n  trust: %s", data.Infrastructure.URI, data.Infrastructure.CompletedAt, data.Trust)
	if len(data.Signers) > 0 {
		fmt.Fprintf(b, " by %s", strings.Join(data.Signers, ", "))
	}
	b.WriteString("\n")
	for _, name := range slices.Sorted(maps.Keys(data.Targets)) {
		target := data.Targets[name]
		fmt.Fprintf(b, "  target %s: %s\n", name, strings.Join(target.Capabilities, ", "))
		for _, e := range target.Endpoints {
			address := e.Address
			if e.User != "" {
				address = e.User + "@" + address
			}
			fmt.Fprintf(b, "    %s %s port %d (%s), credential %s, trust %s\n", e.Protocol, address, e.Port, e.Network, e.Credential, e.Trust)
		}
	}
	b.WriteString("  This confirms what the producer recorded. It does not prove that the infrastructure still exists unchanged, and it gives no permission.\n")
}
