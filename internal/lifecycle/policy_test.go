package lifecycle

import (
	"os"
	"path/filepath"
	"testing"
)

func TestUserNameFromPasswd(t *testing.T) {
	path := filepath.Join(t.TempDir(), "passwd")
	if err := os.WriteFile(path, []byte("# c\nroot:x:0:0::/root:/bin/sh\nalice:x:1000:1000::/home/alice:/bin/sh\nbob:x:1000:1000::/h:/bin/sh\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if got := userNameFromPasswd(path, 1000); got != "alice" {
		t.Fatalf("%q", got)
	}
	if userNameFromPasswd(path, 7) != "" || userNameFromPasswd(path+"x", 0) != "" {
		t.Fatal("unknown user or file")
	}
}
