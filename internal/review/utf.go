package review

import "unicode/utf8"

const invalidRune = rune(-1)

// decodeRune is utf8.DecodeRune with the invalid byte reported as invalidRune.
func decodeRune(p []byte) (rune, int) {
	r, size := utf8.DecodeRune(p)
	if r == utf8.RuneError && size <= 1 {
		return invalidRune, 1
	}
	return r, size
}
