//go:build unix

package lifecycle

import (
	"io/fs"
	"os"
	"syscall"
)

func ownedByEffectiveUser(info fs.FileInfo) bool {
	stat, ok := info.Sys().(*syscall.Stat_t)
	return ok && int(stat.Uid) == os.Geteuid()
}
