package logread

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/redact"
)

const logsDir = "../../docs/specs/operator-interface/v6/fixtures/logs"

type windowCase struct {
	ID               string   `json:"id"`
	TailLines        int      `json:"tailLines"`
	Since            string   `json:"since"`
	ExpectRequestIDs []string `json:"expectRequestIds"`
	Truncated        bool     `json:"truncated"`
	TruncatedBy      []string `json:"truncatedBy"`
	SkippedLines     int      `json:"skippedLines"`
	ExpectCount      *int     `json:"expectCount"`
}

func TestWindowsOfTheFixtureLog(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join(logsDir, "expected.json"))
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Current string       `json:"currentRequestId"`
		Cases   []windowCase `json:"cases"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}
	for _, c := range doc.Cases {
		t.Run(c.ID, func(t *testing.T) {
			data, warnings, err := ReadAibox(redact.New(nil, ""), filepath.Join(logsDir, "aibox.log"),
				Window{Tail: c.TailLines, Since: c.Since, Current: doc.Current}, time.Unix(0, 0))
			if err != nil {
				t.Fatal(err)
			}
			var ids []string
			for _, e := range data.Entries {
				var ev struct {
					RequestID string `json:"requestId"`
				}
				_ = json.Unmarshal([]byte(e.Text), &ev)
				ids = append(ids, ev.RequestID)
				if strings.Contains(e.Text, "ghp_AAAA") {
					t.Error("the canary survived")
				}
			}
			if c.ExpectRequestIDs != nil && !reflect.DeepEqual(ids, c.ExpectRequestIDs) {
				t.Errorf("ids %v, want %v", ids, c.ExpectRequestIDs)
			}
			if data.Truncated != c.Truncated || !reflect.DeepEqual(data.TruncatedBy, orEmpty(c.TruncatedBy)) || data.SkippedLines != c.SkippedLines {
				t.Errorf("truncated %v by %v skipped %d, want %v %v %d", data.Truncated, data.TruncatedBy, data.SkippedLines, c.Truncated, c.TruncatedBy, c.SkippedLines)
			}
			if len(warnings) != 0 || data.Returned != len(data.Entries) || !data.Untrusted {
				t.Errorf("warnings %v returned %d", warnings, data.Returned)
			}
		})
	}
}

func orEmpty(s []string) []string {
	if s == nil {
		return []string{}
	}
	return s
}

func TestProcessOrder(t *testing.T) {
	r := redact.New(nil, "")
	canary := "ghp_" + strings.Repeat("A", 36)
	// an escape sequence that splits a secret: removal joins it, the second redaction catches it
	split := "ghp_" + strings.Repeat("A", 18) + "\x1b[0m" + strings.Repeat("A", 18)
	text, _ := Process(r, split)
	if strings.Contains(text, "AAAA") || text != "[redacted]" {
		t.Errorf("split secret: %q", text)
	}
	// a cut that leaves a prefix with a secret shape
	long := strings.Repeat("x", TextMaxChars+30) + " " + canary
	text, cut := Process(r, long)
	if !cut || strings.Contains(text, "ghp_A") || len([]rune(text)) != TextMaxChars {
		t.Errorf("cut secret: cut=%v tail=%q", cut, text[len(text)-40:])
	}
	if got, _ := Process(r, "a\x1b]0;title\x07b\tc\x7fd"); got != "ab c d" {
		t.Errorf("controls: %q", got)
	}
	if text, cut := Process(r, strings.Repeat("é", 5000)); !cut || len([]rune(text)) != TextMaxChars {
		t.Error("cut counts characters")
	}
}

func TestMissingSourceAndSkippedUnterminated(t *testing.T) {
	dir := t.TempDir()
	if _, _, err := ReadAibox(redact.New(nil, ""), filepath.Join(dir, "none.log"), Window{Tail: 5}, time.Now()); err != ErrNoSource {
		t.Fatalf("err %v", err)
	}
	line := `{"schemaVersion":"aibox.log-event/v1","timestamp":"2026-01-01T00:00:01Z","severity":"info","event":"a.b","component":"c","requestId":"r1","sequence":1}`
	file := filepath.Join(dir, "x.log")
	if err := os.WriteFile(file, []byte(line+"\n\n"+line), 0o600); err != nil {
		t.Fatal(err)
	}
	// a symbolic link to the final member is not followed
	if err := os.Symlink(file, filepath.Join(dir, "x.log.1")); err != nil {
		t.Fatal(err)
	}
	data, _, err := ReadAibox(redact.New(nil, ""), file, Window{Tail: 5}, time.Now())
	if err != nil || data.Returned != 1 || data.SkippedLines != 2 {
		t.Fatalf("%+v %v", data, err)
	}
}

func TestSymbolicLinkAsTheLogFileIsNotRead(t *testing.T) {
	dir := t.TempDir()
	line := `{"schemaVersion":"aibox.log-event/v1","timestamp":"2026-01-01T00:00:01Z","severity":"info","event":"a.b","component":"c","requestId":"r1","sequence":1}` + "\n"
	real := filepath.Join(dir, "real.log")
	if err := os.WriteFile(real, []byte(line), 0o600); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(dir, "link.log")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	if _, _, err := ReadAibox(redact.New(nil, ""), link, Window{Tail: 5}, time.Now()); err != ErrNoSource {
		t.Fatalf("a symbolic link was read: %v", err)
	}
}

func TestZeroTailDoesNotPanic(t *testing.T) {
	dir := t.TempDir()
	line := `{"schemaVersion":"aibox.log-event/v1","timestamp":"2026-01-01T00:00:01Z","severity":"info","event":"a.b","component":"c","requestId":"r1","sequence":1}` + "\n"
	file := filepath.Join(dir, "x.log")
	if err := os.WriteFile(file, []byte(line+line), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := ReadAibox(redact.New(nil, ""), file, Window{Tail: 0}, time.Now()); err != nil {
		t.Fatal(err)
	}
}

func TestSplitFormatCharacterInTheFixtureLog(t *testing.T) { // OI-108, TR-052
	data, _, err := ReadAibox(redact.New(nil, ""), filepath.Join(logsDir, "split", "aibox.log"),
		Window{Tail: 10, Current: "NONE"}, time.Unix(0, 0))
	if err != nil {
		t.Fatal(err)
	}
	if len(data.Entries) != 1 || !strings.Contains(data.Entries[0].Text, redact.Replacement) || strings.Contains(data.Entries[0].Text, "ghp_") {
		t.Errorf("%+v", data.Entries)
	}
}
