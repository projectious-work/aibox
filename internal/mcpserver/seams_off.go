//go:build !aibox_testseams

package mcpserver

import "github.com/projectious-work/aibox/internal/knowledge"

type knowledgeResource = knowledge.ResourceInfo

func seamTools(defs []*toolDef) []*toolDef { return defs }

func seamResources(r []knowledgeResource) []knowledgeResource { return r }
