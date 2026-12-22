//go:build sbtest

package main

import "syscall"

var (
	sigstop = syscall.SIGSTOP
	sigcont = syscall.SIGCONT
)
