//go:build !linux

package procctl

import "syscall"

func setSubreaper() bool                  { return false }
func setPdeathsig(a *syscall.SysProcAttr) {}
func descendants(root int) []int          { return nil }
