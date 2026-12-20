package migrate

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

// Obj is an ordered JSON object. The plan and the converted definitions keep the order in which they are built (the
// files are read by people), and the digest sorts the keys (canonical JSON, MG-012). Values are nil, bool, int,
// float64, string, []any and *Obj.
type Obj struct {
	Keys []string
	M    map[string]any
}

// NewObj returns an empty object.
func NewObj() *Obj { return &Obj{M: map[string]any{}} }

// O builds an object from alternating keys and values.
func O(kv ...any) *Obj {
	o := NewObj()
	for i := 0; i+1 < len(kv); i += 2 {
		o.Set(kv[i].(string), kv[i+1])
	}
	return o
}

// Set stores a member; an existing key keeps its position.
func (o *Obj) Set(k string, v any) *Obj {
	if _, ok := o.M[k]; !ok {
		o.Keys = append(o.Keys, k)
	}
	o.M[k] = v
	return o
}

// SetDefault stores a member only if the key is absent (Python setdefault) and returns the stored value.
func (o *Obj) SetDefault(k string, v any) any {
	if cur, ok := o.M[k]; ok {
		return cur
	}
	o.Set(k, v)
	return v
}

// Get returns a member.
func (o *Obj) Get(k string) (any, bool) {
	if o == nil {
		return nil, false
	}
	v, ok := o.M[k]
	return v, ok
}

// Has reports whether the key exists.
func (o *Obj) Has(k string) bool {
	if o == nil {
		return false
	}
	_, ok := o.M[k]
	return ok
}

// Delete removes a member.
func (o *Obj) Delete(k string) {
	if _, ok := o.M[k]; !ok {
		return
	}
	delete(o.M, k)
	for i, x := range o.Keys {
		if x == k {
			o.Keys = append(o.Keys[:i], o.Keys[i+1:]...)
			break
		}
	}
}

// Pop removes a member and returns it.
func (o *Obj) Pop(k string) any {
	v := o.M[k]
	o.Delete(k)
	return v
}

// Len is the number of members.
func (o *Obj) Len() int {
	if o == nil {
		return 0
	}
	return len(o.Keys)
}

// Clone is a deep copy.
func clone(v any) any {
	switch x := v.(type) {
	case *Obj:
		if x == nil {
			return x
		}
		c := NewObj()
		for _, k := range x.Keys {
			c.Set(k, clone(x.M[k]))
		}
		return c
	case []any:
		c := make([]any, len(x))
		for i, e := range x {
			c[i] = clone(e)
		}
		return c
	default:
		return v
	}
}

// getPath walks a dotted path through objects.
func getPath(d any, path string) (any, bool) {
	cur := d
	for _, p := range strings.Split(path, ".") {
		o, ok := cur.(*Obj)
		if !ok || o == nil {
			return nil, false
		}
		v, ok := o.M[p]
		if !ok {
			return nil, false
		}
		cur = v
	}
	return cur, true
}

// getOr is Python get(d, path, default).
func getOr(d any, path string, def any) any {
	if v, ok := getPath(d, path); ok {
		return v
	}
	return def
}

func str(v any) (string, bool) { s, ok := v.(string); return s, ok }

// truthy follows Python truthiness for the JSON value kinds.
func truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case int:
		return x != 0
	case float64:
		return x != 0
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case *Obj:
		return x.Len() > 0
	}
	return true
}

// jsonEqual compares two values as Python == does for dictionaries (the order of the keys does not matter).
func jsonEqual(a, b any) bool { return Canon(a) == Canon(b) }

// ---------------------------------------------------------------- writers

func writeString(sb *strings.Builder, s string) {
	sb.WriteByte('"')
	for _, r := range s {
		switch r {
		case '"':
			sb.WriteString(`\"`)
		case '\\':
			sb.WriteString(`\\`)
		case '\b':
			sb.WriteString(`\b`)
		case '\f':
			sb.WriteString(`\f`)
		case '\n':
			sb.WriteString(`\n`)
		case '\r':
			sb.WriteString(`\r`)
		case '\t':
			sb.WriteString(`\t`)
		default:
			if r < 0x20 {
				fmt.Fprintf(sb, `\u%04x`, r)
			} else if r == utf8.RuneError {
				sb.WriteString("\uFFFD")
			} else {
				sb.WriteRune(r)
			}
		}
	}
	sb.WriteByte('"')
}

func writeFloat(sb *strings.Builder, f float64) {
	if f == math.Trunc(f) && math.Abs(f) < 1e16 {
		sb.WriteString(strconv.FormatFloat(f, 'f', 1, 64))
		return
	}
	sb.WriteString(strconv.FormatFloat(f, 'g', -1, 64))
}

func writeScalar(sb *strings.Builder, v any) bool {
	switch x := v.(type) {
	case nil:
		sb.WriteString("null")
	case bool:
		if x {
			sb.WriteString("true")
		} else {
			sb.WriteString("false")
		}
	case int:
		sb.WriteString(strconv.Itoa(x))
	case int64:
		sb.WriteString(strconv.FormatInt(x, 10))
	case float64:
		writeFloat(sb, x)
	case string:
		writeString(sb, x)
	default:
		return false
	}
	return true
}

// Canon is the canonical JSON of MG-012: keys sorted by code point, no insignificant whitespace.
func Canon(v any) string {
	var sb strings.Builder
	canonTo(&sb, v)
	return sb.String()
}

func canonTo(sb *strings.Builder, v any) {
	switch x := v.(type) {
	case *Obj:
		keys := append([]string(nil), x.Keys...)
		sort.Strings(keys)
		sb.WriteByte('{')
		for i, k := range keys {
			if i > 0 {
				sb.WriteByte(',')
			}
			writeString(sb, k)
			sb.WriteByte(':')
			canonTo(sb, x.M[k])
		}
		sb.WriteByte('}')
	case []any:
		sb.WriteByte('[')
		for i, e := range x {
			if i > 0 {
				sb.WriteByte(',')
			}
			canonTo(sb, e)
		}
		sb.WriteByte(']')
	case []string:
		canonTo(sb, strs(x))
	default:
		if !writeScalar(sb, v) {
			panic(fmt.Sprintf("canon: unsupported value %T", v))
		}
	}
}

// Pretty is the document form of the files that aibox writes: two-space indent, members in insertion order, a final
// newline (Python json.dumps(indent=2, ensure_ascii=False)).
func Pretty(v any) string {
	var sb strings.Builder
	prettyTo(&sb, v, 0)
	sb.WriteByte('\n')
	return sb.String()
}

func prettyTo(sb *strings.Builder, v any, depth int) {
	pad := strings.Repeat("  ", depth+1)
	end := strings.Repeat("  ", depth)
	switch x := v.(type) {
	case *Obj:
		if x.Len() == 0 {
			sb.WriteString("{}")
			return
		}
		sb.WriteString("{\n")
		for i, k := range x.Keys {
			sb.WriteString(pad)
			writeString(sb, k)
			sb.WriteString(": ")
			prettyTo(sb, x.M[k], depth+1)
			if i < len(x.Keys)-1 {
				sb.WriteByte(',')
			}
			sb.WriteByte('\n')
		}
		sb.WriteString(end + "}")
	case []any:
		if len(x) == 0 {
			sb.WriteString("[]")
			return
		}
		sb.WriteString("[\n")
		for i, e := range x {
			sb.WriteString(pad)
			prettyTo(sb, e, depth+1)
			if i < len(x)-1 {
				sb.WriteByte(',')
			}
			sb.WriteByte('\n')
		}
		sb.WriteString(end + "]")
	case []string:
		prettyTo(sb, strs(x), depth)
	default:
		if !writeScalar(sb, v) {
			panic(fmt.Sprintf("pretty: unsupported value %T", v))
		}
	}
}

func strs(x []string) []any {
	out := make([]any, len(x))
	for i, s := range x {
		out[i] = s
	}
	return out
}

// Sha is "sha256:" and the hex digest.
func Sha(data []byte) string {
	h := sha256.Sum256(data)
	return "sha256:" + hex.EncodeToString(h[:])
}

// ShaString hashes a string.
func ShaString(s string) string { return Sha([]byte(s)) }
