package main

import (
	"context"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"
)

// sigState is RV-127: aibox-review ends every child group it started on SIGINT, SIGTERM and SIGHUP (the context of every git
// child is cancelled and gitx.Run sends SIGTERM and then SIGKILL to the group), and exits 128 plus the signal number. A
// foreground child that shares the terminal (the pager, lazygit, gh-dash) is not killed on SIGINT: the terminal interrupts it
// itself and aibox-review waits for it; SIGTERM and SIGHUP are forwarded to it. All methods accept a nil receiver (tests).
type sigState struct {
	mu        sync.Mutex
	ctx       context.Context
	cancel    context.CancelFunc
	got       syscall.Signal
	fg        *os.Process
	fgMixed   bool // the foreground child is lazygit or gh-dash: the signal is passed on once and the child is never killed (RV-127)
	immediate bool
	ch        chan os.Signal
}

// startSignals installs the handlers; the returned state is released with stop.
func startSignals() *sigState {
	ctx, cancel := context.WithCancel(context.Background())
	s := &sigState{ctx: ctx, cancel: cancel, ch: make(chan os.Signal, 8)}
	// a signal that was ignored when the process started (SIGHUP under nohup) stays ignored (RV-127)
	var handled []os.Signal
	for _, sg := range []os.Signal{syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP} {
		if !signal.Ignored(sg) {
			handled = append(handled, sg)
		}
	}
	if len(handled) > 0 {
		signal.Notify(s.ch, handled...)
	}
	go s.loop()
	return s
}

func (s *sigState) stop() {
	if s != nil {
		signal.Stop(s.ch)
	}
}

func (s *sigState) loop() {
	for sig := range s.ch {
		sg, _ := sig.(syscall.Signal)
		s.mu.Lock()
		if s.immediate {
			s.mu.Unlock()
			os.Exit(128 + int(sg)) // nothing runs that needs ending: a prompt waits for the user
		}
		fg, mixed := s.fg, s.fgMixed
		if fg != nil && (sg == syscall.SIGINT || mixed) {
			s.mu.Unlock()
			if mixed && sg != syscall.SIGINT {
				_ = fg.Signal(sg) // once; lazygit and gh-dash decide, are never killed and their exit code is returned
			}
			continue // the terminal interrupts the foreground child; aibox-review waits for it
		}
		if s.got == 0 {
			s.got = sg
		}
		s.mu.Unlock()
		if fg != nil {
			_ = fg.Signal(sg)
			go func() { // a foreground child that ignores the signal does not hold aibox-review for ever
				time.Sleep(2 * time.Second)
				_ = fg.Kill()
			}()
		}
		s.cancel()
	}
}

// context is the parent of every context of a command.
func (s *sigState) context() context.Context {
	if s == nil {
		return context.Background()
	}
	return s.ctx
}

// received is the signal that ended the run, or 0.
func (s *sigState) received() syscall.Signal {
	if s == nil {
		return 0
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.got
}

// setForeground registers the child that shares the terminal; nil unregisters it.
func (s *sigState) setForeground(p *os.Process) {
	if s != nil {
		s.mu.Lock()
		s.fg, s.fgMixed = p, false
		s.mu.Unlock()
	}
}

// setForegroundMixed registers lazygit or gh-dash, which are not under the rule that ends children (RV-127).
func (s *sigState) setForegroundMixed(p *os.Process) {
	if s != nil {
		s.mu.Lock()
		s.fg, s.fgMixed = p, p != nil
		s.mu.Unlock()
	}
}

// setImmediate makes a signal end aibox-review at once (the prompt of gh-dash, where no child runs).
func (s *sigState) setImmediate(v bool) {
	if s != nil {
		s.mu.Lock()
		s.immediate = v
		s.mu.Unlock()
	}
}
