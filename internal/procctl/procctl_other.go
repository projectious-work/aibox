//go:build !linux

package procctl

import "syscall"

func setSubreaper() bool                  { return false }
func setPdeathsig(a *syscall.SysProcAttr) {}
func ownProcNamespace() bool              { return false }
func startTime(pid int) (uint64, bool)    { return 0, false }
func snapshot() map[int]procInfo          { return nil }
