// Package jsonc is the one entry to the parsing of JSON with comments in the
// binary. It checks the nesting depth before the parser sees the text
// (doctor@v3 limits.nestingDepth, DR-053): the parser of the vendored library
// recurses with the depth of its input and a document of a million brackets
// would crash the process instead of being rejected.
package jsonc

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"strconv"
	"unicode/utf8"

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

// ErrAmbiguous is the error of a document that the parser of the pinned Dev
// Container CLI (jsonc-parser, and JSON.parse for the lockfile) reads
// differently from this one (TR-010).
var ErrAmbiguous = errors.New("jsonc: the text is read differently by the Dev Container CLI")

// Standardize returns the standard JSON of a document with comments and
// trailing commas. The input is not changed. A document that two parsers
// could read differently is refused with ErrAmbiguous.
func Standardize(data []byte) ([]byte, error) {
	if err := CheckDepth(data); err != nil {
		return nil, err
	}
	if err := checkText(data); err != nil {
		return nil, err
	}
	standard, err := hujson.Standardize(append([]byte(nil), data...))
	if err != nil {
		return nil, err
	}
	if err := checkNames(standard); err != nil {
		return nil, err
	}
	return standard, nil
}

// checkText refuses bytes that are decoded differently: invalid UTF-8, a byte
// order mark at the start, a lone surrogate escape in a string, and a carriage
// return that ends a line comment for jsonc-parser and not for hujson.
func checkText(data []byte) error {
	if !utf8.Valid(data) || bytes.HasPrefix(data, []byte("\ufeff")) {
		return ErrAmbiguous
	}
	for i := 0; i < len(data); i++ {
		switch data[i] {
		case '"':
			high := false
			for i++; i < len(data) && data[i] != '"'; i++ {
				unit := uint64(0)
				if data[i] == '\\' && i+1 < len(data) {
					i++
					if data[i] == 'u' && i+4 < len(data) {
						unit, _ = strconv.ParseUint(string(data[i+1:i+5]), 16, 16)
						i += 4
					}
				}
				if low := unit >= 0xdc00 && unit <= 0xdfff; low != high {
					return ErrAmbiguous
				}
				high = unit >= 0xd800 && unit <= 0xdbff
			}
			if high {
				return ErrAmbiguous
			}
		case '/':
			if i+1 < len(data) && data[i+1] == '/' {
				for i += 2; i < len(data) && data[i] != '\n'; i++ {
					if data[i] == '\r' && (i+1 >= len(data) || data[i+1] != '\n') {
						return ErrAmbiguous
					}
				}
			} else if i+1 < len(data) && data[i+1] == '*' {
				for i += 2; i+1 < len(data) && !(data[i] == '*' && data[i+1] == '/'); i++ {
				}
				i++
			}
		}
	}
	return nil
}

// prototypeNames are members that a JavaScript object reads as more than a
// member: jsonc-parser assigns __proto__ as the prototype of the object, so
// that what it holds is inherited, and code that looks the others up finds
// the prototype.
var prototypeNames = map[string]bool{"__proto__": true, "constructor": true, "prototype": true}

// checkNames refuses an object that holds a name twice, where readers differ
// in whether they replace or merge, and the names of prototypeNames.
func checkNames(standard []byte) error {
	decoder := json.NewDecoder(bytes.NewReader(standard))
	decoder.UseNumber()
	// one frame per open array or object; names is nil for an array
	type frame struct {
		names map[string]bool
		key   bool // the next string is a name
	}
	var stack []*frame
	for {
		token, err := decoder.Token()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		var top *frame
		if len(stack) > 0 {
			top = stack[len(stack)-1]
		}
		if name, ok := token.(string); ok && top != nil && top.key {
			if top.names[name] || prototypeNames[name] {
				return ErrAmbiguous
			}
			top.names[name], top.key = true, false
			continue
		}
		switch token {
		case json.Delim('}'), json.Delim(']'):
			stack = stack[:len(stack)-1]
			continue
		}
		// a value: the object that holds it expects a name next
		if top != nil && top.names != nil {
			top.key = true
		}
		switch token {
		case json.Delim('{'):
			stack = append(stack, &frame{names: map[string]bool{}, key: true})
		case json.Delim('['):
			stack = append(stack, &frame{})
		}
	}
}

// Unmarshal parses a document with comments into v.
func Unmarshal(data []byte, v any) error {
	standard, err := Standardize(data)
	if err != nil {
		return err
	}
	return json.Unmarshal(standard, v)
}
