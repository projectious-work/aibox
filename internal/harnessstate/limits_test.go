package harnessstate

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// sized returns a valid definition of exactly size bytes (trailing white space).
func sized(size int) []byte {
	const head = `{"remoteUser":"aibox"}`
	return []byte(head + strings.Repeat(" ", size-len(head)))
}

// SD-3, HS-097: the definition limit is 2 MiB; exactly 2 MiB is read, 2 MiB + 1 is refused.
func TestDefinitionLimitIsTwoMiB(t *testing.T) {
	if MaxDefinitionBytes != 2*1024*1024 {
		t.Fatalf("MaxDefinitionBytes = %d", MaxDefinitionBytes)
	}
	if _, err := FromDeclaration(sized(MaxDefinitionBytes)); err != nil {
		t.Fatalf("exactly 2 MiB must be accepted: %v", err)
	}
	if _, err := FromDeclaration(sized(MaxDefinitionBytes + 1)); !errors.Is(err, ErrTooLarge) {
		t.Fatalf("2 MiB + 1 must be refused: %v", err)
	}
	for size, wantErr := range map[int]bool{MaxDefinitionBytes: false, MaxDefinitionBytes + 1: true} {
		dir := t.TempDir()
		_ = os.MkdirAll(filepath.Join(dir, ".devcontainer"), 0o755)
		if err := os.WriteFile(filepath.Join(dir, ".devcontainer", "devcontainer.json"), sized(size), 0o644); err != nil {
			t.Fatal(err)
		}
		_, exists, err := ReadDefinition(dir)
		if !exists || (err != nil) != wantErr || (wantErr && !errors.Is(err, ErrTooLarge)) {
			t.Fatalf("ReadDefinition of %d bytes: exists=%v err=%v", size, exists, err)
		}
	}
}

// SD-2: a probed projection has neither binaryPresent nor binaryVersionMatches for the host-only
// cursor, and binaryPresent for every container harness. Without --probe neither exists anywhere.
func TestProbeOmitsBinaryMembersForHostOnlyCursor(t *testing.T) {
	declaration := []byte(`{"remoteUser":"aibox","features":{"ghcr.io/projectious-work/aibox-features/ai/claude:1":{}},
 "customizations":{"aibox":{"harnesses":{"order":["claude","cursor"]}}}}`)
	state, err := FromDeclaration(declaration)
	if err != nil {
		t.Fatal(err)
	}
	rows := func(s any) map[string]map[string]any {
		data, _ := json.Marshal(s)
		var doc struct {
			Harnesses []map[string]any `json:"harnesses"`
		}
		if err := json.Unmarshal(data, &doc); err != nil {
			t.Fatal(err)
		}
		out := map[string]map[string]any{}
		for _, row := range doc.Harnesses {
			out[row["id"].(string)] = row
		}
		return out
	}
	for id, row := range rows(state) {
		if _, ok := row["binaryPresent"]; ok {
			t.Errorf("static %s has binaryPresent", id)
		}
		if _, ok := row["binaryVersionMatches"]; ok {
			t.Errorf("static %s has binaryVersionMatches", id)
		}
	}
	probed := rows(Probe(state, ProbeConfig{BinDir: t.TempDir()}))
	cursor, ok := probed["cursor"]
	if !ok {
		t.Fatalf("no cursor row: %v", probed)
	}
	if _, ok := cursor["binaryPresent"]; ok {
		t.Errorf("probed cursor has binaryPresent")
	}
	if _, ok := cursor["binaryVersionMatches"]; ok {
		t.Errorf("probed cursor has binaryVersionMatches")
	}
	if present, ok := probed["claude"]["binaryPresent"]; !ok || present != false {
		t.Errorf("probed claude must have binaryPresent false: %v", probed["claude"])
	}
}
