package main

import (
	"encoding/json"
	"os"
	"slices"
	"strings"
	"testing"
)

type grammarCase struct {
	ID     string   `json:"id"`
	Argv   []string `json:"argv"`
	Expect struct {
		Exit           int      `json:"exit"`
		Stdout         string   `json:"stdout"`
		Stderr         string   `json:"stderr"`
		Reason         string   `json:"reason"`
		Operation      string   `json:"operation"`
		ErrorCode      string   `json:"errorCode"`
		StdoutContains []string `json:"stdoutContains"`
		StdoutAbsent   []string `json:"stdoutAbsent"`
	} `json:"expect"`
}

// openGrammarCases are the cases of operator-interface@v5 that V1-20 does not implement: they belong to the MCP server
// and wait for the merge of V1-16 (recorded in docs/dev-notes/V1-20-migration.md).
var openGrammarCases = map[string]string{
	"g41-mcp-migration-decisions-local":    "OI-347 (mcp serve --migration-decisions) is open until V1-16 is merged",
	"g42-mcp-migration-decisions-relative": "OI-347 (mcp serve --migration-decisions) is open until V1-16 is merged",
}

// openGrammarStrings are strings that a case expects in the output and that belong to V1-16 (the command doctor).
var openGrammarStrings = map[string][]string{"g03-help": {"aibox doctor"}}

// TestCLIGrammarGoldens runs every case of fixtures/cli/grammar.json.
func TestCLIGrammarGoldens(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operator-interface/v5/fixtures/cli/grammar.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []grammarCase
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		t.Run(c.ID, func(t *testing.T) {
			if reason, open := openGrammarCases[c.ID]; open {
				t.Skip(reason)
			}
			h := newHarness(t)
			code := h.run(c.Argv...)
			out, errText := h.stdout.String(), h.stderr.String()
			if code != c.Expect.Exit {
				t.Fatalf("exit %d, want %d\nstdout %s\nstderr %s", code, c.Expect.Exit, out, errText)
			}
			switch c.Expect.Stdout {
			case "empty":
				if out != "" {
					t.Errorf("stdout %q", out)
				}
			case "text":
				if strings.TrimSpace(out) == "" {
					t.Error("stdout is empty")
				}
			case "envelope":
				var env struct {
					Operation string `json:"operation"`
					Error     struct {
						Code string `json:"code"`
					} `json:"error"`
				}
				if err := json.Unmarshal([]byte(out), &env); err != nil {
					t.Fatalf("stdout is not an envelope: %q", out)
				}
				if env.Operation != c.Expect.Operation || env.Error.Code != c.Expect.ErrorCode {
					t.Errorf("%s/%s, want %s/%s", env.Operation, env.Error.Code, c.Expect.Operation, c.Expect.ErrorCode)
				}
			}
			switch c.Expect.Stderr {
			case "empty":
				if errText != "" {
					t.Errorf("stderr %q", errText)
				}
			case "bootstrap":
				lines := strings.Split(strings.TrimSpace(errText), "\n")
				last := lines[len(lines)-1]
				if !strings.HasPrefix(last, "aibox: invalid_input: "+c.Expect.Reason+": ") {
					t.Errorf("last stderr line %q, want reason %s", last, c.Expect.Reason)
				}
			}
			for _, want := range c.Expect.StdoutContains {
				if slices.Contains(openGrammarStrings[c.ID], want) {
					continue
				}
				if !strings.Contains(out, want) {
					t.Errorf("stdout lacks %q", want)
				}
			}
			for _, absent := range c.Expect.StdoutAbsent {
				if strings.Contains(out, absent) {
					t.Errorf("stdout has %q", absent)
				}
			}
		})
	}
}

func TestContextMustBelongToTheCommand(t *testing.T) {
	for _, argv := range [][]string{
		{"status", "--context", "local"}, {"build", "--context", "local"}, {"refresh", "--context", "local"}, {"operation", "status", "op-1", "--context", "knowledge"},
		{"inspect", "--context", "operator"}, {"logs", "--source", "aibox", "--context", "knowledge"},
	} {
		h := newHarness(t)
		if code := h.run(argv...); code != 2 || !strings.Contains(h.stderr.String(), "usage_error") {
			t.Errorf("%v: exit %d stderr %q", argv, code, h.stderr.String())
		}
	}
}

func TestSecretShapedRequestIDIsNeverEchoed(t *testing.T) {
	secret := "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
	h := newHarness(t)
	code := h.run("inspect", "--context", "local", "--project", h.project, "--format", "json", "--request-id", secret)
	if code != 2 || strings.Contains(h.stdout.String()+h.stderr.String(), secret) {
		t.Fatalf("exit %d\n%s\n%s", code, h.stdout.String(), h.stderr.String())
	}
}

func TestLogsInputsAreBoundedAndNotEchoed(t *testing.T) {
	long := strings.Repeat("p", 5000)
	cases := [][]string{
		{"logs", "--source", "aibox", "--project", long, "--format", "json"},
		{"logs", "--source", "aibox", "--expected-input-digest", "sha256:zz", "--format", "json"},
		{"logs", "--source", "x\x1b[31m" + strings.Repeat("s", 9000), "--format", "json"},
		{"logs", "--source", "x\x1b[31m", "--format", "human"},
	}
	for _, argv := range cases {
		h := newHarness(t)
		code := h.run(argv...)
		out := h.stdout.String()
		if code != 2 || strings.Contains(out, "\x1b") || strings.Contains(out, "sssss") || len(out) > 8000 || !strings.Contains(out, "invalid") {
			t.Errorf("%.80v: exit %d, stdout %.300s", argv, code, out)
		}
	}
}
