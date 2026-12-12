package session

import (
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"github.com/projectious-work/aibox/internal/terminal/attention"
)

// TTYNotifier writes notifications to client ttys under /dev/ (TW-167). A tty
// that is missing, not a character device or not writable is skipped.
type TTYNotifier struct{}

// Sequence returns the bytes of a notification: an osc-9 message wrapped for
// tmux passthrough, or the BEL character.
func Sequence(n attention.Note) string {
	if n.Protocol == "bell" {
		return "\a"
	}
	return "\x1bPtmux;\x1b\x1b]9;" + n.Text + "\a\x1b\\"
}

// Notify writes one notification.
func (TTYNotifier) Notify(tty string, n attention.Note) {
	resolved, err := filepath.EvalSymlinks(tty)
	if err != nil || !strings.HasPrefix(resolved, "/dev/") {
		return
	}
	fd, err := syscall.Open(resolved, syscall.O_WRONLY|syscall.O_NONBLOCK|syscall.O_NOCTTY|syscall.O_CLOEXEC, 0)
	if err != nil {
		return
	}
	f := os.NewFile(uintptr(fd), resolved)
	defer f.Close()
	if info, err := f.Stat(); err != nil || info.Mode()&os.ModeCharDevice == 0 {
		return
	}
	_, _ = f.WriteString(Sequence(n))
}
