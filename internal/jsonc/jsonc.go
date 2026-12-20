// Package jsonc is the one entry to the parsing of JSON with comments in the
// binary. It checks the nesting depth before the parser sees the text
// (doctor@v3 limits.nestingDepth, DR-053): the parser of the vendored library
// recurses with the depth of its input and a document of a million brackets
// would crash the process instead of being rejected.
package jsonc

import (
	"encoding/json"
	"errors"

	"github.com/tailscale/hujson"
)

// MaxDepth is the deepest nesting of arrays and objects that is parsed; it is
// stated once, here, and equals limits.nestingDepth of doctor@v3.
const MaxDepth = 10000

// ErrTooDeep is the error of a document that nests deeper than MaxDepth.
var ErrTooDeep = errors.New("jsonc: nesting is deeper than the limit")

// CheckDepth returns ErrTooDeep where the text nests arrays and objects deeper
// than MaxDepth. Brackets inside strings and comments do not count. It does
// not judge the syntax; the parser does.
func CheckDepth(data []byte) error {
	depth := 0
	for i := 0; i < len(data); i++ {
		switch c := data[i]; c {
		case '"':
			for i++; i < len(data) && data[i] != '"'; i++ {
				if data[i] == '\\' {
					i++
				}
			}
		case '/':
			if i+1 < len(data) && data[i+1] == '/' {
				for i += 2; i < len(data) && data[i] != '\n'; i++ {
				}
			} else if i+1 < len(data) && data[i+1] == '*' {
				i += 2
				for i+1 < len(data) && !(data[i] == '*' && data[i+1] == '/') {
					i++
				}
				i++
			}
		case '[', '{':
			depth++
			if depth > MaxDepth {
				return ErrTooDeep
			}
		case ']', '}':
			if depth > 0 {
				depth--
			}
		}
	}
	return nil
}

// Standardize returns the standard JSON of a document with comments and
// trailing commas. The input is not changed.
func Standardize(data []byte) ([]byte, error) {
	if err := CheckDepth(data); err != nil {
		return nil, err
	}
	return hujson.Standardize(append([]byte(nil), data...))
}

// Unmarshal parses a document with comments into v.
func Unmarshal(data []byte, v any) error {
	standard, err := Standardize(data)
	if err != nil {
		return err
	}
	return json.Unmarshal(standard, v)
}
