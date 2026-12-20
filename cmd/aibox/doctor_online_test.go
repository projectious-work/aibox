//go:build drtest

package main

import (
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

// TestDoctorOnlineReachesTheTestRegistry (doctor@v3 testSeams): in a drtest build the registry host and the certificate
// authority are replaced through the composition root; the request is anonymous and reads the manifest of each reference.
func TestDoctorOnlineReachesTheTestRegistry(t *testing.T) {
	var mu sync.Mutex
	var paths []string
	authorized := false
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		paths = append(paths, r.URL.Path)
		if r.Header.Get("Authorization") != "" {
			authorized = true
		}
		w.Header().Set("Docker-Content-Digest", "sha256:0000")
		_, _ = w.Write([]byte(`{}`))
	}))
	defer server.Close()
	ca := filepath.Join(t.TempDir(), "ca.pem")
	if err := os.WriteFile(ca, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw}), 0o600); err != nil {
		t.Fatal(err)
	}
	host := func() string { u, _ := url.Parse(server.URL); return u.Host }()

	h, policy := lifecycleHarness(t)
	copyTree(t, "../../examples/doctor-fault", h.project)
	h.environ = append(h.environ, "AIBOX_TEST_DR_REGISTRY_HOST="+host, "AIBOX_TEST_DR_CA_FILE="+ca)
	t.Setenv("AIBOX_TEST_DR_REGISTRY_HOST", host)
	t.Setenv("AIBOX_TEST_DR_CA_FILE", ca)
	box := &miniBox{}
	h.runLifecycle(box, "doctor", "--context", "operator", "--project", h.project, "--runtime-context", "fake", "--policy", policy,
		"--online", "--format", "json", "--request-id", "oi-online")
	mu.Lock()
	defer mu.Unlock()
	if len(paths) == 0 {
		t.Fatalf("the test registry was never asked: %s", h.stdout.String())
	}
	for _, p := range paths {
		if !strings.HasPrefix(p, "/v2/") || !strings.Contains(p, "/manifests/") {
			t.Errorf("unexpected request %s", p)
		}
	}
	if authorized {
		t.Fatal("the online check sent credentials")
	}
}
