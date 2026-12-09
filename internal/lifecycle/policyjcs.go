package lifecycle

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"math"
	"reflect"
	"sort"
	"strconv"
	"strings"
	"unicode/utf16"
	"unicode/utf8"
)

// parsePolicyValue decodes the policy text as one JSON value. It refuses what
// a typed decoder would silently repair: invalid UTF-8, a repeated member name
// and member names that differ only in case (reading B1 of
// environment-lifecycle@v2). Numbers keep their text.
func parsePolicyValue(data []byte) (any, error) {
	bad := errors.New("the policy does not match its schema")
	if !utf8.Valid(data) || hasLoneSurrogateEscape(data) {
		return nil, bad
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.UseNumber()
	value, err := readValue(decoder)
	if err != nil {
		return nil, bad
	}
	if _, err := decoder.Token(); !errors.Is(err, io.EOF) {
		return nil, bad
	}
	return value, nil
}

func readValue(decoder *json.Decoder) (any, error) {
	token, err := decoder.Token()
	if err != nil {
		return nil, err
	}
	delim, isDelim := token.(json.Delim)
	if !isDelim {
		return token, nil
	}
	switch delim {
	case '[':
		list := []any{}
		for decoder.More() {
			item, err := readValue(decoder)
			if err != nil {
				return nil, err
			}
			list = append(list, item)
		}
		if _, err := decoder.Token(); err != nil {
			return nil, err
		}
		return list, nil
	case '{':
		object := map[string]any{}
		folded := map[string]bool{}
		for decoder.More() {
			keyToken, err := decoder.Token()
			if err != nil {
				return nil, err
			}
			key, _ := keyToken.(string)
			lower := strings.ToLower(key)
			if _, dup := object[key]; dup || folded[lower] {
				return nil, errors.New("a member name is repeated")
			}
			folded[lower] = true
			item, err := readValue(decoder)
			if err != nil {
				return nil, err
			}
			object[key] = item
		}
		if _, err := decoder.Token(); err != nil {
			return nil, err
		}
		return object, nil
	}
	return nil, errors.New("unexpected delimiter")
}

// jcs serializes a decoded JSON value as RFC 8785 requires: no space, object
// members sorted by UTF-16 code units, strings escaped as `"`, `\` and the
// control characters below U+0020 only, numbers in ES6 form.
func jcs(value any) ([]byte, error) {
	var b bytes.Buffer
	if err := jcsWrite(&b, value); err != nil {
		return nil, err
	}
	return b.Bytes(), nil
}

func jcsWrite(b *bytes.Buffer, value any) error {
	switch v := value.(type) {
	case nil:
		b.WriteString("null")
	case bool:
		b.WriteString(strconv.FormatBool(v))
	case string:
		jcsString(b, v)
	case json.Number:
		f, err := strconv.ParseFloat(v.String(), 64)
		if err != nil || math.IsInf(f, 0) || math.IsNaN(f) {
			return errors.New("a number is not representable")
		}
		b.WriteString(jcsNumber(f))
	case []any:
		b.WriteByte('[')
		for i, item := range v {
			if i > 0 {
				b.WriteByte(',')
			}
			if err := jcsWrite(b, item); err != nil {
				return err
			}
		}
		b.WriteByte(']')
	case map[string]any:
		keys := make([]string, 0, len(v))
		for key := range v {
			keys = append(keys, key)
		}
		sort.Slice(keys, func(i, j int) bool { return utf16Less(keys[i], keys[j]) })
		b.WriteByte('{')
		for i, key := range keys {
			if i > 0 {
				b.WriteByte(',')
			}
			jcsString(b, key)
			b.WriteByte(':')
			if err := jcsWrite(b, v[key]); err != nil {
				return err
			}
		}
		b.WriteByte('}')
	default:
		return errors.New("a value has no JSON form")
	}
	return nil
}

func utf16Less(a, b string) bool {
	x, y := utf16.Encode([]rune(a)), utf16.Encode([]rune(b))
	for i := 0; i < len(x) && i < len(y); i++ {
		if x[i] != y[i] {
			return x[i] < y[i]
		}
	}
	return len(x) < len(y)
}

func jcsString(b *bytes.Buffer, s string) {
	const hexDigits = "0123456789abcdef"
	b.WriteByte('"')
	for _, r := range s {
		switch {
		case r == '"':
			b.WriteString(`\"`)
		case r == '\\':
			b.WriteString(`\\`)
		case r == '\b':
			b.WriteString(`\b`)
		case r == '\f':
			b.WriteString(`\f`)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\r':
			b.WriteString(`\r`)
		case r == '\t':
			b.WriteString(`\t`)
		case r < 0x20:
			b.WriteString(`\u00`)
			b.WriteByte(hexDigits[r>>4])
			b.WriteByte(hexDigits[r&0xf])
		default:
			b.WriteRune(r)
		}
	}
	b.WriteByte('"')
}

// jcsNumber is the ES6 Number-to-string form of a finite double.
func jcsNumber(f float64) string {
	if f == 0 {
		return "0"
	}
	s := strconv.FormatFloat(f, 'e', -1, 64)
	mantissa, exp, _ := strings.Cut(s, "e")
	n, _ := strconv.Atoi(exp)
	sign := ""
	if strings.HasPrefix(mantissa, "-") {
		sign, mantissa = "-", mantissa[1:]
	}
	digits := strings.Replace(mantissa, ".", "", 1)
	k := len(digits)
	e := n + 1 // the decimal point position of ES6
	switch {
	case k <= e && e <= 21:
		return sign + digits + strings.Repeat("0", e-k)
	case 0 < e && e <= 21:
		return sign + digits[:e] + "." + digits[e:]
	case -6 < e && e <= 0:
		return sign + "0." + strings.Repeat("0", -e) + digits
	}
	expSign := "+"
	if e-1 < 0 {
		expSign = "-"
	}
	abs := e - 1
	if abs < 0 {
		abs = -abs
	}
	if k == 1 {
		return sign + digits + "e" + expSign + strconv.Itoa(abs)
	}
	return sign + digits[:1] + "." + digits[1:] + "e" + expSign + strconv.Itoa(abs)
}

// hasLoneSurrogateEscape is true where a JSON string holds a \uD800 to \uDFFF
// escape that is not one half of a valid pair. Such a string is not I-JSON
// (RFC 7493, 2.1), and a decoder would turn it into U+FFFD.
func hasLoneSurrogateEscape(data []byte) bool {
	hex4 := func(at int) (rune, bool) {
		if at+4 > len(data) {
			return 0, false
		}
		var r rune
		for _, c := range data[at : at+4] {
			switch {
			case c >= '0' && c <= '9':
				r = r<<4 | rune(c-'0')
			case c >= 'a' && c <= 'f':
				r = r<<4 | rune(c-'a'+10)
			case c >= 'A' && c <= 'F':
				r = r<<4 | rune(c-'A'+10)
			default:
				return 0, false
			}
		}
		return r, true
	}
	inString := false
	for i := 0; i < len(data); i++ {
		c := data[i]
		if !inString {
			inString = c == '"'
			continue
		}
		switch c {
		case '"':
			inString = false
		case '\\':
			if i+1 >= len(data) {
				return false
			}
			if data[i+1] != 'u' {
				i++
				continue
			}
			r, ok := hex4(i + 2)
			if !ok {
				return false // the decoder refuses it
			}
			i += 5
			switch {
			case r >= 0xDC00 && r <= 0xDFFF:
				return true
			case r >= 0xD800 && r <= 0xDBFF:
				if i+6 < len(data) && data[i+1] == '\\' && data[i+2] == 'u' {
					if low, ok := hex4(i + 3); ok && low >= 0xDC00 && low <= 0xDFFF {
						i += 6
						continue
					}
				}
				return true
			}
		}
	}
	return false
}

// exactNames checks that every member name of value is exactly a name of the
// schema type t, at every depth. A typed decoder matches names without regard
// to case and to Unicode folds (for example the long s), which would let a
// name other than the schema's pass.
func exactNames(value any, t reflect.Type) bool {
	switch t.Kind() {
	case reflect.Slice:
		list, ok := value.([]any)
		if !ok {
			return true
		}
		for _, item := range list {
			if !exactNames(item, t.Elem()) {
				return false
			}
		}
	case reflect.Ptr:
		return exactNames(value, t.Elem())
	case reflect.Struct:
		object, ok := value.(map[string]any)
		if !ok {
			return true
		}
		fields := map[string]reflect.Type{}
		for i := 0; i < t.NumField(); i++ {
			name, _, _ := strings.Cut(t.Field(i).Tag.Get("json"), ",")
			if name == "" || name == "-" {
				if t.Field(i).Anonymous {
					for j := 0; j < t.Field(i).Type.NumField(); j++ {
						inner, _, _ := strings.Cut(t.Field(i).Type.Field(j).Tag.Get("json"), ",")
						fields[inner] = t.Field(i).Type.Field(j).Type
					}
				}
				continue
			}
			fields[name] = t.Field(i).Type
		}
		for key, item := range object {
			ft, known := fields[key]
			if !known || !exactNames(item, ft) {
				return false
			}
		}
	}
	return true
}
