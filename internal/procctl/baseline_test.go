//go:build linux

package procctl

import (
	"fmt"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// resetBaseline makes the next RunLimited record the baseline again (the package keeps it per process).
func resetBaseline() {
	mu.Lock()
	baselineSet, baseline = false, nil
	mu.Unlock()
}

func killWait(c *exec.Cmd) {
	if c.Process != nil {
		_ = syscall.Kill(-c.Process.Pid, syscall.SIGKILL)
		_ = c.Process.Kill()
		_, _ = c.Process.Wait()
	}
}

// startShell starts `sh -c script` in its own group, as a shell that is about to `exec` aibox would have left it.
func startShell(t *testing.T, script string) *exec.Cmd {
	c := exec.Command("sh", "-c", script)
	c.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := c.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { killWait(c) })
	return c
}

// F1: a process that existed before the first child, and a descendant of it, are never signalled.
func TestProcessesThatExistedBeforeTheFirstChildSurvive(t *testing.T) {
	if !SetSubreaper() {
		t.Skip("no child subreaper on this kernel")
	}
	resetBaseline()
	dir := t.TempDir()
	pidfile := dir + "/pid"
	pre := startShell(t, "sleep 47 & echo $! > "+pidfile+"; wait")
	sleeper := readPid(t, pidfile)
	t.Cleanup(func() { _ = syscall.Kill(sleeper, syscall.SIGKILL) })
	o := RunLimited(exec.Command("true"), Limit{Timeout: 10 * time.Second, KillAfter: time.Second, Session: true})
	if o.Err != nil || o.StartErr != nil {
		t.Fatalf("%+v", o)
	}
	if !alive(pre.Process.Pid) {
		t.Fatal("the process that existed before the first child was killed")
	}
	if !alive(sleeper) {
		t.Fatal("a descendant of the process that existed before the first child was killed")
	}
	// the control: a process that the run itself caused is stopped (the descendant test above proves the scan runs)
	script, pf := descendantScript(t, 30)
	o = RunLimited(exec.Command("sh", "-c", script), Limit{Timeout: 10 * time.Second, KillAfter: time.Second, Session: true})
	if o.Leftover == 0 {
		t.Fatalf("the scan found nothing to stop: %+v", o)
	}
	time.Sleep(100 * time.Millisecond)
	if alive(readPid(t, pf)) {
		t.Fatal("a descendant that the run caused survived")
	}
}

// F1: a process is identified by its id and start time: the same id with another start time is another process.
func TestAProcessIsIdentifiedByIdAndStartTime(t *testing.T) {
	resetBaseline()
	pre := startShell(t, "sleep 47")
	MarkBaseline()
	st, ok := startTime(pre.Process.Pid)
	if !ok {
		t.Fatal("no start time")
	}
	mu.Lock()
	if !baseline[procID{pre.Process.Pid, st}] {
		mu.Unlock()
		t.Fatal("the pre-existing process was not recorded with its start time")
	}
	delete(baseline, procID{pre.Process.Pid, st})
	baseline[procID{pre.Process.Pid, st + 1}] = true // a record of an earlier process that had this id
	mu.Unlock()
	if n := KillDescendants(os.Getpid(), time.Second); n == 0 {
		t.Fatal("a process whose start time differs from the record was spared")
	}
	time.Sleep(50 * time.Millisecond)
	if alive(pre.Process.Pid) {
		t.Fatal("a process that is not the recorded one survived")
	}
	_, _ = pre.Process.Wait()
}

// F16: where /proc is not the one of the own PID namespace nothing is scanned and nothing is signalled.
func TestNoScanWhereProcIsNotTheOwnNamespace(t *testing.T) {
	if !SetSubreaper() {
		t.Skip("no child subreaper on this kernel")
	}
	resetBaseline()
	old := selfPid
	selfPid = func() (int, error) { return os.Getpid() + 1, nil } // /proc/self names another id: ids of two namespaces
	t.Cleanup(func() { selfPid = old })
	script, pf := descendantScript(t, 30)
	o := RunLimited(exec.Command("sh", "-c", script), Limit{Timeout: 10 * time.Second, KillAfter: time.Second, Session: true})
	pid := readPid(t, pf)
	t.Cleanup(func() { _ = syscall.Kill(pid, syscall.SIGKILL) })
	if o.Leftover != 0 || !alive(pid) {
		t.Fatalf("a scan ran or a process was signalled by id: %+v alive=%v", o, alive(pid))
	}
	if ownProcNamespace() {
		t.Fatal("the probe said own namespace")
	}
}

// F16 with a real private PID namespace that shows the host's /proc: the child runs in `unshare -Urpf`.
func TestRealPrivatePidNamespaceWithHostProc(t *testing.T) {
	if os.Getenv("PROCCTL_NS_HELPER") != "" {
		return
	}
	if err := exec.Command("unshare", "-Urpf", "true").Run(); err != nil {
		t.Skip("no unprivileged PID namespace here: " + err.Error())
	}
	out, err := exec.Command("unshare", "-Urpf", os.Args[0], "-test.run=TestHelperInNamespace", "-test.v").CombinedOutput()
	if err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	s := string(out)
	i := strings.Index(s, "RESULT ")
	if i < 0 {
		t.Fatalf("no result:\n%s", s)
	}
	var own, left, ns int
	var alive bool
	fmt.Sscanf(strings.SplitN(s[i:], "\n", 2)[0], "RESULT own=%d leftover=%d survived=%t pid=%d", &own, &left, &alive, &ns)
	if own != 0 || left != 0 || !alive {
		t.Fatalf("own=%d leftover=%d survived=%v (a scan ran with the host's /proc):\n%s", own, left, alive, s)
	}
	if ns > 0 {
		_ = syscall.Kill(ns, syscall.SIGKILL) // the descendant lives in a namespace that is gone with its init; kept for symmetry
	}
}

// TestHelperInNamespace runs inside the namespace of the test above.
func TestHelperInNamespace(t *testing.T) {
	if os.Getenv("PROCCTL_NS_HELPER") == "" && !strings.Contains(strings.Join(os.Args, " "), "TestHelperInNamespace") {
		t.Skip("helper")
	}
	SetSubreaper()
	resetBaseline()
	pf := t.TempDir() + "/pid"
	o := RunLimited(exec.Command("sh", "-c", "setsid sleep 3 & echo $! > "+pf+"; sleep 0.2"), Limit{Timeout: 10 * time.Second, KillAfter: time.Second, Session: true})
	b, _ := os.ReadFile(pf)
	pid, _ := strconv.Atoi(strings.TrimSpace(string(b)))
	own := 0
	if ownProcNamespace() {
		own = 1
	}
	surv := false
	if pid > 0 {
		surv = syscall.Kill(pid, 0) == nil
	}
	fmt.Printf("RESULT own=%d leftover=%d survived=%t pid=%d\n", own, o.Leftover, surv, 0)
}
