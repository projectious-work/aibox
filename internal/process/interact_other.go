//go:build !linux && !darwin

package process

import (
	"errors"
	"io"
)

// Interact fails closed on platforms without a reviewed implementation.
func Interact(Request, io.Reader, io.Writer, io.Writer) (int, error) {
	return 0, errors.New("interactive children are unsupported on this platform")
}
