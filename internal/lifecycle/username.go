package lifecycle

import (
	"os/user"
	"strconv"
)

// userNameByID is the name that lookup gives for a user ID; "" where it gives
// none.
func userNameByID(uid int, lookup func(string) (*user.User, error)) string {
	account, err := lookup(strconv.Itoa(uid))
	if err != nil || account == nil {
		return ""
	}
	return account.Username
}
