package sidebar

import (
	"fmt"
	"strings"
	"unicode"
)

// StripControls removes every character of the Unicode categories Cc and Cf (SB-052), then cuts at limit characters.
func StripControls(s string, limit int) string {
	out := make([]rune, 0, len(s))
	for _, r := range s {
		if unicode.In(r, unicode.Cc, unicode.Cf) {
			continue
		}
		out = append(out, r)
		if len(out) >= limit {
			break
		}
	}
	return string(out)
}

func inRanges(r rune, tab [][2]rune) bool {
	lo, hi := 0, len(tab)-1
	for lo <= hi {
		m := (lo + hi) / 2
		switch {
		case r < tab[m][0]:
			hi = m - 1
		case r > tab[m][1]:
			lo = m + 1
		default:
			return true
		}
	}
	return false
}

// RuneWidth is the display width of a character: 0 for combining and format characters, 2 for wide ones.
func RuneWidth(r rune) int {
	if inRanges(r, zeroRanges) {
		return 0
	}
	if inRanges(r, wideRanges) {
		return 2
	}
	return 1
}

// Width is the display width of a string.
func Width(s string) int {
	n := 0
	for _, r := range s {
		n += RuneWidth(r)
	}
	return n
}

// Cut cuts s to w display columns; where it was cut the last column is the ellipsis.
func Cut(s string, w int) string {
	if Width(s) <= w {
		return s
	}
	var b strings.Builder
	used := 0
	for _, r := range s {
		if used+RuneWidth(r) > w-1 {
			break
		}
		b.WriteRune(r)
		used += RuneWidth(r)
	}
	return b.String() + "…"
}

// Wrap wraps text at spaces to w columns; the first line starts with first, the others with cont.
func Wrap(text string, w int, first, cont string) []string {
	var lines []string
	cur := first
	for _, word := range strings.Split(text, " ") {
		sep := " "
		if strings.TrimSpace(cur) == "" {
			sep = ""
		}
		if Width(cur+sep+word) <= w {
			cur += sep + word
			continue
		}
		if strings.TrimSpace(cur) != "" {
			lines = append(lines, cur)
			cur = cont
		}
		if Width(cur+word) > w {
			word = Cut(word, w-Width(cur))
		}
		cur += word
	}
	return append(lines, cur)
}

// FmtTokens formats a token count (SB-036).
func FmtTokens(n int64) string {
	trim := func(t int64, suffix string) string {
		s := fmt.Sprintf("%d.%d", t/10, t%10)
		return strings.TrimSuffix(s, ".0") + suffix
	}
	if n < 1000 {
		return fmt.Sprint(n)
	}
	if n < 999950 {
		return trim((n*10+500)/1000, "k")
	}
	return trim((n*10+500000)/1000000, "M")
}

// FmtAge formats an age in seconds.
func FmtAge(s int64) string {
	switch {
	case s < 60:
		return fmt.Sprintf("%ds", s)
	case s < 3600:
		return fmt.Sprintf("%dm", s/60)
	case s < 86400:
		return fmt.Sprintf("%dh", s/3600)
	}
	return fmt.Sprintf("%dd", s/86400)
}

// FmtReset formats the remaining time to a reset.
func FmtReset(sec int64) string {
	switch {
	case sec < 60:
		return "<1m"
	case sec < 3600:
		return fmt.Sprintf("%dm", sec/60)
	case sec < 86400:
		return fmt.Sprintf("%dh%02dm", sec/3600, (sec%3600)/60)
	}
	return fmt.Sprintf("%dd%dh", sec/86400, (sec%86400)/3600)
}
