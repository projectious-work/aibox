package migrate

import (
	"errors"
	"strconv"
	"strings"

	toml "github.com/pelletier/go-toml/v2"
	"github.com/pelletier/go-toml/v2/unstable"
)

// parseTOML parses a TOML document into ordered objects. The document is first checked by the validating decoder
// (duplicate keys, redefined tables, bad values) and read a second time by the unstable parser, which keeps the order
// of the keys that the converted files repeat. The returned line is that of a syntax error (1 when the position is
// unknown); a document that fails gives a nil object.
func parseTOML(text string) (*Obj, int, error) {
	var probe map[string]any
	if err := toml.Unmarshal([]byte(text), &probe); err != nil {
		line := strings.Count(text, "\n") + 1
		var de *toml.DecodeError
		if errors.As(err, &de) {
			line, _ = de.Position()
		}
		return nil, line, err
	}
	root := NewObj()
	cur := root
	var p unstable.Parser
	p.Reset([]byte(text))
	for p.NextExpression() {
		e := p.Expression()
		switch e.Kind {
		case unstable.Table:
			cur = root
			var last *Obj
			for _, k := range keyParts(e) {
				last = descend(cur, k)
				cur = last
			}
		case unstable.ArrayTable:
			cur = root
			parts := keyParts(e)
			for i, k := range parts {
				if i < len(parts)-1 {
					cur = descend(cur, k)
					continue
				}
				fresh := NewObj()
				arr, _ := cur.M[k].([]any)
				cur.Set(k, append(arr, fresh))
				cur = fresh
			}
		case unstable.KeyValue:
			parts := keyParts(e)
			tgt := cur
			for _, k := range parts[:len(parts)-1] {
				tgt = descend(tgt, k)
			}
			tgt.Set(parts[len(parts)-1], convertNode(e.Value()))
		}
	}
	if err := p.Error(); err != nil {
		return nil, strings.Count(text, "\n") + 1, err
	}
	return root, 0, nil
}

func keyParts(n *unstable.Node) []string {
	var out []string
	it := n.Key()
	for it.Next() {
		out = append(out, string(it.Node().Data))
	}
	return out
}

func descend(cur *Obj, key string) *Obj {
	switch v := cur.M[key].(type) {
	case *Obj:
		return v
	case []any:
		if len(v) > 0 {
			if o, ok := v[len(v)-1].(*Obj); ok {
				return o
			}
		}
	}
	o := NewObj()
	cur.Set(key, o)
	return o
}

func convertNode(n *unstable.Node) any {
	switch n.Kind {
	case unstable.String:
		return string(n.Data)
	case unstable.Bool:
		return string(n.Data) == "true"
	case unstable.Integer:
		raw := strings.ReplaceAll(string(n.Data), "_", "")
		if i, err := strconv.ParseInt(raw, 0, 64); err == nil {
			return int(i)
		}
		return 0
	case unstable.Float:
		raw := strings.ReplaceAll(string(n.Data), "_", "")
		f, _ := strconv.ParseFloat(raw, 64)
		return f
	case unstable.Array:
		out := []any{}
		it := n.Children()
		for it.Next() {
			out = append(out, convertNode(it.Node()))
		}
		return out
	case unstable.InlineTable:
		o := NewObj()
		it := n.Children()
		for it.Next() {
			kv := it.Node()
			parts := keyParts(kv)
			tgt := o
			for _, k := range parts[:len(parts)-1] {
				tgt = descend(tgt, k)
			}
			tgt.Set(parts[len(parts)-1], convertNode(kv.Value()))
		}
		return o
	default: // dates and times: no converted value is a date; the text keeps the document canonical
		return string(n.Data)
	}
}
