package lifecycle

import (
	"fmt"
	"strings"
	"unicode"
)

// visible shows each character of the categories Cc and Cf in a name or path
// as a visible escape (textRules.names).
func visible(name string) string {
	var b strings.Builder
	for _, r := range name {
		if unicode.IsControl(r) || unicode.Is(unicode.Cf, r) {
			fmt.Fprintf(&b, "\\u{%04X}", r)
			continue
		}
		b.WriteRune(r)
	}
	if b.Len() > 512 {
		return b.String()[:512] + "..."
	}
	return b.String()
}
