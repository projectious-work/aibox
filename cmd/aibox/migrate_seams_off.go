//go:build !mgtest

package main

import (
	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/migrate"
)

// The shipped binary reads no test seam of the migration (MG-141): the variables are refused as unknown names.
func migrationSeams(environ []string, svc *migrate.Service) error { return nil }

func runCrashable(f func() contract.Result) contract.Result { return f() }
