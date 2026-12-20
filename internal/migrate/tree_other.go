//go:build !linux

package migrate

import "errors"

var errUnsupported = errors.New("operation not supported by this file system")

// renameNoReplace is not available outside Linux in this build: the hard link of D16 is the way to create a file.
func (t *osTree) renameNoReplace(oldRel, newRel string) error { return errUnsupported }

func probeCreate(dir string) []string { return []string{"link"} }
