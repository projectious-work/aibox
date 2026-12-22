package mcpserver

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

const oiFixtures = "../../docs/specs/operator-interface/v5/fixtures"

type registryGolden struct {
	Tools []struct {
		Name        string `json:"name"`
		Description string `json:"description"`
		Annotations struct {
			ReadOnly    bool `json:"readOnlyHint"`
			Destructive bool `json:"destructiveHint"`
			Idempotent  bool `json:"idempotentHint"`
			OpenWorld   bool `json:"openWorldHint"`
		} `json:"annotations"`
		Input struct {
			Required []string `json:"required"`
			Optional []string `json:"optional"`
		} `json:"input"`
	} `json:"tools"`
	Resources []struct {
		URI      string `json:"uri"`
		MIMEType string `json:"mimeType"`
	} `json:"resources"`
	ResourceTemplates []struct {
		URITemplate string `json:"uriTemplate"`
		MIMEType    string `json:"mimeType"`
	} `json:"resourceTemplates"`
	Absent []string `json:"absent"`
}

func contextSession(t *testing.T, name string) *mcp.ClientSession {
	t.Helper()
	deps := Dependencies{Version: "v1.0.0-dev", Context: name}
	if name == ContextOperator {
		deps.Operator = &Operator{}
	}
	return sessionFor(t, deps)
}

// TestRegistryMatchesTheGoldens compares each context with fixtures/registry
// (OI-001 to OI-004): tool names in sorted order, descriptions exactly,
// annotations, the closed input schemas, resources and templates.
func TestRegistryMatchesTheGoldens(t *testing.T) {
	for _, name := range []string{ContextKnowledge, ContextLocal, ContextOperator} {
		t.Run(name, func(t *testing.T) {
			raw, err := os.ReadFile(filepath.Join(oiFixtures, "registry", name+".json"))
			if err != nil {
				t.Fatal(err)
			}
			var want registryGolden
			if err := json.Unmarshal(raw, &want); err != nil {
				t.Fatal(err)
			}
			session := contextSession(t, name)
			listed, err := session.ListTools(t.Context(), nil)
			if err != nil {
				t.Fatal(err)
			}
			if len(listed.Tools) != len(want.Tools) {
				t.Fatalf("%d tools, want %d", len(listed.Tools), len(want.Tools))
			}
			var names []string
			for i, tool := range listed.Tools {
				w := want.Tools[i]
				names = append(names, tool.Name)
				if tool.Name != w.Name || tool.Description != w.Description {
					t.Errorf("tool %d: %s %q, want %s %q", i, tool.Name, tool.Description, w.Name, w.Description)
				}
				a := tool.Annotations
				if a == nil || a.ReadOnlyHint != w.Annotations.ReadOnly || a.DestructiveHint == nil || *a.DestructiveHint != w.Annotations.Destructive ||
					a.IdempotentHint != w.Annotations.Idempotent || a.OpenWorldHint == nil || *a.OpenWorldHint != w.Annotations.OpenWorld {
					t.Errorf("%s annotations %+v", tool.Name, a)
				}
				encoded, _ := json.Marshal(tool.InputSchema)
				var schema struct {
					AdditionalProperties *bool                      `json:"additionalProperties"`
					Properties           map[string]json.RawMessage `json:"properties"`
					Required             []string                   `json:"required"`
				}
				_ = json.Unmarshal(encoded, &schema)
				var have []string
				for n := range schema.Properties {
					have = append(have, n)
				}
				if schema.AdditionalProperties == nil || *schema.AdditionalProperties || !sameSet(schema.Required, w.Input.Required) ||
					!sameSet(have, append(slices.Clone(w.Input.Required), w.Input.Optional...)) {
					t.Errorf("%s schema %s", tool.Name, encoded)
				}
			}
			if !sort.StringsAreSorted(names) {
				t.Errorf("tools are not sorted: %v", names)
			}
			for _, absent := range want.Absent {
				if slices.Contains(names, absent) {
					t.Errorf("%s must be absent", absent)
				}
			}
			resources, err := session.ListResources(t.Context(), nil)
			if err != nil {
				t.Fatal(err)
			}
			// The goldens list the four shipped guides. A guide that a later phase adds to the
			// embedded store (V1-15) is one more guide resource, placed by URI order.
			indexRaw, err := os.ReadFile("../knowledge/generated/guide-index.json")
			if err != nil {
				t.Fatal(err)
			}
			var index struct {
				Topics []struct {
					URI string `json:"uri"`
				} `json:"topics"`
			}
			if err := json.Unmarshal(indexRaw, &index); err != nil {
				t.Fatal(err)
			}
			for _, topic := range index.Topics {
				if !slices.ContainsFunc(want.Resources, func(r struct {
					URI      string `json:"uri"`
					MIMEType string `json:"mimeType"`
				}) bool {
					return r.URI == topic.URI
				}) {
					want.Resources = append(want.Resources, struct {
						URI      string `json:"uri"`
						MIMEType string `json:"mimeType"`
					}{topic.URI, "text/markdown"})
				}
			}
			sort.SliceStable(want.Resources, func(i, j int) bool { return want.Resources[i].URI < want.Resources[j].URI })
			if len(resources.Resources) != len(want.Resources) {
				t.Fatalf("%d resources, want %d", len(resources.Resources), len(want.Resources))
			}
			for i, r := range resources.Resources {
				if r.URI != want.Resources[i].URI || r.MIMEType != want.Resources[i].MIMEType {
					t.Errorf("resource %d: %s %s, want %s %s", i, r.URI, r.MIMEType, want.Resources[i].URI, want.Resources[i].MIMEType)
				}
			}
			templates, err := session.ListResourceTemplates(t.Context(), nil)
			if err != nil {
				t.Fatal(err)
			}
			if len(templates.ResourceTemplates) != len(want.ResourceTemplates) {
				t.Fatalf("%d templates", len(templates.ResourceTemplates))
			}
			for i, r := range templates.ResourceTemplates {
				if r.URITemplate != want.ResourceTemplates[i].URITemplate || r.MIMEType != want.ResourceTemplates[i].MIMEType {
					t.Errorf("template %d: %s %s", i, r.URITemplate, r.MIMEType)
				}
			}
		})
	}
}
