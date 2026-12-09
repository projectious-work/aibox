//go:build !aibox_testseams

package main

import (
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/settings"
)

// The shipped binary has no test seams: these hooks do nothing.
func applySeams(environ []string, deps *mcpserver.Dependencies) error { return nil }

func recordFiles(fs settings.FileSystem, environ []string) settings.FileSystem { return fs }
