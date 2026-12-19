package review

import (
	"regexp"
	"strings"
)

// Error is a refusal of aibox-review (errors.codes of interfaces.json). The message holds no secret (RV-053).
type Error struct {
	Code       string
	Message    string
	Exit       int
	NextAction string
}

func (e *Error) Error() string { return e.Message }

var errorTable = map[string]struct {
	exit int
	next string
}{
	"invalid_input":            {3, "edit_input"},
	"usage_error":              {2, "edit_input"},
	"unsupported_remote":       {3, "edit_input"},
	"unsupported_host":         {3, "edit_input"},
	"not_a_repository":         {4, "none"},
	"tool_missing":             {4, "install_tool"},
	"write_not_authorized":     {3, "use_web_fallback"},
	"no_credential":            {3, "use_web_fallback"},
	"target_not_owned":         {3, "edit_input"},
	"fetch_failed":             {1, "retry"},
	"repository_config_unsafe": {3, "edit_input"},
	"unsafe_ref_path":          {3, "edit_input"},
	"objects_missing":          {4, "none"},
	"bound_exceeded":           {1, "none"},
	"internal_error":           {1, "none"},
}

// NewError builds the error of a code; the message is redacted and shortened to the 512 characters of the schema.
func NewError(code, message string) *Error {
	t, ok := errorTable[code]
	if !ok {
		panic("review: unknown error code " + code)
	}
	message = StripControl(RedactURLs(message))
	if len(message) > 500 {
		message = message[:497] + "..."
	}
	if message == "" {
		message = code
	}
	return &Error{Code: code, Message: message, Exit: t.exit, NextAction: t.next}
}

// ErrorObject is the JSON form of an error (schemas/review-error.schema.json).
func (e *Error) Object() map[string]any {
	return map[string]any{"schemaVersion": "aibox.review-error/v1", "error": e.Code, "message": e.Message, "nextAction": e.NextAction}
}

var (
	userinfoRe = regexp.MustCompile(`(://)[^/@\s]+@`)
	queryRe    = regexp.MustCompile(`(://[^\s?#]+)[?#]\S*`)
	leakRe     = regexp.MustCompile(`://[^/@\s]+@`)
)

// RedactURLs is RV-053: the userinfo, the query and the fragment of every URL of a message are replaced.
func RedactURLs(text string) string {
	text = userinfoRe.ReplaceAllString(text, "${1}<redacted>@")
	return queryRe.ReplaceAllString(text, "${1}?<redacted>")
}

// HasURLUserinfo reports whether a text still holds a userinfo that is not redacted (the pattern of the error schema).
func HasURLUserinfo(text string) bool {
	for _, m := range leakRe.FindAllString(text, -1) {
		if !strings.HasPrefix(m, "://<redacted>@") {
			return true
		}
	}
	return false
}

// StripControl is RV-021: a control character (U+0000 to U+001F, U+007F, U+0080 to U+009F) is shown as \xNN (the code
// point in at least two hexadecimal digits for the C1 range).
func StripControl(s string) string {
	var b strings.Builder
	for _, r := range s {
		switch {
		case r < 0x20 || r == 0x7f:
			b.WriteString(hexEscape(byte(r)))
		case r >= 0x80 && r <= 0x9f:
			// U+0080 to U+009F are two bytes in UTF-8; the escape names the code point.
			b.WriteString(`\x` + strings.ToLower(string("0123456789abcdef"[r>>4])+string("0123456789abcdef"[r&15])))
		case r == 0xfffd:
			b.WriteRune(r)
		default:
			b.WriteRune(r)
		}
	}
	return b.String()
}

func hexEscape(b byte) string {
	const d = "0123456789abcdef"
	return `\x` + string(d[b>>4]) + string(d[b&15])
}

// EscapePath shows the bytes that are not valid UTF-8, and every control character, as \xNN (RV-017, RV-021).
func EscapePath(raw []byte) string {
	var b strings.Builder
	for i := 0; i < len(raw); {
		r, size := decodeRune(raw[i:])
		if r == invalidRune {
			b.WriteString(hexEscape(raw[i]))
			i++
			continue
		}
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r <= 0x9f) {
			for k := 0; k < size; k++ {
				b.WriteString(hexEscape(raw[i+k]))
			}
		} else {
			b.Write(raw[i : i+size])
		}
		i += size
	}
	return b.String()
}
