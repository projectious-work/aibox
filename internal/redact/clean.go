package redact

import (
	"regexp"
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"
)

// escapeSequence is a terminal escape sequence: CSI, OSC and the other forms
// that start with ESC.
var escapeSequence = regexp.MustCompile("\x1b\\[[0-?]*[ -/]*[@-~]|\x1b\\][^\x07\x1b]*(?:\x07|\x1b\\\\)?|\x1b[ -/]*[0-~]?")

// Clean is textRules.events for text from a child or a project: escape
// sequences are dropped, C0, C1 and DEL become a space and the characters of
// the category Cf are removed.
func Clean(text string) string {
	return strings.Map(func(r rune) rune {
		switch {
		case unicode.IsControl(r):
			return ' '
		case unicode.Is(unicode.Cf, r):
			return -1
		}
		return r
	}, escapeSequence.ReplaceAllString(text, ""))
}

// SecretsSplit is the first step of readLogs.entry.order (textRules.readLogs):
// it searches a copy without escape sequences and without the characters of
// Cc and Cf, and replaces in the raw text every span from the first to the
// last character of a match. Text without a match is returned unchanged.
func (r *Redactor) SecretsSplit(raw string) string {
	var copied strings.Builder
	var origin []int // position in raw of each byte of the copy
	skip := escapeSequence.FindAllStringIndex(raw, -1)
	for i := 0; i < len(raw); {
		if len(skip) > 0 && i >= skip[0][0] {
			i, skip = skip[0][1], skip[1:]
			continue
		}
		c, size := utf8.DecodeRuneInString(raw[i:])
		if !unicode.IsControl(c) && !unicode.Is(unicode.Cf, c) {
			for k := 0; k < size; k++ {
				copied.WriteByte(raw[i+k])
				origin = append(origin, i+k)
			}
		}
		i += size
	}
	text := copied.String()
	var spans [][2]int
	add := func(from, to int) {
		if to > from {
			spans = append(spans, [2]int{origin[from], origin[to-1] + 1})
		}
	}
	if r != nil {
		for _, secret := range r.secrets {
			for at := 0; ; {
				found := strings.Index(text[at:], secret)
				if found < 0 {
					break
				}
				add(at+found, at+found+len(secret))
				at += found + 1
			}
		}
	}
	for _, shape := range shapes {
		for _, m := range shape.FindAllStringIndex(text, -1) {
			add(m[0], m[1])
		}
	}
	if len(spans) == 0 {
		return raw
	}
	sort.Slice(spans, func(i, j int) bool { return spans[i][0] < spans[j][0] })
	var out strings.Builder
	at := 0
	for i := 0; i < len(spans); {
		from, to := spans[i][0], spans[i][1]
		for i++; i < len(spans) && spans[i][0] <= to; i++ {
			to = max(to, spans[i][1])
		}
		out.WriteString(raw[at:from])
		out.WriteString(Replacement)
		at = to
	}
	out.WriteString(raw[at:])
	return out.String()
}

// Tail is the order of the stderrTail of a child: redact, remove escape
// sequences and control characters, redact again, cut to the last limit
// characters and redact the cut text.
func (r *Redactor) Tail(text string, limit int) string {
	text = r.Secrets(Clean(r.Secrets(r.SecretsSplit(text))))
	if runes := []rune(text); len(runes) > limit {
		text = string(runes[len(runes)-limit:])
	}
	return r.Secrets(text)
}
