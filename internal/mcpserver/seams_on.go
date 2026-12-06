//go:build aibox_testseams

package mcpserver

import "github.com/projectious-work/aibox/internal/knowledge"

type knowledgeResource = knowledge.ResourceInfo

// TestCollision is set by the test seam AIBOX_TEST_REGISTRY_COLLISION: tool or
// resource. It exists only in a build with the tag aibox_testseams.
var TestCollision string

func seamTools(defs []*toolDef) []*toolDef {
	if TestCollision == "tool" && len(defs) > 0 {
		dup := *defs[0]
		defs = append(defs, &dup)
	}
	return defs
}

func seamResources(r []knowledgeResource) []knowledgeResource {
	if TestCollision == "resource" && len(r) > 0 {
		r = append(r, r[0])
	}
	return r
}
