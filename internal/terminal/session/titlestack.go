package session

import (
	"io"
	"sync"
)

// The xterm sequences of title.sequences.
const (
	TitlePush  = "\x1b[22;0t"
	TitlePop   = "\x1b[23;0t"
	TitleEmpty = "\x1b]0;\x1b\\"
)

// TitleStack pushes the outer terminal's title on entry and restores it once on
// exit (TW-054). A nil writer (no controlling terminal) makes it a no-op.
type TitleStack struct {
	W    io.Writer
	once sync.Once
}

// Push writes the push sequence.
func (t *TitleStack) Push() {
	if t.W != nil {
		_, _ = io.WriteString(t.W, TitlePush)
	}
}

// Restore writes the empty title and the pop, exactly once however often it is called.
func (t *TitleStack) Restore() {
	t.once.Do(func() {
		if t.W != nil {
			_, _ = io.WriteString(t.W, TitleEmpty+TitlePop)
		}
	})
}

// RestoreTitleOnly is what the q binding runs: the empty title and never a pop.
func RestoreTitleOnly(w io.Writer) {
	if w != nil {
		_, _ = io.WriteString(w, TitleEmpty)
	}
}
