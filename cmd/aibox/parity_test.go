package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// TestParityLocalCasesOnTheCLI runs the CLI side of the local, scenario-free
// cases of fixtures/parity/cases.json and checks outcome, exit code and error
// code. The MCP side of the same use cases is covered by the mcpserver tests;
// the operator cases need the lifecycle scenario fakes and are covered by the
// lifecycle goldens.
func TestParityLocalCasesOnTheCLI(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operator-interface/v3/fixtures/parity/cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		ID       string `json:"id"`
		Context  string `json:"context"`
		Scenario string `json:"scenario"`
		CLI      struct {
			Argv []string `json:"argv"`
		} `json:"cli"`
		Expect struct {
			Outcome   string `json:"outcome"`
			Exit      int    `json:"exit"`
			ErrorCode string `json:"errorCode"`
		} `json:"expect"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	ran := 0
	for _, c := range cases {
		if c.Context != "local" || c.Scenario != "none" {
			continue
		}
		ran++
		t.Run(c.ID, func(t *testing.T) {
			h := newHarness(t)
			argv := make([]string, len(c.CLI.Argv))
			for i, a := range c.CLI.Argv {
				switch a {
				case "<ROOT>":
					a = h.project
				case "<MISSING>":
					a = filepath.Join(h.work, "missing")
				case "<ID>":
					a = "req-1"
				}
				argv[i] = a
			}
			code := h.run(argv...)
			var env struct {
				Outcome string `json:"outcome"`
				Error   struct {
					Code string `json:"code"`
				} `json:"error"`
			}
			if err := json.Unmarshal([]byte(strings.TrimSpace(h.stdout.String())), &env); err != nil {
				t.Fatalf("not an envelope: %q", h.stdout.String())
			}
			if code != c.Expect.Exit || env.Outcome != c.Expect.Outcome || env.Error.Code != c.Expect.ErrorCode {
				t.Fatalf("%s exit %d outcome %s code %s; want %d %s %s", h.stdout.String(), code, env.Outcome, env.Error.Code, c.Expect.Exit, c.Expect.Outcome, c.Expect.ErrorCode)
			}
		})
	}
	if ran == 0 {
		t.Fatal("no case ran")
	}
}
