//go:build linux

package procctl

import (
	"os"
	"strconv"
	"strings"
	"syscall"
)

const prSetChildSubreaper = 36

func setSubreaper() bool {
	_, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, prSetChildSubreaper, 1, 0)
	return e == 0
}

func setPdeathsig(a *syscall.SysProcAttr) { a.Pdeathsig = syscall.SIGKILL }

// descendants returns every process whose parent chain leads to root, children before their parents' siblings is
// not guaranteed; root is excluded.
func descendants(root int) []int {
	ents, err := os.ReadDir("/proc")
	if err != nil {
		return nil
	}
	ppid := map[int]int{}
	for _, e := range ents {
		pid, err := strconv.Atoi(e.Name())
		if err != nil {
			continue
		}
		b, err := os.ReadFile("/proc/" + e.Name() + "/stat")
		if err != nil {
			continue
		}
		s := string(b)
		i := strings.LastIndexByte(s, ')')
		if i < 0 {
			continue
		}
		f := strings.Fields(s[i+1:])
		if len(f) < 2 {
			continue
		}
		pp, err := strconv.Atoi(f[1])
		if err != nil {
			continue
		}
		ppid[pid] = pp
	}
	var out []int
	for pid := range ppid {
		if pid == root {
			continue
		}
		cur, depth := pid, 0
		for cur > 1 && depth < 64 {
			if cur == root {
				out = append(out, pid)
				break
			}
			cur = ppid[cur]
			depth++
		}
	}
	return out
}
