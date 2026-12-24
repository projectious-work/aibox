package process

import (
	"errors"
	"os/user"
	"strconv"
	"time"
)

// hostHasAccount is OPC-089 on macOS, where the system is asked, which knows
// the accounts of the directory service too. The Linux binary does not import
// os/user.
func hostHasAccount(uid uint32) bool {
	answer := make(chan error, 1)
	go func() {
		_, err := user.LookupId(strconv.FormatUint(uint64(uid), 10))
		answer <- err
	}()
	select {
	case err := <-answer:
		var unknown user.UnknownUserIdError
		return !errors.As(err, &unknown)
	case <-time.After(accountBound):
		return true
	}
}
