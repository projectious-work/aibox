//go:build !linux && !darwin

package process

import "errors"

// ExecutableIdentity is unavailable until this platform has a reviewed port.
type ExecutableIdentity struct {
	Path, Digest string
	Script       *Script
}

// ResolveExecutable fails closed on unsupported platforms.
func ResolveExecutable(string, string, Search) (ExecutableIdentity, error) {
	return ExecutableIdentity{}, errors.New("operator executable resolution is unsupported on this platform")
}

// LinksOf finds no link where ResolveExecutable accepts no executable.
func LinksOf(string) []string { return nil }

// WayOf finds nothing where ResolveExecutable accepts no executable.
func WayOf(string, Search) (files, links []string) { return nil, nil }
