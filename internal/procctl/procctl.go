// Package procctl bounds the child processes of the executables of workspace/preview (PV-234, sandbox.processes):
// a limit ends the run at the limit although a descendant holds the output pipe, an orphaned descendant is
// reparented to the executable (child subreaper) and killed by a scan limited to its own descendants, and a child
// dies with its parent (Pdeathsig). Nothing here signals a process by name.
package procctl

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"runtime"
	"sync"
	"syscall"
	"time"
)

// Limit says how long a child may run and how it is stopped.
type Limit struct {
	Timeout   time.Duration // 0: none
	KillAfter time.Duration // SIGKILL this long after SIGTERM
	Ctx       context.Context
	// Session starts the child in a session of its own (renderers); otherwise in a process group of its own.
	Session bool
	// Pipes is how long Wait lets a descendant hold an output pipe after the child ended (cmd.WaitDelay).
	Pipes time.Duration
	// OnStart is called with the pid of the child right after it started (before any output is read).
	OnStart func(pid int)
}

// Outcome of RunLimited.
type Outcome struct {
	TimedOut    bool
	Interrupted bool  // the context ended
	Err         error // the result of Wait (an *exec.ExitError for a non-zero exit)
	StartErr    error
	Leftover    int // descendants that the final scan had to kill
}

// SetSubreaper makes this process the parent of every orphaned descendant (Linux). It reports whether it worked.
func SetSubreaper() bool { return setSubreaper() }

// Configure sets the process attributes of cmd that RunLimited relies on.
func Configure(cmd *exec.Cmd, lim Limit) {
	attr := &syscall.SysProcAttr{}
	if lim.Session {
		attr.Setsid = true
	} else {
		attr.Setpgid = true
	}
	setPdeathsig(attr)
	cmd.SysProcAttr = attr
	if lim.Pipes <= 0 {
		lim.Pipes = time.Second
	}
	cmd.WaitDelay = lim.Pipes
}

// RunLimited starts cmd and waits for it within lim. The whole call runs on one locked OS thread, because Pdeathsig
// names the thread that started the child. After the child has ended, every descendant of this process is killed
// and reaped (KillDescendants), so a descendant that left the group cannot outlive the step.
func RunLimited(cmd *exec.Cmd, lim Limit) Outcome {
	out := make(chan Outcome, 1)
	go func() {
		runtime.LockOSThread() // never unlocked: the thread ends with the goroutine
		out <- runLocked(cmd, lim)
	}()
	return <-out
}

func runLocked(cmd *exec.Cmd, lim Limit) Outcome {
	MarkBaseline() // before the first child: what exists now is not ours to stop
	Configure(cmd, lim)
	var o Outcome
	if err := cmd.Start(); err != nil {
		o.StartErr = err
		return o
	}
	pgid := cmd.Process.Pid
	if lim.OnStart != nil {
		lim.OnStart(pgid)
	}
	kill := func(sig syscall.Signal) { _ = syscall.Kill(-pgid, sig) }
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	var timer <-chan time.Time
	if lim.Timeout > 0 {
		t := time.NewTimer(lim.Timeout)
		defer t.Stop()
		timer = t.C
	}
	var ctxDone <-chan struct{}
	if lim.Ctx != nil {
		ctxDone = lim.Ctx.Done()
	}
	wait := func() error {
		select {
		case err := <-done:
			return err
		case <-time.After(lim.KillAfter):
			kill(syscall.SIGKILL)
			return <-done
		}
	}
	select {
	case o.Err = <-done:
	case <-timer:
		o.TimedOut = true
		kill(syscall.SIGTERM)
		o.Err = wait()
	case <-ctxDone:
		o.Interrupted = true
		kill(syscall.SIGTERM)
		o.Err = wait()
	}
	kill(syscall.SIGKILL)
	if errors.Is(o.Err, exec.ErrWaitDelay) {
		o.Err = nil // the child's own status stays in ProcessState; a held pipe is not a failure of the child
		if cmd.ProcessState != nil && !cmd.ProcessState.Success() {
			o.Err = &exec.ExitError{ProcessState: cmd.ProcessState}
		}
	}
	o.Leftover = KillDescendants(os.Getpid(), time.Second)
	return o
}

// MarkBaseline records the processes that already exist below this process (children that a shell left behind
// before it `exec`ed the command), each with its start time. KillDescendants never signals them nor anything
// below them (F1). The first call wins; RunLimited makes it before it starts the first child.
func MarkBaseline() {
	mu.Lock()
	defer mu.Unlock()
	if baselineSet {
		return
	}
	baselineSet = true
	baseline = map[procID]bool{}
	if !ownProcNamespace() {
		return
	}
	snap := snapshot()
	me := os.Getpid()
	for pid, p := range snap {
		if below(snap, pid, me) {
			baseline[procID{pid, p.start}] = true
		}
	}
}

var (
	mu          sync.Mutex
	baselineSet bool
	baseline    map[procID]bool
)

type procID struct {
	pid   int
	start uint64 // field 22 of /proc/<pid>/stat: the time the process started, in clock ticks since boot
}

type procInfo struct {
	ppid  int
	start uint64
}

// below reports whether the parent chain of pid leads to root (root excluded).
func below(snap map[int]procInfo, pid, root int) bool {
	cur, depth := pid, 0
	for cur > 1 && depth < 64 {
		if cur == root && cur != pid {
			return true
		}
		p, ok := snap[cur]
		if !ok {
			return false
		}
		cur = p.ppid
		depth++
	}
	return false
}

// protected reports whether pid is a baseline process or has one among its ancestors (by id and start time, so a
// reused id is not mistaken for the recorded process).
func protected(snap map[int]procInfo, pid int) bool {
	cur, depth := pid, 0
	for cur > 1 && depth < 64 {
		p, ok := snap[cur]
		if !ok {
			return false
		}
		if baseline[procID{cur, p.start}] {
			return true
		}
		cur = p.ppid
		depth++
	}
	return false
}

// KillDescendants kills and reaps every descendant of root (root itself is never signalled) that was not there
// before MarkBaseline and is not below a process that was, and returns how many it found. It repeats until none is
// left or grace has passed; a process is found by the parent chain in /proc and never by name; processes of another
// user cannot be signalled and are skipped by the kernel. Where /proc is not the one of the own PID namespace it
// scans nothing (F16): only the process group and the wait of the subreaper stop the tree then.
func KillDescendants(root int, grace time.Duration) int {
	MarkBaseline()
	total := 0
	deadline := time.Now().Add(grace)
	for {
		ds := victims(root)
		if len(ds) == 0 {
			return total
		}
		for _, p := range ds {
			if killIfSame(p) {
				total++
			}
		}
		for _, p := range ds {
			reap(p.pid)
		}
		if time.Now().After(deadline) {
			return total
		}
		time.Sleep(5 * time.Millisecond)
	}
}

// victims lists the descendants of root that may be signalled.
func victims(root int) []procID {
	if !ownProcNamespace() {
		return nil
	}
	snap := snapshot()
	mu.Lock()
	defer mu.Unlock()
	var out []procID
	for pid, p := range snap {
		if pid == root || !below(snap, pid, root) || protected(snap, pid) {
			continue
		}
		out = append(out, procID{pid, p.start})
	}
	return out
}

// killIfSame signals the process only if it is still the one that was seen (same start time).
func killIfSame(p procID) bool {
	if st, ok := startTime(p.pid); !ok || st != p.start {
		return false
	}
	return syscall.Kill(p.pid, syscall.SIGKILL) == nil
}

func reap(pid int) {
	var ws syscall.WaitStatus
	for i := 0; i < 100; i++ {
		w, err := syscall.Wait4(pid, &ws, syscall.WNOHANG, nil)
		if err != nil || w == pid {
			return
		}
		time.Sleep(2 * time.Millisecond)
	}
}
