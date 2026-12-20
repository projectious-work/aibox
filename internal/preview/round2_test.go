package preview

import (
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

// F11: `FF 00` after SOI is not a marker (a stuffed zero) and does not hide the real header: the size is read from the
// SOF that follows, and a decoy that the decoder never reaches decides nothing.
func TestJpegFF00AfterSOIDoesNotHideTheHeader(t *testing.T) {
	sof := func(w, h uint16) []byte {
		return []byte{0xFF, 0xC0, 0, 17, 8, byte(h >> 8), byte(h), byte(w >> 8), byte(w), 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1}
	}
	real := append([]byte{0xFF, 0xD8, 0xFF, 0x00}, sof(30000, 30000)...)
	if px, ok := imagePixels(real, "jpg"); !ok || px != 900000000 {
		t.Fatalf("FF 00 then the real header: %d %v (want 900000000)", px, ok)
	}
	decoy := append(append([]byte{0xFF, 0xD8, 0xFF, 0x00, 0x00, 0x09}, make([]byte, 7)...), sof(30000, 30000)...)
	if px, ok := imagePixels(decoy, "jpg"); ok && px < 900000000 {
		t.Fatalf("a decoy hid the real header: %d", px)
	}
}

// F9: a run of `#` that stands before `[` is a tmux style, which tmux keeps as it is; every other `#` is doubled so
// that `#(cmd)`, `#{...}` and the like stay text. The directory that results is the real one.
func TestEscapeTmuxFormat(t *testing.T) {
	for in, want := range map[string]string{
		"/a/b":             "/a/b",
		"/a/#(touch x)":    "/a/##(touch x)",
		"/a/#{pane_id}":    "/a/##{pane_id}",
		"/a/#[fg=red]x":    "/a/#[fg=red]x",
		"/a/##[x":          "/a/##[x",
		"/a/x#y":           "/a/x##y",
		"/a/#[#(touch x)]": "/a/#[##(touch x)]",
		"/a/##(touch x)":   "/a/####(touch x)",
		"/a/#":             "/a/##",
		"/a/###[x":         "/a/###[x",
	} {
		if got := escapeTmuxFormat(in); got != want {
			t.Errorf("%q: %q, want %q", in, got, want)
		}
	}
}

// F18: the temporary name of a cache entry is its own for every writer: a leftover or hostile entry at the old fixed
// name does not stop the entry from being written.
func TestStoreImageUsesAnExclusiveTemporaryName(t *testing.T) {
	root := t.TempDir()
	_ = os.MkdirAll(filepath.Join(root, "e"), 0o700)
	c := &Cache{Root: root, Available: true}
	key := strings.Repeat("a", 64)
	if err := os.Mkdir(filepath.Join(root, "e", "."+key+".json.tmp"), 0o700); err != nil { // squats the old fixed name
		t.Fatal(err)
	}
	r := &Runner{}
	res := Result{SchemaVersion: "aibox.preview-result/v1", Path: "/x", Output: Output{Kind: "image", Path: "/y"}}
	r.storeImage(c, key, res)
	if _, err := os.Stat(filepath.Join(root, "e", key+".json")); err != nil {
		t.Fatalf("the entry was not stored: %v", err)
	}
	left, _ := filepath.Glob(filepath.Join(root, "e", "*.tmp*"))
	for _, l := range left {
		if fi, _ := os.Lstat(l); fi != nil && !fi.IsDir() {
			t.Fatalf("a temporary file stayed: %s", l)
		}
	}
}

// Eight renders that start together on a cache that does not exist yet all get the cache: a component that another
// process makes between the Lstat and the Mkdir is checked like an existing one, not a failure (found as a flake of M3).
func TestOpenCacheSurvivesConcurrentFirstUse(t *testing.T) {
	for round := 0; round < 150; round++ {
		home := t.TempDir()
		root := filepath.Join(home, ".cache", "aibox", "preview")
		var wg sync.WaitGroup
		bad := make(chan string, 8)
		for i := 0; i < 8; i++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				if c := OpenCache(root, home); !c.Available {
					bad <- c.Reason
				}
			}()
		}
		wg.Wait()
		close(bad)
		for r := range bad {
			t.Fatalf("round %d: the cache was unavailable: %s", round, r)
		}
	}
}
