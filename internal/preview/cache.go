package preview

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"syscall"
	"time"
)

// Cache is the preview cache below sandbox.cache.root (PV-056, PV-057).
type Cache struct {
	Root      string
	Available bool
	Reason    string
}

// CacheRoot computes the cache root: ${XDG_CACHE_HOME:-$HOME/.cache}/aibox/preview (PV_TEST_CACHE_ROOT in test builds).
func CacheRoot(getenv func(string) string) string {
	if s := Seam("CACHE_ROOT"); s != "" {
		return s
	}
	base := getenv("XDG_CACHE_HOME")
	if base == "" || !filepath.IsAbs(base) {
		home := getenv("HOME")
		if home == "" {
			return ""
		}
		base = filepath.Join(home, ".cache")
	}
	return filepath.Join(base, "aibox", "preview")
}

// OpenCache checks and creates the cache root and its subdirectories: the root and every parent below the home
// must be owned by the user and not be symbolic links.
func OpenCache(root string, home string) *Cache {
	c := &Cache{Root: root}
	if root == "" || !filepath.IsAbs(root) {
		c.Reason = "no cache root"
		return c
	}
	uid := os.Getuid()
	if home != "" {
		home = filepath.Clean(home) // a HOME that ends in `/` is the same home (m1)
	}
	// Walk the components below the home (or below the root's first existing ancestor).
	start := "/"
	if home != "" && len(root) > len(home) && root[:len(home)] == home && root[len(home)] == '/' {
		start = home
	}
	insideHome := start != "/"
	rel, _ := filepath.Rel(start, root)
	cur := start
	for _, part := range splitPath(rel) {
		cur = filepath.Join(cur, part)
		fi, err := os.Lstat(cur)
		if os.IsNotExist(err) {
			if err := os.Mkdir(cur, 0o700); err != nil && !os.IsExist(err) {
				c.Reason = err.Error()
				return c
			} else if err == nil {
				continue
			}
			// another process made it between the Lstat and the Mkdir: it is checked like any existing component
			fi, err = os.Lstat(cur)
		}
		if err != nil {
			c.Reason = err.Error()
			return c
		}
		if !insideHome {
			// outside the home: a system ancestor owned by root (a real directory or a link such as /tmp) is the
			// administrator's; from the first component of the user on, the rules below apply (m1)
			if st, ok := fi.Sys().(*syscall.Stat_t); ok && st.Uid == 0 && uid != 0 {
				if fi.Mode()&os.ModeSymlink != 0 {
					if t, err := os.Stat(cur); err != nil || !t.IsDir() {
						c.Reason = "a parent is not a directory"
						return c
					}
				}
				continue
			}
		}
		if fi.Mode()&os.ModeSymlink != 0 || !fi.IsDir() {
			c.Reason = "a parent is a symbolic link or not a directory"
			return c
		}
		if st, ok := fi.Sys().(*syscall.Stat_t); ok && int(st.Uid) != uid {
			c.Reason = "a parent is not owned by the user"
			return c
		}
	}
	for _, sub := range []string{"e", "home", "home/.cache", "home/.config", "tmp"} {
		p := filepath.Join(root, sub)
		if err := os.MkdirAll(p, 0o700); err != nil {
			c.Reason = err.Error()
			return c
		}
		_ = os.Chmod(p, 0o700)
	}
	c.Available = true
	return c
}

func splitPath(p string) []string {
	var out []string
	for _, s := range splitSlash(p) {
		if s != "" && s != "." {
			out = append(out, s)
		}
	}
	return out
}

func splitSlash(p string) []string {
	var parts []string
	start := 0
	for i := 0; i <= len(p); i++ {
		if i == len(p) || p[i] == '/' {
			parts = append(parts, p[start:i])
			start = i + 1
		}
	}
	return parts
}

type entry struct {
	path  string
	size  int64
	mtime time.Time
}

func (c *Cache) entries() []entry {
	var out []entry
	des, _ := os.ReadDir(filepath.Join(c.Root, "e"))
	for _, de := range des {
		if fi, err := de.Info(); err == nil && fi.Mode().IsRegular() {
			out = append(out, entry{filepath.Join(c.Root, "e", de.Name()), fi.Size(), fi.ModTime()})
		}
	}
	return out
}

// Prune deletes the least recently modified entries until both bounds hold and removes temporary render
// directories older than one hour (PV-057).
func (c *Cache) Prune(maxBytes int64, maxEntries int, now time.Time) {
	if !c.Available {
		return
	}
	es := c.entries()
	sort.Slice(es, func(i, j int) bool { return es[i].mtime.Before(es[j].mtime) })
	var total int64
	for _, e := range es {
		total += e.size
	}
	for len(es) > 0 && (total > maxBytes || len(es) > maxEntries) {
		_ = os.Remove(es[0].path)
		total -= es[0].size
		es = es[1:]
	}
	tmp := filepath.Join(c.Root, "tmp")
	des, _ := os.ReadDir(tmp)
	for _, de := range des {
		if fi, err := de.Info(); err == nil && now.Sub(fi.ModTime()) > time.Hour {
			_ = os.RemoveAll(filepath.Join(tmp, de.Name()))
		}
	}
}

// Status reports the entries and bytes of the cache.
func (c *Cache) Status() (entries int, bytes int64) {
	for _, e := range c.entries() {
		entries++
		bytes += e.size
	}
	return
}

// Clear deletes everything below the root and nothing else (PV-057).
func (c *Cache) Clear() error {
	if !c.Available {
		return fmt.Errorf("cache_unavailable")
	}
	names, err := os.ReadDir(c.Root)
	if err != nil {
		return err
	}
	for _, n := range names {
		if err := os.RemoveAll(filepath.Join(c.Root, n.Name())); err != nil {
			return err
		}
	}
	return nil
}
