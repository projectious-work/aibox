package lifecycle

import (
	"fmt"
	"strings"
	"unicode"
)

// visible is escaped, cut for a message.
func visible(name string) string {
	s := escaped(name)
	if len(s) > 512 {
		return s[:512] + "..."
	}
	return s
}

// escaped shows each character of the categories Cc and Cf in a name or path
// as a visible escape (textRules.names).
func escaped(name string) string {
	var b strings.Builder
	for _, r := range name {
		if unicode.IsControl(r) || unicode.Is(unicode.Cf, r) {
			fmt.Fprintf(&b, "\\u{%04X}", r)
			continue
		}
		b.WriteRune(r)
	}
	return b.String()
}
