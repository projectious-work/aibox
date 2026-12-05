// Package harnessmerge merges managed MCP and hook entries into the
// project-scope native files of the harnesses (harness-state@v1, rules M1 to
// M14). It treats every project file as untrusted data: it executes nothing,
// writes only below the resolved project directory and keeps everything that
// it does not own.
package harnessmerge

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"sort"
	"strings"
	"unicode/utf8"
)

// Value is a JSON value: nil, bool, string, json.Number, []Value or *Object.
type Value any

// Object is a JSON object that keeps member order.
type Object struct {
	keys   []string
	values map[string]Value
}

// NewObject returns an empty object.
func NewObject() *Object { return &Object{values: map[string]Value{}} }

// Get returns a member.
func (o *Object) Get(key string) (Value, bool) {
	value, ok := o.values[key]
	return value, ok
}

// Set replaces a member in place or appends it.
func (o *Object) Set(key string, value Value) {
	if _, ok := o.values[key]; !ok {
		o.keys = append(o.keys, key)
	}
	o.values[key] = value
}

// Delete removes a member.
func (o *Object) Delete(key string) {
	if _, ok := o.values[key]; !ok {
		return
	}
	delete(o.values, key)
	for index, existing := range o.keys {
		if existing == key {
			o.keys = append(o.keys[:index:index], o.keys[index+1:]...)
			break
		}
	}
}

// Keys returns the member names in order.
func (o *Object) Keys() []string { return append([]string(nil), o.keys...) }

// Len is the number of members.
func (o *Object) Len() int { return len(o.keys) }

// Clone copies an object and its members deeply.
func (o *Object) Clone() *Object {
	copyOf := NewObject()
	for _, key := range o.keys {
		copyOf.Set(key, cloneValue(o.values[key]))
	}
	return copyOf
}

func cloneValue(value Value) Value {
	switch v := value.(type) {
	case *Object:
		return v.Clone()
	case []Value:
		out := make([]Value, len(v))
		for index, item := range v {
			out[index] = cloneValue(item)
		}
		return out
	}
	return value
}

// Equal compares two values; object member order does not matter.
func Equal(a, b Value) bool {
	switch x := a.(type) {
	case *Object:
		y, ok := b.(*Object)
		if !ok || x.Len() != y.Len() {
			return false
		}
		for _, key := range x.keys {
			other, present := y.values[key]
			if !present || !Equal(x.values[key], other) {
				return false
			}
		}
		return true
	case []Value:
		y, ok := b.([]Value)
		if !ok || len(x) != len(y) {
			return false
		}
		for index := range x {
			if !Equal(x[index], y[index]) {
				return false
			}
		}
		return true
	case json.Number:
		y, ok := b.(json.Number)
		return ok && x == y
	}
	return a == b
}

const maxDepth = 512

// ErrNotStrictJSON reports a document that is not strict JSON: a comment, a
// trailing comma, a duplicate key, a non-finite number, trailing data or
// nesting beyond the limit.
var ErrNotStrictJSON = errors.New("not strict JSON")

// ParseStrict reads one strict JSON document.
func ParseStrict(text []byte) (Value, error) {
	if !utf8.Valid(text) {
		return nil, ErrNotStrictJSON
	}
	decoder := json.NewDecoder(bytes.NewReader(text))
	decoder.UseNumber()
	value, err := parseValue(decoder, 0)
	if err != nil {
		return nil, ErrNotStrictJSON
	}
	if _, err := decoder.Token(); err != io.EOF {
		return nil, ErrNotStrictJSON
	}
	return value, nil
}

func parseValue(decoder *json.Decoder, depth int) (Value, error) {
	if depth > maxDepth {
		return nil, ErrNotStrictJSON
	}
	token, err := decoder.Token()
	if err != nil {
		return nil, err
	}
	switch t := token.(type) {
	case json.Delim:
		switch t {
		case '{':
			object := NewObject()
			for decoder.More() {
				keyToken, err := decoder.Token()
				if err != nil {
					return nil, err
				}
				key, ok := keyToken.(string)
				if !ok {
					return nil, ErrNotStrictJSON
				}
				if _, duplicate := object.values[key]; duplicate {
					return nil, ErrNotStrictJSON
				}
				member, err := parseValue(decoder, depth+1)
				if err != nil {
					return nil, err
				}
				object.Set(key, member)
			}
			if _, err := decoder.Token(); err != nil {
				return nil, err
			}
			return object, nil
		case '[':
			list := []Value{}
			for decoder.More() {
				item, err := parseValue(decoder, depth+1)
				if err != nil {
					return nil, err
				}
				list = append(list, item)
			}
			if _, err := decoder.Token(); err != nil {
				return nil, err
			}
			return list, nil
		}
		return nil, ErrNotStrictJSON
	default:
		return token, nil
	}
}

// quote writes a JSON string without ASCII escaping, as the marker and file
// serialization of M9 require.
func quote(builder *strings.Builder, text string) {
	builder.WriteByte('"')
	for _, r := range text {
		switch {
		case r == '"':
			builder.WriteString(`\"`)
		case r == '\\':
			builder.WriteString(`\\`)
		case r == '\n':
			builder.WriteString(`\n`)
		case r == '\r':
			builder.WriteString(`\r`)
		case r == '\t':
			builder.WriteString(`\t`)
		case r == '\b':
			builder.WriteString(`\b`)
		case r == '\f':
			builder.WriteString(`\f`)
		case r < 0x20:
			builder.WriteString(`\u00`)
			builder.WriteString(string("0123456789abcdef"[r>>4]))
			builder.WriteString(string("0123456789abcdef"[r&0xf]))
		default:
			builder.WriteRune(r)
		}
	}
	builder.WriteByte('"')
}

// Marshal serializes with two-space indentation, existing key order, no ASCII
// escaping, LF and one final newline (M9).
func Marshal(value Value) string {
	var builder strings.Builder
	writeIndented(&builder, value, 0)
	builder.WriteByte('\n')
	return builder.String()
}

func writeIndented(builder *strings.Builder, value Value, level int) {
	pad := strings.Repeat("  ", level+1)
	switch v := value.(type) {
	case *Object:
		if v.Len() == 0 {
			builder.WriteString("{}")
			return
		}
		builder.WriteString("{\n")
		for index, key := range v.keys {
			builder.WriteString(pad)
			quote(builder, key)
			builder.WriteString(": ")
			writeIndented(builder, v.values[key], level+1)
			if index < len(v.keys)-1 {
				builder.WriteByte(',')
			}
			builder.WriteByte('\n')
		}
		builder.WriteString(strings.Repeat("  ", level) + "}")
	case []Value:
		if len(v) == 0 {
			builder.WriteString("[]")
			return
		}
		builder.WriteString("[\n")
		for index, item := range v {
			builder.WriteString(pad)
			writeIndented(builder, item, level+1)
			if index < len(v)-1 {
				builder.WriteByte(',')
			}
			builder.WriteByte('\n')
		}
		builder.WriteString(strings.Repeat("  ", level) + "]")
	default:
		writeScalar(builder, value)
	}
}

func writeScalar(builder *strings.Builder, value Value) {
	switch v := value.(type) {
	case nil:
		builder.WriteString("null")
	case bool:
		if v {
			builder.WriteString("true")
		} else {
			builder.WriteString("false")
		}
	case string:
		quote(builder, v)
	case json.Number:
		builder.WriteString(v.String())
	}
}

// canonical serializes with sorted keys, separators "," and ":" and no ASCII
// escaping, the form that the ownership hash covers.
func canonical(builder *strings.Builder, value Value) {
	switch v := value.(type) {
	case *Object:
		keys := v.Keys()
		sort.Strings(keys)
		builder.WriteByte('{')
		for index, key := range keys {
			if index > 0 {
				builder.WriteByte(',')
			}
			quote(builder, key)
			builder.WriteByte(':')
			canonical(builder, v.values[key])
		}
		builder.WriteByte('}')
	case []Value:
		builder.WriteByte('[')
		for index, item := range v {
			if index > 0 {
				builder.WriteByte(',')
			}
			canonical(builder, item)
		}
		builder.WriteByte(']')
	default:
		writeScalar(builder, value)
	}
}

// Digest is the lowercase hex SHA-256 of the canonical form of a value.
func Digest(value Value) string {
	var builder strings.Builder
	canonical(&builder, value)
	return sum(builder.String())
}

func sum(text string) string {
	digest := sha256.Sum256([]byte(text))
	return hex.EncodeToString(digest[:])
}
