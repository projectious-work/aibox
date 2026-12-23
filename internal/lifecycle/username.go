package lifecycle

import "strconv"

// userNameByID is the name that lookup gives for a user ID; "" where it gives
// none. It does not name os/user, which the Linux binary does not link.
func userNameByID(uid int, lookup func(string) (string, error)) string {
	name, err := lookup(strconv.Itoa(uid))
	if err != nil {
		return ""
	}
	return name
}
