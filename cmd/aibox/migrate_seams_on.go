//go:build mgtest

package main

import (
	"context"
	"fmt"
	"os"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/migrate"
)

// migrationSeams reads the test seams of v0-migration@v1 testSeams; they exist only in a build with the tag mgtest.
//
//	AIBOX_TEST_STATE_ROOT       replaces ${XDG_STATE_HOME:-$HOME/.local/state}
//	AIBOX_TEST_CLOCK            RFC 3339 instant for observedAt and the journal times
//	AIBOX_TEST_CRASH_AFTER      the number of durable effects after which the process dies (exit 137)
//	AIBOX_TEST_TORN             1: a torn temporary file or journal line is left at the crash
//	AIBOX_TEST_IO_ERROR         N:ENOSPC|EIO|EACCES, the effect that fails
//	AIBOX_TEST_ENDPOINT         the endpoint identity of the query of MG-082; empty for a failed query
//	AIBOX_TEST_CREATE           rename_noreplace,link: the ways to create a file; empty for none
//	AIBOX_TEST_FREE_BYTES       the free space of the check before the first change
//	AIBOX_TEST_LOCK_HELD        1: a held environment lock
//	AIBOX_TEST_KINDS            comma separated path=symlink|special
//	AIBOX_TEST_OWNERS           comma separated path=uid
//	AIBOX_TEST_SIZES            comma separated path=bytes
//	AIBOX_TEST_UNREADABLE       comma separated paths
func migrationSeams(environ []string, svc *migrate.Service) error {
	get := func(name string) (string, bool) {
		for _, e := range environ {
			if k, v, ok := strings.Cut(e, "="); ok && k == name {
				return v, true
			}
		}
		return "", false
	}
	if v, ok := get("AIBOX_TEST_STATE_ROOT"); ok {
		svc.StateRoot = v
	}
	if v, ok := get("AIBOX_TEST_CLOCK"); ok {
		t, err := time.Parse(time.RFC3339, v)
		if err != nil {
			return fmt.Errorf("AIBOX_TEST_CLOCK: %w", err)
		}
		svc.Clock = func() time.Time { return t }
	}
	crash, hasCrash := get("AIBOX_TEST_CRASH_AFTER")
	torn, _ := get("AIBOX_TEST_TORN")
	ioerr, hasIO := get("AIBOX_TEST_IO_ERROR")
	if hasCrash || hasIO {
		f := migrate.NoFaults
		if hasCrash {
			n, err := strconv.Atoi(crash)
			if err != nil || n < 0 {
				return fmt.Errorf("AIBOX_TEST_CRASH_AFTER: not a number")
			}
			f.CrashAfter, f.Torn = n, torn == "1"
		}
		if hasIO {
			at, name, ok := strings.Cut(ioerr, ":")
			n, err := strconv.Atoi(at)
			errno, known := map[string]syscall.Errno{"ENOSPC": syscall.ENOSPC, "EIO": syscall.EIO, "EACCES": syscall.EACCES}[name]
			if !ok || err != nil || !known || n < 0 {
				return fmt.Errorf("AIBOX_TEST_IO_ERROR: want N:ENOSPC|EIO|EACCES")
			}
			f.IOErrorAt, f.IOErrno = n, errno
		}
		svc.Seams.HasFaults, svc.Seams.Faults = true, f
	}
	if v, ok := get("AIBOX_TEST_ENDPOINT"); ok {
		svc.Endpoint = func(context.Context) (string, error) {
			if v == "" {
				return "", fmt.Errorf("the identity query failed")
			}
			return v, nil
		}
	}
	if v, ok := get("AIBOX_TEST_CREATE"); ok {
		svc.Seams.HasCreateCaps = true
		for _, c := range strings.Split(v, ",") {
			if c != "" {
				svc.Seams.CreateCaps = append(svc.Seams.CreateCaps, c)
			}
		}
	}
	if v, ok := get("AIBOX_TEST_FREE_BYTES"); ok {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil {
			return fmt.Errorf("AIBOX_TEST_FREE_BYTES: not a number")
		}
		svc.Seams.HasFreeBytes, svc.Seams.FreeBytes = true, n
	}
	if v, _ := get("AIBOX_TEST_LOCK_HELD"); v == "1" {
		svc.Seams.LockHeld = true
	}
	facts := migrate.Facts{Kinds: map[string]migrate.Kind{}, Owners: map[string]int{}, Sizes: map[string]int64{}}
	any := false
	pairs := func(name string, set func(k, v string) error) error {
		v, ok := get(name)
		if !ok || v == "" {
			return nil
		}
		any = true
		for _, p := range strings.Split(v, ",") {
			k, val, ok := strings.Cut(p, "=")
			if !ok {
				return fmt.Errorf("%s: want path=value", name)
			}
			if err := set(k, val); err != nil {
				return fmt.Errorf("%s: %w", name, err)
			}
		}
		return nil
	}
	if err := pairs("AIBOX_TEST_KINDS", func(k, v string) error {
		if v != "symlink" && v != "special" {
			return fmt.Errorf("kind %q", v)
		}
		facts.Kinds[k] = migrate.Kind(v)
		return nil
	}); err != nil {
		return err
	}
	if err := pairs("AIBOX_TEST_OWNERS", func(k, v string) error {
		n, err := strconv.Atoi(v)
		facts.Owners[k] = n
		return err
	}); err != nil {
		return err
	}
	if err := pairs("AIBOX_TEST_SIZES", func(k, v string) error {
		n, err := strconv.ParseInt(v, 10, 64)
		facts.Sizes[k] = n
		return err
	}); err != nil {
		return err
	}
	if v, ok := get("AIBOX_TEST_UNREADABLE"); ok && v != "" {
		any = true
		facts.Unreadable = strings.Split(v, ",")
	}
	if any {
		svc.Facts = &facts
	}
	return nil
}

// runCrashable ends the process like a kill where the crash seam stops the use case in the middle of its effects.
func runCrashable(f func() contract.Result) (result contract.Result) {
	defer func() {
		if v := recover(); v != nil {
			if migrate.IsCrashPanic(v) {
				os.Exit(137)
			}
			panic(v)
		}
	}()
	return f()
}
