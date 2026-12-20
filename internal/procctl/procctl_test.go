//go:build linux

package procctl

import (
	"bytes"
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

func alive(pid int) bool {
	b, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/stat")
	if err != nil {
		return false
	}
	s := string(b)
	f := strings.Fields(s[strings.LastIndexByte(s, ')')+1:])
	return len(f) > 0 && f[0] != "Z"
}

func descendantScript(t *testing.T, secs int) (script, pidfile string) {
	dir := t.TempDir()
	pidfile = filepath.Join(dir, "pid")
	return "setsid sleep " + strconv.Itoa(secs) + " & echo $! > " + pidfile + "; sleep 0.2; exit 0", pidfile
}

func readPid(t *testing.T, f string) int {
	for i := 0; i < 50; i++ {
		if b, err := os.ReadFile(f); err == nil && len(strings.TrimSpace(string(b))) > 0 {
			n, _ := strconv.Atoi(strings.TrimSpace(string(b)))
			return n
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatal("no pid file")
	return 0
}

// B3: a descendant in a new session that holds the output pipe neither extends the limit nor survives it.
func TestADescendantInANewSessionNeitherExtendsTheLimitNorSurvives(t *testing.T) {
	if !SetSubreaper() {
		t.Skip("no child subreaper on this kernel")
	}
	script, pidfile := descendantScript(t, 30)
	var out bytes.Buffer
	cmd := exec.Command("sh", "-c", script)
	cmd.Stdout = &out
	start := time.Now()
	o := RunLimited(cmd, Limit{Timeout: 10 * time.Second, KillAfter: time.Second, Session: true, Pipes: time.Second})
	took := time.Since(start)
	if o.StartErr != nil || o.TimedOut || o.Err != nil {
		t.Fatalf("outcome %+v", o)
	}
	if took > 5*time.Second {
		t.Fatalf("the limit was extended to %v by a descendant that holds the pipe", took)
	}
	pid := readPid(t, pidfile)
	time.Sleep(100 * time.Millisecond)
	if alive(pid) {
		t.Fatalf("the descendant %d survived", pid)
	}
	if o.Leftover == 0 {
		t.Fatal("the scan found no descendant: the test does not exercise it")
	}
}

// Negative control: without the pipe delay and the scan the same child holds the run for as long as the descendant lives.
func TestNegativeControlPlainWaitHoldsForTheDescendant(t *testing.T) {
	script, pidfile := descendantScript(t, 3)
	var out bytes.Buffer
	cmd := exec.Command("sh", "-c", script)
	cmd.Stdout = &out
	start := time.Now()
	_ = cmd.Run()
	took := time.Since(start)
	if took < 2500*time.Millisecond {
		t.Fatalf("plain Wait returned after %v: the descendant did not hold the pipe, so the test above proves nothing", took)
	}
	_ = syscall.Kill(readPid(t, pidfile), syscall.SIGKILL)
}

// M4: cancelling the context stops the tree.
func TestContextCancelStopsTheTree(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cmd := exec.Command("sh", "-c", "sleep 30 & wait")
	go func() { time.Sleep(200 * time.Millisecond); cancel() }()
	start := time.Now()
	o := RunLimited(cmd, Limit{Timeout: time.Minute, KillAfter: time.Second, Ctx: ctx, Session: true})
	if !o.Interrupted || time.Since(start) > 5*time.Second {
		t.Fatalf("%+v after %v", o, time.Since(start))
	}
}

// The timeout kills the group and reports it.
func TestTimeoutKillsTheGroup(t *testing.T) {
	cmd := exec.Command("sh", "-c", "sleep 30")
	start := time.Now()
	o := RunLimited(cmd, Limit{Timeout: 300 * time.Millisecond, KillAfter: time.Second, Session: true})
	if !o.TimedOut || time.Since(start) > 4*time.Second {
		t.Fatalf("%+v after %v", o, time.Since(start))
	}
}

// Pdeathsig: a child dies with the thread that started it; RunLimited keeps one locked thread for it.
func TestChildGetsPdeathsig(t *testing.T) {
	cmd := exec.Command("true")
	Configure(cmd, Limit{Session: true})
	if cmd.SysProcAttr.Pdeathsig != syscall.SIGKILL || !cmd.SysProcAttr.Setsid || cmd.WaitDelay == 0 {
		t.Fatalf("%+v", cmd.SysProcAttr)
	}
}
