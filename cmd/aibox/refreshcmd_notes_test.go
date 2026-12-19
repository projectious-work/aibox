package main

import (
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
)

// TW-194, J-TW-29: the human output of a refresh that changed yazi files names the restart of a running Yazi.
func TestRefreshNotesNameTheYaziRestart(t *testing.T) {
	h := host{}
	res := contract.Result{Operation: contract.RefreshWorkspace, Outcome: contract.Succeeded,
		Data: refresh.Data{ChangedFiles: []string{"file:aibox/generated/abc123abc123/yazi/init.lua", "file:aibox/generated/abc123abc123/tmux/tmux.conf"}}}
	notes := strings.Join(h.notes(res), "\n")
	if !strings.Contains(notes, "Yazi") || !strings.Contains(notes, "restarted") {
		t.Fatalf("no restart note for changed yazi files: %q", notes)
	}
	res.Data = refresh.Data{ChangedFiles: []string{"file:aibox/generated/abc123abc123/tmux/tmux.conf"}}
	if got := h.notes(res); len(got) != 0 {
		t.Fatalf("a refresh without yazi files has a note: %q", got)
	}
}
