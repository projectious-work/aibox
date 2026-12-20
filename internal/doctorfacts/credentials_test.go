package doctorfacts

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/doctor"
)

// DR-S2 (doctor@v3 credentialSources): the path of an `unknown` source is the mount source as written,
// a variable reference not expanded.
func TestUnknownCredentialSourceCarriesTheSourceAsWritten(t *testing.T) {
	definition := []byte(`{"mounts": ["source=${localEnv:AIBOX_DR_UNSET}/.config/example/c,target=/home/dev/.config/example/c,type=bind"]}`)
	got := Credentials(definition, t.TempDir())
	if len(got) != 1 {
		t.Fatalf("got %+v, want one source", got)
	}
	if got[0].State != "unknown" || got[0].Path != "${localEnv:AIBOX_DR_UNSET}/.config/example/c" {
		t.Fatalf("got %+v", got[0])
	}
}

// m17: a source is examined with lstat, stat and access only. A FIFO without a writer would block open(2) for
// reading; a regular file that holds data must not be read either.
func TestCredentialSourcesAreNeverOpened(t *testing.T) {
	dir := t.TempDir()
	fifo := filepath.Join(dir, "fifo")
	if err := syscall.Mkfifo(fifo, 0o600); err != nil {
		t.Fatal(err)
	}
	regular := filepath.Join(dir, "token")
	if err := os.WriteFile(regular, []byte("secret"), 0o600); err != nil {
		t.Fatal(err)
	}
	definition := []byte(`{"mounts": ["source=` + fifo + `,target=/a,type=bind", "source=` + regular + `,target=/b,type=bind", "source=` + dir + `/gone,target=/c,type=bind"]}`)
	done := make(chan []doctor.Credential, 1)
	go func() { done <- Credentials(definition, dir) }()
	select {
	case got := <-done:
		states := map[string]string{}
		for _, c := range got {
			states[filepath.Base(c.Path)] = c.State
		}
		if states["fifo"] != "present" || states["token"] != "present" || states["gone"] != "missing" || len(got) != 3 {
			t.Fatalf("%+v", got)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("the examination of a FIFO blocked: the source was opened")
	}
}

// DR-076: a link whose target does not exist is missing; a source that cannot be read is unreadable (not as root).
func TestCredentialLinkWithoutTargetIsMissing(t *testing.T) {
	dir := t.TempDir()
	link := filepath.Join(dir, "link")
	if err := os.Symlink(filepath.Join(dir, "nowhere"), link); err != nil {
		t.Fatal(err)
	}
	if got := probe(link); got != "missing" {
		t.Fatalf("%s", got)
	}
	if got := probe(""); got != "unknown" {
		t.Fatalf("%s", got)
	}
}

// at most 64 sources are examined, in definition order
func TestAtMost64CredentialSources(t *testing.T) {
	var mounts []string
	for i := 0; i < 70; i++ {
		mounts = append(mounts, fmt.Sprintf(`"source=/nonexistent/%03d,target=/t%d,type=bind"`, i, i))
	}
	got := Credentials([]byte(`{"mounts":[`+strings.Join(mounts, ",")+`]}`), t.TempDir())
	if len(got) != 64 || got[0].Path != "/nonexistent/000" || got[63].Path != "/nonexistent/063" {
		t.Fatalf("%d sources", len(got))
	}
}
