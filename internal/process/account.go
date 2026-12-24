package process

import (
	"context"
	"errors"
	"io/fs"
	"os"
	"os/exec"
	"slices"
	"strconv"
	"strings"
	"time"
)

// accountBound is how long the name service may take to answer (OPC-089).
const accountBound = 5 * time.Second

// noAccount is what getent exits with where it finds no entry.
const noAccount = 2

// accountSources is what OPC-089 reads on Linux.
type accountSources struct {
	read func(string) ([]byte, error)
	// getent is the exit status of `getent passwd ID`; fs.ErrNotExist where
	// there is no getent.
	getent func(uid uint32) (int, error)
}

var hostAccounts = accountSources{read: os.ReadFile, getent: getentPasswd}

func getentPasswd(uid uint32) (int, error) {
	ctx, cancel := context.WithTimeout(context.Background(), accountBound)
	defer cancel()
	command := exec.CommandContext(ctx, "/usr/bin/getent", "passwd", strconv.FormatUint(uint64(uid), 10))
	command.Env = []string{}
	command.WaitDelay = time.Second
	err := command.Run()
	var exit *exec.ExitError
	switch {
	case ctx.Err() != nil:
		return 0, ctx.Err()
	case err == nil:
		return 0, nil
	case errors.As(err, &exit):
		return exit.ExitCode(), nil
	}
	return 0, err
}

// hasAccount reports whether a user ID may belong to an account: every doubt
// counts as one.
func (s accountSources) hasAccount(uid uint32) bool {
	id := uint64(uid)
	// lines are the fields of each line of a file; false where it exists and
	// cannot be read
	lines := func(path string) ([][]string, bool) {
		data, err := s.read(path)
		if errors.Is(err, fs.ErrNotExist) {
			return nil, true
		}
		var out [][]string
		for _, line := range strings.Split(string(data), "\n") {
			out = append(out, strings.Split(line, ":"))
		}
		return out, err == nil
	}
	number := func(text string) (uint64, bool) {
		n, err := strconv.ParseUint(strings.TrimSpace(text), 10, 32)
		return n, err == nil
	}
	passwd, ok := lines("/etc/passwd")
	if !ok {
		return true
	}
	for _, fields := range passwd {
		if len(fields) > 2 {
			if n, ok := number(fields[2]); ok && n == id {
				return true
			}
		}
	}
	// the numbers of the subordinate users and groups of the accounts
	for _, path := range []string{"/etc/subuid", "/etc/subgid"} {
		ranges, ok := lines(path)
		if !ok {
			return true
		}
		for _, fields := range ranges {
			if len(fields) == 3 {
				start, first := number(fields[1])
				count, second := number(fields[2])
				if first && second && id >= start && id-start < count {
					return true
				}
			}
		}
	}
	overflow := uint64(65534)
	if data, err := s.read("/proc/sys/kernel/overflowuid"); err == nil {
		if n, ok := number(string(data)); ok {
			overflow = n
		}
	}
	if id == overflow {
		return true
	}
	status, err := s.getent(uid)
	switch {
	case errors.Is(err, fs.ErrNotExist):
		return !s.filesOnly()
	case err != nil:
		return true
	}
	return status != noAccount
}

// filesOnly reports whether the name service knows /etc/passwd alone.
func (s accountSources) filesOnly() bool {
	data, err := s.read("/etc/nsswitch.conf")
	if err != nil {
		return errors.Is(err, fs.ErrNotExist)
	}
	found := false
	for _, line := range strings.Split(string(data), "\n") {
		line, _, _ = strings.Cut(line, "#")
		if rest, ok := strings.CutPrefix(strings.TrimSpace(line), "passwd:"); ok {
			if !slices.Equal(strings.Fields(rest), []string{"files"}) {
				return false
			}
			found = true
		}
	}
	return found
}
