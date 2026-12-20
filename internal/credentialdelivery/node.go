package credentialdelivery

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"

	"github.com/projectious-work/aibox/internal/jsonc"
)

type nodeKind int

const (
	nullNode nodeKind = iota
	boolNode
	numberNode
	stringNode
	arrayNode
	objectNode
)

// node is a JSON value whose object members keep document order.
type node struct {
	kind    nodeKind
	text    string
	flag    bool
	items   []node
	members []member
}

type member struct {
	key   string
	value node
}

// parse reads one JSON with comments document. A key that occurs twice keeps
// the position of its first occurrence and the value of its last, as a
// decoder that lets the last member win would report it.
func parse(declaration []byte) (node, error) {
	standard, err := jsonc.Standardize(declaration)
	if err != nil {
		return node{}, err
	}
	decoder := json.NewDecoder(bytes.NewReader(standard))
	decoder.UseNumber()
	root, err := read(decoder)
	if err != nil {
		return node{}, err
	}
	if _, err := decoder.Token(); err != io.EOF {
		return node{}, errors.New("trailing data after the declaration")
	}
	return root, nil
}

func read(decoder *json.Decoder) (node, error) {
	token, err := decoder.Token()
	if err != nil {
		return node{}, err
	}
	switch value := token.(type) {
	case json.Delim:
		if value == '[' {
			array := node{kind: arrayNode, items: []node{}}
			for decoder.More() {
				item, err := read(decoder)
				if err != nil {
					return node{}, err
				}
				array.items = append(array.items, item)
			}
			_, err := decoder.Token()
			return array, err
		}
		object := node{kind: objectNode}
		position := map[string]int{}
		for decoder.More() {
			name, err := decoder.Token()
			if err != nil {
				return node{}, err
			}
			item, err := read(decoder)
			if err != nil {
				return node{}, err
			}
			key := name.(string)
			if at, seen := position[key]; seen {
				object.members[at].value = item
				continue
			}
			position[key] = len(object.members)
			object.members = append(object.members, member{key: key, value: item})
		}
		_, err := decoder.Token()
		return object, err
	case string:
		return node{kind: stringNode, text: value}, nil
	case bool:
		return node{kind: boolNode, flag: value}, nil
	case json.Number:
		return node{kind: numberNode, text: value.String()}, nil
	}
	return node{kind: nullNode}, nil
}

func (n node) empty() bool {
	switch n.kind {
	case nullNode:
		return true
	case stringNode:
		return n.text == ""
	case arrayNode:
		return len(n.items) == 0
	case objectNode:
		return len(n.members) == 0
	}
	return false
}
