package preview

import (
	"strings"
	"unicode/utf8"
)

const replacement = "\uFFFD"

// decodeReplace decodes UTF-8 and replaces each maximal invalid subpart by one U+FFFD (the "replace" error
// handler of Python and the WHATWG decoder), unlike Go's per-byte replacement.
func decodeReplace(data []byte) []rune {
	out := make([]rune, 0, len(data))
	for i := 0; i < len(data); {
		b := data[i]
		if b < 0x80 {
			out = append(out, rune(b))
			i++
			continue
		}
		var need int
		lo, hi := byte(0x80), byte(0xBF)
		switch {
		case b >= 0xC2 && b <= 0xDF:
			need = 1
		case b == 0xE0:
			need, lo = 2, 0xA0
		case b >= 0xE1 && b <= 0xEC, b == 0xEE, b == 0xEF:
			need = 2
		case b == 0xED:
			need, hi = 2, 0x9F
		case b == 0xF0:
			need, lo = 3, 0x90
		case b >= 0xF1 && b <= 0xF3:
			need = 3
		case b == 0xF4:
			need, hi = 3, 0x8F
		default:
			out = append(out, '\uFFFD')
			i++
			continue
		}
		j := i + 1
		ok := true
		for k := 0; k < need; k++ {
			if j >= len(data) || data[j] < lo || data[j] > hi {
				ok = false
				break
			}
			lo, hi = 0x80, 0xBF
			j++
		}
		if ok {
			r, _ := utf8.DecodeRune(data[i:j])
			out = append(out, r)
		} else {
			out = append(out, '\uFFFD')
		}
		i = j
	}
	return out
}

func isCSIParam(r rune) bool { return r >= 0x30 && r <= 0x3F }
func isCSIInter(r rune) bool { return r >= 0x20 && r <= 0x2F }
func isCSIFinal(r rune) bool { return r >= 0x40 && r <= 0x7E }

// Sanitize applies a sanitizer class of sandbox.sanitizer ("data", "sgr") to bytes (PV-059).
func Sanitize(data []byte, class string) string {
	s := decodeReplace(data)
	var out strings.Builder
	n := len(s)
	for i := 0; i < n; {
		ch := s[i]
		if ch == 0x1b && class == "sgr" {
			// CSI: ESC [ params intermediates final
			if i+1 < n && s[i+1] == '[' {
				j := i + 2
				for j < n && isCSIParam(s[j]) {
					j++
				}
				pEnd := j
				for j < n && isCSIInter(s[j]) {
					j++
				}
				if j < n && isCSIFinal(s[j]) {
					if s[j] == 'm' && j == pEnd {
						ok := true
						for _, r := range s[i+2 : pEnd] {
							if !(r >= '0' && r <= '9' || r == ';' || r == ':') {
								ok = false
							}
						}
						if ok {
							out.WriteString(string(s[i : j+1]))
						}
					}
					i = j + 1
					continue
				}
			}
			if i+1 < n {
				switch s[i+1] {
				case ']', 'P', 'X', '^', '_':
					j := i + 2
					for j < n {
						if s[j] == 0x07 {
							j++
							break
						}
						if s[j] == 0x1b && j+1 < n && s[j+1] == '\\' {
							j += 2
							break
						}
						j++
					}
					i = j
					continue
				}
				i += 2
			} else {
				i++
			}
			continue
		}
		switch {
		case ch == '\r':
		case ch == '\n' || ch == '\t':
			out.WriteRune(ch)
		case ch < 0x20 || ch == 0x7f || (ch >= 0x80 && ch <= 0x9f):
			out.WriteString(replacement)
		default:
			out.WriteRune(ch)
		}
		i++
	}
	return out.String()
}

// CapText limits text to maxLines lines of at most maxCols code points and maxBytes bytes (PV-038); it reports
// whether it cut.
func CapText(text string, maxLines, maxBytes, maxCols int) (string, bool) {
	if maxCols <= 0 {
		maxCols = 1000
	}
	lines := strings.Split(text, "\n")
	truncated := false
	if len(lines) > maxLines {
		lines, truncated = lines[:maxLines], true
	}
	for i, ln := range lines {
		if utf8.RuneCountInString(ln) > maxCols {
			r := []rune(ln)
			lines[i], truncated = string(r[:maxCols]), true
		}
	}
	text = strings.Join(lines, "\n")
	if len(text) > maxBytes {
		b := []byte(text[:maxBytes])
		for len(b) > 0 && !utf8.Valid(b) {
			b = b[:len(b)-1]
		}
		text, truncated = string(b), true
	}
	return text, truncated
}
