//go:build linux && (amd64 || arm64)

package preview

import (
	"encoding/binary"
	"reflect"
	"testing"
)

// run is a classic-BPF interpreter for the instructions the program uses.
func runBPF(t *testing.T, data []byte) uint32 {
	prog := filterProgram()
	var acc uint32
	for pc := 0; pc < len(prog); pc++ {
		in := prog[pc]
		switch in.Code & 0x07 {
		case 0x00: // LD
			acc = binary.LittleEndian.Uint32(data[in.K:])
		case 0x05: // JMP
			var cond bool
			switch in.Code & 0xf0 {
			case 0x10:
				cond = acc == in.K
			case 0x40:
				cond = acc&in.K != 0
			default:
				t.Fatalf("op %x", in.Code)
			}
			if cond {
				pc += int(in.Jt)
			} else {
				pc += int(in.Jf)
			}
		case 0x06:
			return in.K
		}
	}
	t.Fatal("no return")
	return 0
}

func TestFilterProgramEqualsTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID, Arch, Nr string
			Domain       *string
			X32          bool
		} `json:"cases"`
	}
	readJSON(t, "fixtures/sandbox/filter-cases.json", &in)
	var golden map[string]string
	readJSON(t, "fixtures/sandbox/filter-cases.golden.json", &golden)
	arch := map[string]uint32{"x86_64": auditArchX8664, "aarch64": auditArchAarch64, "i386": 0x40000003, "arm": 0x40000028}
	nrs := map[string]map[string]uint32{
		"x86_64":  {"socket": 41, "socketpair": 53, "openat": 257, "execve": 59, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427},
		"aarch64": {"socket": 198, "socketpair": 199, "openat": 56, "execve": 221, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427},
		"i386":    {"socket": 359, "openat": 295},
		"arm":     {"openat": 322},
	}
	for _, c := range in.Cases {
		d := make([]byte, 64)
		nr := nrs[c.Arch][c.Nr]
		if c.X32 {
			nr |= x32Bit
		}
		binary.LittleEndian.PutUint32(d[0:], nr)
		binary.LittleEndian.PutUint32(d[4:], arch[c.Arch])
		if c.Domain != nil && *c.Domain == "AF_UNIX" {
			binary.LittleEndian.PutUint64(d[16:], 1)
		} else if c.Domain != nil {
			binary.LittleEndian.PutUint64(d[16:], 2)
		}
		ret := runBPF(t, d)
		want := map[string]uint32{"ALLOW": retAllow, "EPERM": retEperm, "KILL": retKill}[golden[c.ID]]
		if ret != want {
			t.Errorf("%s: %#x want %s", c.ID, ret, golden[c.ID])
		}
	}
	if reflect.DeepEqual(filterProgram(), nil) {
		t.Fatal("empty")
	}
}
