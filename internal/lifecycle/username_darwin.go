//go:build darwin

package lifecycle

import (
	"os"
	"os/user"
)

// EffectiveUserName is the login name of the effective user; "" where there is
// none. macOS keeps the normal accounts in its directory service and not in
// /etc/passwd. The Go library asks libSystem (getpwuid_r) also in a build
// without cgo. The name comes from the effective user ID and never from the
// environment.
func EffectiveUserName() string {
	return userNameByID(os.Geteuid(), func(id string) (string, error) {
		account, err := user.LookupId(id)
		if err != nil {
			return "", err
		}
		return account.Username, nil
	})
}
