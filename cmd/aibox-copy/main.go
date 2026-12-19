// Command aibox-copy copies standard input to the clipboard of the machine that holds the terminal: the tmux buffer
// first (tmux load-buffer -w -), otherwise one OSC 52 write to /dev/tty (workspace-preview@v1 PV-092 to PV-094). It
// starts no desktop clipboard program, reads no display variable, never sends the OSC 52 query and opens no network
// connection. It writes nothing to standard output or standard error on success.
package main

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strconv"

	"github.com/projectious-work/aibox/internal/preview"
	"github.com/projectious-work/aibox/internal/previewcopy"
)

// version is the featureVersion of the Feature workspace/preview (PV-012).
const version = "1.0.0"

type realSink struct{ tmux string }

func (s realSink) LoadTmuxBuffer(p []byte) error {
	cmd := exec.Command(s.tmux, "load-buffer", "-w", "-")
	cmd.Stdin = bytes.NewReader(p)
	return cmd.Run()
}

func ttyPath() string {
	if p := preview.Seam("PV_TEST_TTY"); p != "" {
		return p
	}
	return "/dev/tty"
}

func (realSink) WriteTTY(seq []byte) error {
	f, err := os.OpenFile(ttyPath(), os.O_WRONLY, 0)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = f.Write(seq)
	return err
}

func lookTmux() string {
	if root := preview.Seam("PV_TEST_PATH"); root != "" {
		p := root + "/tmux"
		if fi, err := os.Stat(p); err == nil && fi.Mode()&0o111 != 0 {
			return p
		}
		return ""
	}
	p, err := exec.LookPath("tmux")
	if err != nil {
		return ""
	}
	return p
}

func usage() int {
	fmt.Fprintln(os.Stderr, "usage: aibox-copy [--max-bytes N]   (reads standard input; N from 1 to 75000)")
	return 2
}

func main() { os.Exit(run(os.Args[1:], os.Stdin)) }

func run(args []string, stdin io.Reader) int {
	max := previewcopy.MaxBytes
	for i := 0; i < len(args); i++ {
		switch args[i] {
		case "--version":
			fmt.Println("aibox-copy " + version)
			return 0
		case "--max-bytes":
			if i+1 >= len(args) {
				return usage()
			}
			n, err := strconv.Atoi(args[i+1])
			if err != nil || n < 1 || n > previewcopy.MaxBytes {
				return usage()
			}
			max = n
			i++
		default:
			return usage()
		}
	}
	// At most one byte more than the limit is read: an oversized payload is refused without being held.
	payload, err := io.ReadAll(io.LimitReader(stdin, int64(max)+1))
	if err != nil {
		fmt.Fprintln(os.Stderr, "aibox-copy: read failed")
		return 4
	}
	tmux := lookTmux()
	env := previewcopy.Env{Tmux: os.Getenv("TMUX") != "", TmuxBinary: tmux != "", TTY: canOpenTTY()}
	out := previewcopy.Copy(payload, max, env, realSink{tmux: tmux})
	if out.Stderr != nil && out.Exit != 0 {
		fmt.Fprintln(os.Stderr, "aibox-copy: "+*out.Stderr)
	}
	return out.Exit
}

func canOpenTTY() bool {
	f, err := os.OpenFile(ttyPath(), os.O_WRONLY, 0)
	if err != nil {
		return false
	}
	f.Close()
	return true
}
