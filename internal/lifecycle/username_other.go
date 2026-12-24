//go:build !darwin

package lifecycle

import "os"

// EffectiveUserName is the login name of the effective user. The binary is
// built without cgo, so the name comes from the first entry of /etc/passwd
// for the effective user ID; "" where there is none.
func EffectiveUserName() string {
	return userNameFromPasswd("/etc/passwd", os.Geteuid())
}
