//go:build aibox_testseams

package main

import (
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"testing/fstest"

	"github.com/projectious-work/aibox/internal/knowledge"
	"github.com/projectious-work/aibox/internal/mcpserver"
	"github.com/projectious-work/aibox/internal/settings"
)

// applySeams applies the acceptance test seams; they exist only in a build
// with the tag aibox_testseams.
//
//	AIBOX_TEST_KNOWLEDGE_STORE + AIBOX_TEST_PRODUCT_VERSION: the store generated
//	in memory from <dir>/source.json replaces the embedded one;
//	AIBOX_TEST_REGISTRY_COLLISION=tool|resource: two names of one registry collide.
func applySeams(environ []string, deps *mcpserver.Dependencies) error {
	if dir := environValue(environ, "AIBOX_TEST_KNOWLEDGE_STORE"); dir != "" {
		raw, err := os.ReadFile(filepath.Join(dir, "source.json"))
		if err != nil {
			return err
		}
		manifest, err := knowledge.ParseManifest(raw)
		if err != nil {
			return err
		}
		version := environValue(environ, "AIBOX_TEST_PRODUCT_VERSION")
		if version == "" {
			version = knowledge.SourceVersion
		}
		files, err := knowledge.Generate(knowledge.Options{Root: dir, Manifest: manifest, Version: version})
		if err != nil {
			return err
		}
		mem := fstest.MapFS{}
		for name, data := range files {
			mem[name] = &fstest.MapFile{Data: data}
		}
		store, err := knowledge.Load(mem, version)
		if err != nil {
			return err
		}
		deps.Store = store
	}
	mcpserver.TestCollision = environValue(environ, "AIBOX_TEST_REGISTRY_COLLISION")
	return nil
}

// recorder appends one line "<flags>\t<absolute path>" for every file that the
// settings layer opens. The socket recorder (AIBOX_TEST_SOCKET_LOG) is created
// empty: aibox has no network entry point to route through it.
type recorder struct {
	inner settings.FileSystem
	path  string
	mu    sync.Mutex
}

func (r *recorder) ReadFile(path string, limit int64) (string, []byte, error) {
	if abs, err := filepath.Abs(path); err == nil {
		r.mu.Lock()
		if f, err := os.OpenFile(r.path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600); err == nil {
			fmt.Fprintf(f, "O_RDONLY\t%s\n", abs)
			_ = f.Close()
		}
		r.mu.Unlock()
	}
	return r.inner.ReadFile(path, limit)
}

func recordFiles(fs settings.FileSystem, environ []string) settings.FileSystem {
	if sock := environValue(environ, "AIBOX_TEST_SOCKET_LOG"); sock != "" {
		if f, err := os.OpenFile(sock, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600); err == nil {
			_ = f.Close()
		}
	}
	if path := environValue(environ, "AIBOX_TEST_FILE_ACCESS_LOG"); path != "" {
		return &recorder{inner: fs, path: path}
	}
	return fs
}
