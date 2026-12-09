package lifecycle

import (
	"bytes"
	"errors"
	"io"
	"strings"

	"go.yaml.in/yaml/v3"
)

// The limits of compose.inputSet.limits that the YAML reader enforces.
const (
	composeYAMLDepth    = 64
	composeAliasDepth   = 10
	composeMaxNodes     = 200000
	composeMaxServices  = 64
	composeMaxFiles     = 512
	composeFileBytes    = 32 * 1024 * 1024
	composeTotalBytes   = 128 * 1024 * 1024
	envFileBytesBound   = composeFileBytes
	yamlReasonParse     = "the document does not parse"
	yamlReasonMultiDoc  = "the file holds more than one document"
	yamlReasonTag       = "the document uses a tag other than the core schema"
	yamlReasonDepth     = "the document exceeds the nesting limit"
	yamlReasonAlias     = "the document exceeds the alias expansion limit"
	yamlReasonSize      = "the document exceeds the size limit"
	yamlReasonDuplicate = "the document repeats a key"
	yamlReasonMerge     = "a merge key does not name a mapping"
	yamlReasonKey       = "a mapping key is not a scalar"
	yamlReasonShape     = "the document is not a mapping"
)

type cKind int

const (
	cScalar cKind = iota
	cMap
	cSeq
)

// cnode is a YAML node with aliases expanded and merge keys resolved, so that
// the classifier sees the same structure Compose does. A mapping keeps the
// order of its keys: the explicit keys first, then the merged ones.
type cnode struct {
	kind  cKind
	text  string // scalar text
	null  bool   // scalar that is the YAML null
	tag   string // short tag of a scalar (!!str, !!int, !!bool, !!float, !!null)
	keys  []string
	vals  []*cnode
	items []*cnode
}

func (n *cnode) get(key string) *cnode {
	if n == nil || n.kind != cMap {
		return nil
	}
	for i, k := range n.keys {
		if k == key {
			return n.vals[i]
		}
	}
	return nil
}

// isScalar reports a scalar that is not null.
func (n *cnode) isScalar() bool { return n != nil && n.kind == cScalar && !n.null }

// containsInterp reports whether any scalar under n holds the text ${.
func (n *cnode) containsInterp() bool {
	if n == nil {
		return false
	}
	switch n.kind {
	case cScalar:
		return strings.Contains(n.text, "${")
	case cSeq:
		for _, item := range n.items {
			if item.containsInterp() {
				return true
			}
		}
	case cMap:
		for i, key := range n.keys {
			if strings.Contains(key, "${") || n.vals[i].containsInterp() {
				return true
			}
		}
	}
	return false
}

var coreTags = map[string]bool{"!!str": true, "!!int": true, "!!float": true, "!!bool": true, "!!null": true, "!!map": true, "!!seq": true, "!!merge": true}

type yamlBuilder struct{ nodes int }

// parseComposeYAML reads one document into a cnode. The returned string is a
// fixed reason that never carries a value.
func parseComposeYAML(data []byte) (*cnode, string) {
	decoder := yaml.NewDecoder(bytes.NewReader(data))
	var doc yaml.Node
	if err := decoder.Decode(&doc); err != nil {
		if errors.Is(err, io.EOF) {
			return nil, yamlReasonShape
		}
		return nil, yamlReasonParse
	}
	var extra yaml.Node
	if err := decoder.Decode(&extra); !errors.Is(err, io.EOF) {
		if err == nil {
			return nil, yamlReasonMultiDoc
		}
		return nil, yamlReasonParse
	}
	if doc.Kind != yaml.DocumentNode || len(doc.Content) != 1 {
		return nil, yamlReasonParse
	}
	b := &yamlBuilder{}
	root, reason := b.build(doc.Content[0], 1, 0)
	if reason != "" {
		return nil, reason
	}
	if root.kind != cMap {
		return nil, yamlReasonShape
	}
	return root, ""
}

func (b *yamlBuilder) build(n *yaml.Node, depth, alias int) (*cnode, string) {
	if depth > composeYAMLDepth {
		return nil, yamlReasonDepth
	}
	b.nodes++
	if b.nodes > composeMaxNodes {
		return nil, yamlReasonSize
	}
	if n.Style&yaml.TaggedStyle != 0 && !coreTags[n.ShortTag()] {
		return nil, yamlReasonTag
	}
	switch n.Kind {
	case yaml.AliasNode:
		if alias+1 > composeAliasDepth {
			return nil, yamlReasonAlias
		}
		return b.build(n.Alias, depth, alias+1)
	case yaml.ScalarNode:
		tag := n.ShortTag()
		return &cnode{kind: cScalar, text: n.Value, null: tag == "!!null", tag: tag}, ""
	case yaml.SequenceNode:
		out := &cnode{kind: cSeq}
		for _, item := range n.Content {
			child, reason := b.build(item, depth+1, alias)
			if reason != "" {
				return nil, reason
			}
			out.items = append(out.items, child)
		}
		return out, ""
	case yaml.MappingNode:
		return b.buildMap(n, depth, alias)
	}
	return nil, yamlReasonParse
}

func (b *yamlBuilder) buildMap(n *yaml.Node, depth, alias int) (*cnode, string) {
	out := &cnode{kind: cMap}
	seen := map[string]bool{}
	var merges []*cnode
	mergeSeen := false
	for i := 0; i+1 < len(n.Content); i += 2 {
		keyNode, valueNode := n.Content[i], n.Content[i+1]
		for keyNode.Kind == yaml.AliasNode {
			keyNode = keyNode.Alias
		}
		if keyNode.Kind != yaml.ScalarNode {
			return nil, yamlReasonKey
		}
		if keyNode.Style&yaml.TaggedStyle != 0 && !coreTags[keyNode.ShortTag()] {
			return nil, yamlReasonTag
		}
		value, reason := b.build(valueNode, depth+1, alias)
		if reason != "" {
			return nil, reason
		}
		if keyNode.ShortTag() == "!!merge" {
			if mergeSeen {
				return nil, yamlReasonDuplicate
			}
			mergeSeen = true
			switch value.kind {
			case cMap:
				merges = append(merges, value)
			case cSeq:
				for _, item := range value.items {
					if item.kind != cMap {
						return nil, yamlReasonMerge
					}
					merges = append(merges, item)
				}
			default:
				return nil, yamlReasonMerge
			}
			continue
		}
		if seen[keyNode.Value] {
			return nil, yamlReasonDuplicate
		}
		seen[keyNode.Value] = true
		out.keys = append(out.keys, keyNode.Value)
		out.vals = append(out.vals, value)
	}
	// Explicit keys win over merged ones, and an earlier merge source over a later one.
	for _, source := range merges {
		for i, key := range source.keys {
			if seen[key] {
				continue
			}
			seen[key] = true
			out.keys = append(out.keys, key)
			out.vals = append(out.vals, source.vals[i])
		}
	}
	return out, ""
}
