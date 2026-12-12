package sessionlog

import (
	"bufio"
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func TestEventsFollowTheTableAndTheEventSchema(t *testing.T) {
	state := t.TempDir()
	now := time.Date(2026, 12, 12, 10, 0, 0, 0, time.UTC)
	l := Open(state, "/unused", "demo", func() time.Time { return now })
	l.Emit("session.created", map[string]string{"session": "demo", "layout": "dev", "message": "secret text"})
	l.Emit("attention.changed", map[string]string{"state": "question\x1b"})
	l.Emit("not.an.event", nil)
	l.Close()
	f, err := os.Open(Path(state, ""))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	var events []map[string]any
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		var m map[string]any
		if err := json.Unmarshal(sc.Bytes(), &m); err != nil {
			t.Fatal(err)
		}
		events = append(events, m)
	}
	if len(events) != 2 {
		t.Fatalf("%d events, the unknown one must be dropped", len(events))
	}
	e := events[0]
	if e["schemaVersion"] != "aibox.log-event/v1" || e["severity"] != "info" || e["component"] != "aibox-tmux" ||
		!strings.HasPrefix(e["requestId"].(string), "session:demo:") || e["sequence"].(float64) != 0 || events[1]["sequence"].(float64) != 1 {
		t.Fatalf("%v", e)
	}
	if fields := e["fields"].(map[string]any); len(fields) != 2 {
		t.Fatalf("only the fields of the table are kept: %v", fields)
	}
	if events[1]["severity"] != "debug" || events[1]["fields"].(map[string]any)["state"] != "question" {
		t.Fatalf("%v", events[1])
	}
	if info, _ := os.Stat(Path(state, "")); info.Mode().Perm() != 0o600 {
		t.Fatalf("mode %v", info.Mode().Perm())
	}
}

func TestUnopenableLogNeverFailsTheCaller(t *testing.T) {
	f := t.TempDir() + "/file"
	_ = os.WriteFile(f, nil, 0o600)
	l := Open(f, "", "demo", nil) // the state directory is a file
	l.Emit("session.created", nil)
	l.Close()
	var none *Logger
	none.Emit("session.created", nil)
}
