//go:build linux && (amd64 || arm64)

package preview

import (
	"syscall"
	"unsafe"
)

const (
	auditArchX8664   = 0xC000003E
	auditArchAarch64 = 0xC00000B7
	retAllow         = 0x7fff0000
	retEperm         = 0x00050001
	retKill          = 0x80000000
	x32Bit           = 0x40000000
	afUnix           = 1
)

// BPF instruction classes used by the program.
const (
	bpfLD   = 0x00
	bpfW    = 0x00
	bpfABS  = 0x20
	bpfJMP  = 0x05
	bpfJEQ  = 0x10
	bpfJSET = 0x40
	bpfK    = 0x00
	bpfRET  = 0x06
)

type asm struct {
	ins    []syscall.SockFilter
	labels map[string]int
	fixups []struct {
		at     int
		jt, jf string
	}
}

func (a *asm) load(off uint32) {
	a.ins = append(a.ins, syscall.SockFilter{Code: bpfLD | bpfW | bpfABS, K: off})
}
func (a *asm) ret(v uint32) { a.ins = append(a.ins, syscall.SockFilter{Code: bpfRET | bpfK, K: v}) }
func (a *asm) jump(code uint16, k uint32, jt, jf string) {
	a.fixups = append(a.fixups, struct {
		at     int
		jt, jf string
	}{len(a.ins), jt, jf})
	a.ins = append(a.ins, syscall.SockFilter{Code: bpfJMP | code | bpfK, K: k})
}
func (a *asm) label(n string) {
	if a.labels == nil {
		a.labels = map[string]int{}
	}
	a.labels[n] = len(a.ins)
}

func (a *asm) resolve() []syscall.SockFilter {
	for _, f := range a.fixups {
		i := &a.ins[f.at]
		if f.jt != "" {
			i.Jt = uint8(a.labels[f.jt] - f.at - 1)
		}
		if f.jf != "" {
			i.Jf = uint8(a.labels[f.jf] - f.at - 1)
		}
	}
	return a.ins
}

// filterProgram returns the classic BPF program of sandbox.network.filterPolicy: an architecture other than
// x86_64 or aarch64 is killed; on x86_64 every call number with bit 0x40000000 (x32) fails with EPERM; socket
// and socketpair of a domain other than AF_UNIX and io_uring_setup, io_uring_enter and io_uring_register fail
// with EPERM; everything else is allowed.
func filterProgram() []syscall.SockFilter {
	a := &asm{}
	a.load(4)
	a.jump(bpfJEQ, auditArchX8664, "x86", "")
	a.jump(bpfJEQ, auditArchAarch64, "arm", "")
	a.ret(retKill)
	section := func(name string, socket, socketpair uint32, x32 bool) {
		a.label(name)
		a.load(0)
		if x32 {
			a.jump(bpfJSET, x32Bit, "eperm", "")
		}
		a.jump(bpfJEQ, socket, name+"dom", "")
		a.jump(bpfJEQ, socketpair, name+"dom", "")
		a.jump(bpfJEQ, 425, "eperm", "")
		a.jump(bpfJEQ, 426, "eperm", "")
		a.jump(bpfJEQ, 427, "eperm", "")
		a.ret(retAllow)
		a.label(name + "dom")
		a.load(16)
		a.jump(bpfJEQ, afUnix, "allow", "")
		a.ret(retEperm)
	}
	section("x86", 41, 53, true)
	section("arm", 198, 199, false)
	a.label("allow")
	a.ret(retAllow)
	a.label("eperm")
	a.ret(retEperm)
	return a.resolve()
}

// FilterProgram exposes the program for tests.
func FilterProgram() []syscall.SockFilter { return filterProgram() }

// InstallSocketFilter sets no-new-privileges and installs the filter. It fails where the kernel or a profile
// refuses it.
func InstallSocketFilter() error {
	if Seam("PV_TEST_SECCOMP") == "fail" {
		return syscall.EPERM
	}
	if _, _, e := syscall.RawSyscall6(syscall.SYS_PRCTL, 38, 1, 0, 0, 0, 0); e != 0 {
		return e
	}
	prog := filterProgram()
	fp := syscall.SockFprog{Len: uint16(len(prog)), Filter: &prog[0]}
	if _, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, 22, 2, uintptr(unsafe.Pointer(&fp))); e != 0 {
		return e
	}
	return nil
}
