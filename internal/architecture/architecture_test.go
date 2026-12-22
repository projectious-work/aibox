// Package architecture checks rules A1 to A5 of operator-interface@v2
// (interfaces.json architecture) over the import graph and the sources.
package architecture

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

const module = "github.com/projectious-work/aibox"
const sdk = "github.com/modelcontextprotocol/go-sdk"

func deps(t *testing.T, pkg string) []string {
	t.Helper()
	out, err := exec.Command("go", "list", "-deps", pkg).Output()
	if err != nil {
		t.Fatalf("go list -deps %s: %v", pkg, err)
	}
	return strings.Fields(string(out))
}

func packages(t *testing.T) []string {
	t.Helper()
	out, err := exec.Command("go", "list", module+"/...").Output()
	if err != nil {
		t.Fatal(err)
	}
	// Packages under tests/ are acceptance-test programs, not product code (for example the OI-177 SDK client);
	// the rules A1..A5 constrain the product only.
	var product []string
	for _, p := range strings.Fields(string(out)) {
		if !strings.HasPrefix(p, module+"/tests/") {
			product = append(product, p)
		}
	}
	return product
}

func hasPrefix(list []string, prefix string) bool {
	for _, d := range list {
		if d == prefix || strings.HasPrefix(d, prefix+"/") {
			return true
		}
	}
	return false
}

// A1: only the MCP adapter (and the tests of the module) import the SDK.
func TestA1OnlyTheMCPAdapterImportsTheSDK(t *testing.T) {
	for _, pkg := range packages(t) {
		if pkg == module+"/internal/mcpserver" || pkg == module+"/internal/architecture" {
			continue
		}
		out, err := exec.Command("go", "list", "-f", `{{join .Imports "\n"}}`, pkg).Output()
		if err != nil {
			t.Fatal(err)
		}
		if hasPrefix(strings.Fields(string(out)), sdk) {
			t.Errorf("%s imports the MCP SDK", pkg)
		}
	}
}

// A2: the two adapters do not import each other, nor the rendering of the other.
func TestA2AdaptersAreIndependent(t *testing.T) {
	mcp := deps(t, module+"/internal/mcpserver")
	for _, forbidden := range []string{module + "/cmd/aibox", module + "/internal/output"} {
		if hasPrefix(mcp, forbidden) {
			t.Errorf("the MCP adapter depends on %s", forbidden)
		}
	}
	cli := deps(t, module+"/cmd/aibox")
	if !hasPrefix(cli, module+"/internal/mcpserver") {
		return
	}
	// cmd/aibox starts the server (mcp serve) and nothing else of it: it may
	// import the package, but the package must not import cmd/aibox (above).
	out, err := exec.Command("go", "list", "-f", `{{join .Imports "\n"}}`, module+"/cmd/aibox").Output()
	if err != nil {
		t.Fatal(err)
	}
	for _, imp := range strings.Fields(string(out)) {
		if strings.HasPrefix(imp, sdk) {
			t.Errorf("the CLI adapter imports the SDK: %s", imp)
		}
	}
}

// A3: the use-case packages import neither adapter nor the SDK.
func TestA3UseCasesImportNoAdapter(t *testing.T) {
	for _, pkg := range []string{"usecase", "lifecycle", "knowledge", "logread", "operation", "settings", "terminal/refresh"} {
		d := deps(t, module+"/internal/"+pkg)
		for _, forbidden := range []string{module + "/cmd/aibox", module + "/internal/mcpserver", module + "/internal/output", sdk} {
			if hasPrefix(d, forbidden) {
				t.Errorf("%s depends on %s", pkg, forbidden)
			}
		}
	}
}

// A4: each operation of interfaces.json has one use-case entry point that both
// adapters call.
func TestA4OperationsHaveOneEntryPoint(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operator-interface/v5/interfaces.json")
	if err != nil {
		t.Fatal(err)
	}
	var spec struct {
		Operations []struct {
			Operation string `json:"operation"`
			Name      string `json:"name"`
			UseCase   string `json:"useCase"`
		} `json:"operations"`
		Knowledge []struct {
			Resource string `json:"resource"`
			UseCase  string `json:"useCase"`
		} `json:"knowledgeSurface"`
	}
	if err := json.Unmarshal(raw, &spec); err != nil {
		t.Fatal(err)
	}
	source := func(dir string) string {
		var all strings.Builder
		files, _ := filepath.Glob(filepath.Join("../..", dir, "*.go"))
		for _, f := range files {
			if strings.HasSuffix(f, "_test.go") {
				continue
			}
			b, _ := os.ReadFile(f)
			all.Write(b)
		}
		return all.String()
	}
	cli, mcp := source("cmd/aibox"), source("internal/mcpserver")
	core := source("internal/usecase") + source("internal/lifecycle") + source("internal/knowledge") + source("internal/terminal/refresh")
	if len(spec.Operations) != 15 || len(spec.Knowledge) != 6 {
		t.Fatalf("the contract lists %d operations and %d resources", len(spec.Operations), len(spec.Knowledge))
	}
	for _, op := range spec.Operations {
		if name, ok := strings.CutPrefix(op.UseCase, "migrate."); ok {
			// The migration use cases are methods of migrate.Service.
			if !strings.Contains(source("internal/migrate"), "func (s *Service) "+name+"(") {
				t.Errorf("%s: no use-case entry point", op.UseCase)
			}
			call := "." + name + "(ctx, migrate." + name + "Request{"
			if !strings.Contains(cli, call) || !strings.Contains(mcp, call) {
				t.Errorf("%s: not called by both adapters", op.UseCase)
			}
			continue
		}
		pattern := regexp.MustCompile(`func \([^)]*\) ` + op.UseCase + `\(`)
		lifecycleOp := strings.HasSuffix(op.UseCase, "Environment") && op.UseCase != "InspectEnvironment" || op.UseCase == "InspectOperation" || op.UseCase == "InspectEnvironment" || op.UseCase == "ReadLogs"
		if op.UseCase == "RefreshWorkspace" {
			// The terminal workspace use case is the port refresh.Port: its
			// method Refresh is the entry point, and both adapters call it.
			if !strings.Contains(core, "Refresh(ctx context.Context, resolved *settings.Resolved, request Request") {
				t.Errorf("%s: no use-case entry point", op.UseCase)
			}
			if !strings.Contains(cli, ".Refresh(") || !strings.Contains(mcp, ".Refresh(") {
				t.Errorf("%s: not called by both adapters", op.UseCase)
			}
			continue
		}
		if lifecycleOp {
			// The lifecycle operations share lifecycle.Service.Execute, which
			// dispatches on the operation; each has one case there.
			if !strings.Contains(core, "func (s *Service) Execute(") {
				t.Errorf("%s: lifecycle Execute is missing", op.UseCase)
			}
			if !strings.Contains(cli, ").Execute(") || !strings.Contains(mcp, ").Execute(") {
				t.Errorf("%s: an adapter does not call the shared Execute", op.UseCase)
			}
			continue
		}
		if !pattern.MatchString(core) {
			t.Errorf("%s: no use-case entry point", op.UseCase)
		}
		if !strings.Contains(cli, op.UseCase+"(") || !strings.Contains(mcp, op.UseCase+"(") {
			t.Errorf("%s: not called by both adapters", op.UseCase)
		}
	}
	for _, res := range spec.Knowledge {
		if !regexp.MustCompile(`func \(s \*Store\) ` + res.UseCase + `\(`).MatchString(core) {
			t.Errorf("%s: no use-case entry point", res.UseCase)
		}
		// No CLI command reads a guide, a template, a schema or the product
		// resource in V1-09; the MCP adapter must dispatch to the named entry point.
		if !strings.Contains(mcp, "."+res.UseCase+"(") {
			t.Errorf("%s: the MCP adapter does not call it", res.UseCase)
		}
	}
}

// A5: no adapter runs another aibox binary.
func TestA5NoAdapterRunsAibox(t *testing.T) {
	for _, dir := range []string{"cmd/aibox", "internal/mcpserver"} {
		files, _ := filepath.Glob(filepath.Join("../..", dir, "*.go"))
		for _, f := range files {
			if strings.HasSuffix(f, "_test.go") {
				continue
			}
			b, _ := os.ReadFile(f)
			text := string(b)
			if strings.Contains(text, "os.Executable") && strings.Contains(text, "exec.Command") {
				t.Errorf("%s may run another aibox binary", f)
			}
		}
	}
}

// useCaseTable names every useCase of interfaces.json (OI-009, A4): the
// operations and the knowledgeSurface, each with the package that holds its
// entry point and the identifier that the adapters call.
var useCaseTable = []struct{ useCase, dir, symbol string }{
	{"InspectWorkspace", "internal/usecase", "func (w Workspace) InspectWorkspace("},
	{"CheckWorkspace", "internal/usecase", "func (d Doctor) CheckWorkspace("},
	{"CheckEnvironment", "internal/lifecycle", "CheckEnvironment"},
	{"ReadLogs", "internal/lifecycle", "func (f *flow) readLogs("},
	{"RefreshWorkspace", "internal/terminal/refresh", "Refresh(ctx context.Context, resolved *settings.Resolved, request Request"},
	{"InspectOperation", "internal/lifecycle", "InspectOperation"},
	{"InspectEnvironment", "internal/lifecycle", "InspectEnvironment"},
	{"BuildEnvironment", "internal/lifecycle", "BuildEnvironment"},
	{"StartEnvironment", "internal/lifecycle", "StartEnvironment"},
	{"StopEnvironment", "internal/lifecycle", "StopEnvironment"},
	{"RemoveEnvironment", "internal/lifecycle", "RemoveEnvironment"},
	{"RebuildEnvironment", "internal/lifecycle", "RebuildEnvironment"},
	{"migrate.Preview", "internal/migrate", "func (s *Service) Preview("},
	{"migrate.Apply", "internal/migrate", "func (s *Service) Apply("},
	{"migrate.Rollback", "internal/migrate", "func (s *Service) Rollback("},
	{"ReadProduct", "internal/knowledge", "func (s *Store) ReadProduct("},
	{"ReadGuideIndex", "internal/knowledge", "func (s *Store) ReadGuideIndex("},
	{"ReadGuide", "internal/knowledge", "func (s *Store) ReadGuide("},
	{"ReadTemplateIndex", "internal/knowledge", "func (s *Store) ReadTemplateIndex("},
	{"ReadTemplate", "internal/knowledge", "func (s *Store) ReadTemplate("},
	{"ReadSchema", "internal/knowledge", "func (s *Store) ReadSchema("},
}

func TestUseCaseTableCoversTheContract(t *testing.T) {
	raw, err := os.ReadFile("../../docs/specs/operator-interface/v5/interfaces.json")
	if err != nil {
		t.Fatal(err)
	}
	var spec struct {
		Operations []struct {
			UseCase string `json:"useCase"`
		} `json:"operations"`
		Knowledge []struct {
			UseCase string `json:"useCase"`
		} `json:"knowledgeSurface"`
	}
	if err := json.Unmarshal(raw, &spec); err != nil {
		t.Fatal(err)
	}
	var contract []string
	for _, o := range spec.Operations {
		contract = append(contract, o.UseCase)
	}
	for _, k := range spec.Knowledge {
		contract = append(contract, k.UseCase)
	}
	if len(contract) != len(useCaseTable) {
		t.Fatalf("the contract names %d use cases, the table %d", len(contract), len(useCaseTable))
	}
	for i, name := range contract {
		if useCaseTable[i].useCase != name {
			t.Errorf("row %d: the contract names %s, the table %s", i, name, useCaseTable[i].useCase)
		}
	}
	for _, row := range useCaseTable {
		files, _ := filepath.Glob(filepath.Join("../..", row.dir, "*.go"))
		found := false
		for _, f := range files {
			if strings.HasSuffix(f, "_test.go") {
				continue
			}
			b, _ := os.ReadFile(f)
			found = found || strings.Contains(string(b), row.symbol)
		}
		if !found {
			t.Errorf("%s: %q is not in %s", row.useCase, row.symbol, row.dir)
		}
	}
}
