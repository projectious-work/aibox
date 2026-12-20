//go:build linux

package main

import (
	"syscall"
	"unsafe"
)

// isTerminal uses the TCGETS ioctl without cgo, so that a character device such as /dev/null does not count.
func isTerminal(fd uintptr) bool {
	var termios syscall.Termios
	_, _, errno := syscall.Syscall(syscall.SYS_IOCTL, fd, syscall.TCGETS, uintptr(unsafe.Pointer(&termios)))
	return errno == 0
}
