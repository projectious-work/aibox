package output_test

import (
	"bytes"
	"go/ast"
	"go/parser"
	"go/token"
	"strconv"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/doctor"
	"github.com/projectious-work/aibox/internal/handover"
	"github.com/projectious-work/aibox/internal/lifecycle"
	"github.com/projectious-work/aibox/internal/logread"
	"github.com/projectious-work/aibox/internal/migrate"
	"github.com/projectious-work/aibox/internal/output"
	"github.com/projectious-work/aibox/internal/terminal/refresh"
	"github.com/projectious-work/aibox/internal/usecase"
)

// hostile is a value with an escape sequence, a line feed and a format character; cleanText is what a person sees of it.
const (
	hostile   = "seen\x1b[31m\nfor\u202eged"
	cleanText = "seen forged"
)

// operations are the constants of the type Operation in internal/contract/result.go, so that a new operation cannot be left out.
func operations(t *testing.T) []contract.Operation {
	t.Helper()
	file, err := parser.ParseFile(token.NewFileSet(), "../contract/result.go", nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	var out []contract.Operation
	ast.Inspect(file, func(n ast.Node) bool {
		spec, ok := n.(*ast.ValueSpec)
		if !ok {
			return true
		}
		if name, isName := spec.Type.(*ast.Ident); !isName || name.Name != "Operation" {
			return true
		}
		for _, value := range spec.Values {
			text, err := strconv.Unquote(value.(*ast.BasicLit).Value)
			if err != nil {
				t.Fatal(err)
			}
			out = append(out, contract.Operation(text))
		}
		return true
	})
	if len(out) < 16 {
		t.Fatalf("only %d operations found", len(out))
	}
	return out
}

// TestHumanOutputOfEveryOperationShowsItsContent writes, for every operation, a result with the Go type that its use case
// returns through Write. The human form has to show the content, not only the lines that every result has, and no
// control or format character of a value (textRules.events). doctor@v3 result.human, LC-208.
func TestHumanOutputOfEveryOperationShowsItsContent(t *testing.T) {
	container := []lifecycle.ResourceView{{Kind: "container", ID: hostile, State: "running"}}
	resources := struct {
		Resources    []lifecycle.ResourceView `json:"resources"`
		RetainedData []string                 `json:"retainedData"`
	}{container, []string{"volume:" + hostile}}
	findings := doctor.Data{Findings: []doctor.Finding{
		{Code: "a.failed", Status: doctor.Failed, Severity: "error", Message: hostile, Path: hostile, Remediation: "do " + hostile},
		{Code: "b.passed", Status: doctor.Passed, Severity: "info", Message: "[ok] fine"}}}
	plan := migrate.Data{PlanID: "plan-1", Conflicts: []migrate.Conflict{{Code: "c.one", Severity: "warning", Message: hostile}}}
	type sample struct {
		data any
		want []string
	}
	doctorWant := []string{"a.failed [failed] " + cleanText, "path: " + cleanText, "next: do " + cleanText, "passed: 1", "failed: 1", "exit: 3"}
	resourceWant := []string{"container " + cleanText + " (running)", "volume:" + cleanText}
	planWant := []string{"plan: plan-1", "warning c.one: " + cleanText}
	samples := map[contract.Operation]sample{
		contract.BuildEnvironment: {struct {
			Images []lifecycle.ResourceView `json:"images"`
		}{[]lifecycle.ResourceView{{Kind: "image", ID: "sha256:abc", State: "built", Names: []string{hostile}}}}, []string{"image sha256:abc (built) " + cleanText}},
		contract.StartEnvironment:   {resources, resourceWant},
		contract.StopEnvironment:    {resources, resourceWant},
		contract.RemoveEnvironment:  {resources, resourceWant},
		contract.RebuildEnvironment: {resources, resourceWant},
		contract.InspectEnvironment: {resources, resourceWant},
		contract.CheckEnvironment:   {findings, doctorWant},
		contract.CheckWorkspace:     {findings, doctorWant},
		contract.InspectWorkspace: {contract.WorkspaceData{State: hostile, Configuration: []contract.ConfigurationEntry{
			{Key: "logging.level", Value: hostile, Layer: "user", Source: "s"}}}, []string{"state: " + cleanText, `logging.level = "` + cleanText + `"`}},
		contract.RefreshWorkspace: {refresh.Data{ChangedFiles: []string{hostile}, RebuildRequired: true},
			[]string{"changed: " + cleanText, "rebuild required: true", "session restart required: false"}},
		contract.ReadLogs: {logread.Data{Source: "session", Returned: 1, TruncatedBy: []string{"tail"}, SkippedLines: 2,
			Entries: []logread.Entry{{Text: hostile, Stream: "stderr"}}}, []string{"source: session", "stderr " + cleanText, "truncated by: tail", "skipped lines: 2"}},
		contract.InspectOperation: {refresh.OperationData{OperationID: "op-1", OriginalOperation: "refresh_workspace", State: "unknown",
			LastConfirmedStep: hostile, UnknownEffects: []contract.Effect{{Resource: "r"}}, NextAction: "inspect_operation"},
			[]string{"refresh_workspace op-1 (unknown)", "last confirmed step: " + cleanText, "unknown effects: 1", "recorded next action: inspect_operation"}},
		contract.VerifyTarget: {usecase.TargetData{Trust: "signed", Signers: []string{hostile},
			Infrastructure: usecase.Infrastructure{URI: hostile, CompletedAt: "2026-12-24T20:09:00Z"},
			Targets: map[string]handover.Target{"cluster": {Capabilities: []string{"kubernetes"},
				Endpoints: []handover.Endpoint{{Protocol: "kubernetes", Address: hostile, Port: 6443, Network: "private", Credential: "admin", Trust: "ca"}}}}},
			[]string{"infrastructure run: " + cleanText, "trust: signed by " + cleanText, "target cluster: kubernetes",
				"kubernetes " + cleanText + " port 6443 (private), credential admin, trust ca", "does not prove that the infrastructure still exists"}},
		contract.MigratePreview:  {plan, planWant},
		contract.MigrateApply:    {plan, planWant},
		contract.MigrateRollback: {plan, planWant},
	}
	for _, operation := range operations(t) {
		if operation == contract.InvalidRequest {
			continue // it never succeeds, so it has no data
		}
		t.Run(string(operation), func(t *testing.T) {
			s, ok := samples[operation]
			if !ok {
				t.Fatal("no sample: add the content of this operation and what a person has to see of it")
			}
			result := contract.NewResult(operation, "req-1", "cli")
			result.Outcome, result.Data = contract.Succeeded, s.data
			var out bytes.Buffer
			if err := output.Write(&out, result, output.Options{Format: output.Human, Exit: 3}); err != nil {
				t.Fatal(err)
			}
			for _, want := range s.want {
				if !strings.Contains(out.String(), want) {
					t.Errorf("the human form lacks %q:\n%s", want, out.String())
				}
			}
			if strings.ContainsAny(out.String(), "\x1b\u202e") || strings.Contains(out.String(), "\nfor") {
				t.Errorf("a control or format character of a value is left: %q", out.String())
			}
		})
	}
}
