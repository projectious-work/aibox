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

// selfPid names this process as /proc sees it; tests replace it to stand for a /proc of another PID namespace.
var selfPid = func() (int, error) {
	l, err := os.Readlink("/proc/self")
	if err != nil {
		return 0, err
	}
	return strconv.Atoi(l)
}

// ownProcNamespace is true where /proc/self is this process's own id: the ids of /proc are then the ids of this
// namespace. With a private PID namespace and the host's /proc (plain `podman run`) they are not, and a scan
// would compare ids of two namespaces.
func ownProcNamespace() bool {
	p, err := selfPid()
	return err == nil && p == os.Getpid()
}

// parseStat returns the parent id and the start time (fields 4 and 22) of a /proc/<pid>/stat text.
func parseStat(s string) (ppid int, start uint64, ok bool) {
	i := strings.LastIndexByte(s, ')')
	if i < 0 {
		return 0, 0, false
	}
	f := strings.Fields(s[i+1:])
	if len(f) < 20 {
		return 0, 0, false
	}
	pp, err := strconv.Atoi(f[1])
	if err != nil {
		return 0, 0, false
	}
	st, err := strconv.ParseUint(f[19], 10, 64)
	if err != nil {
		return 0, 0, false
	}
	return pp, st, true
}

func startTime(pid int) (uint64, bool) {
	b, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/stat")
	if err != nil {
		return 0, false
	}
	_, st, ok := parseStat(string(b))
	return st, ok
}

// snapshot reads the parent id and start time of every process in /proc.
func snapshot() map[int]procInfo {
	out := map[int]procInfo{}
	ents, err := os.ReadDir("/proc")
	if err != nil {
		return out
	}
	for _, e := range ents {
		pid, err := strconv.Atoi(e.Name())
		if err != nil {
			continue
		}
		b, err := os.ReadFile("/proc/" + e.Name() + "/stat")
		if err != nil {
			continue
		}
		if pp, st, ok := parseStat(string(b)); ok {
			out[pid] = procInfo{pp, st}
		}
	}
	return out
}
