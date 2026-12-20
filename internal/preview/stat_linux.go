//go:build linux

package preview

import (
	"os"
	"os/user"
	"strconv"
	"syscall"
)

func blocks(fi os.FileInfo) int64 {
	if st, ok := fi.Sys().(*syscall.Stat_t); ok {
		return st.Blocks * 512
	}
	return fi.Size()
}

func linksOf(fi os.FileInfo) string {
	if st, ok := fi.Sys().(*syscall.Stat_t); ok {
		return strconv.FormatUint(uint64(st.Nlink), 10)
	}
	return "1"
}

func uidName(fi os.FileInfo) string {
	if st, ok := fi.Sys().(*syscall.Stat_t); ok {
		id := strconv.FormatUint(uint64(st.Uid), 10)
		if u, err := user.LookupId(id); err == nil {
			return u.Username
		}
		return id
	}
	return "?"
}

func gidName(fi os.FileInfo) string {
	if st, ok := fi.Sys().(*syscall.Stat_t); ok {
		id := strconv.FormatUint(uint64(st.Gid), 10)
		if g, err := user.LookupGroupId(id); err == nil {
			return g.Name
		}
		return id
	}
	return "?"
}
