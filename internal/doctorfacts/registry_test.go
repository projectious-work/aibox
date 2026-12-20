package doctorfacts

import (
	"context"
	"crypto/x509"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
)

func serve(t *testing.T, handler http.HandlerFunc) (Registry, string) {
	t.Helper()
	server := httptest.NewTLSServer(handler)
	t.Cleanup(server.Close)
	pool := x509.NewCertPool()
	pool.AddCert(server.Certificate())
	u, _ := url.Parse(server.URL)
	return Registry{HostOverride: u.Host, Roots: pool}, u.Host
}

const ref = "ghcr.io/example/feature:1"

var manifest = []byte(`{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json"}`)

func TestRegistryStates(t *testing.T) {
	var sawAuthorization atomic.Bool
	registry, _ := serve(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "" {
			sawAuthorization.Store(true)
		}
		if !strings.HasPrefix(r.URL.Path, "/v2/example/feature/manifests/") {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Docker-Content-Digest", "sha256:"+strings.Repeat("a", 64))
		_, _ = w.Write(manifest)
	})
	ctx := context.Background()
	if got := registry.States(ctx, []string{ref}, map[string]string{ref: "ghcr.io/example/feature@sha256:" + strings.Repeat("a", 64)})[ref]; got != "same" {
		t.Fatalf("same: %s", got)
	}
	if got := registry.States(ctx, []string{ref}, map[string]string{ref: "ghcr.io/example/feature@sha256:" + strings.Repeat("b", 64)})[ref]; got != "changed" {
		t.Fatalf("changed: %s", got)
	}
	if got := registry.States(ctx, []string{"not-a-reference"}, nil)["not-a-reference"]; got != "unreachable" {
		t.Fatalf("malformed: %s", got)
	}
	if sawAuthorization.Load() {
		t.Fatal("the anonymous client sent an Authorization header")
	}
}

func TestRegistryAuthRequiredAndErrors(t *testing.T) {
	for status, want := range map[int]string{401: "auth_required", 403: "auth_required", 404: "unreachable", 500: "unreachable"} {
		registry, _ := serve(t, func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(status) })
		if got := registry.States(context.Background(), []string{ref}, nil)[ref]; got != want {
			t.Errorf("%d: %s, want %s", status, got, want)
		}
	}
}

func TestRegistryBoundsAndRedirects(t *testing.T) {
	registry, _ := serve(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(strings.Repeat("x", manifestBytes+10)))
	})
	if got := registry.States(context.Background(), []string{ref}, nil)[ref]; got != "unreachable" {
		t.Fatalf("a manifest over 64 KiB: %s", got)
	}
	var elsewhere atomic.Bool
	other := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { elsewhere.Store(true) }))
	defer other.Close()
	registry, _ = serve(t, func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL+"/v2/x", http.StatusFound)
	})
	if got := registry.States(context.Background(), []string{ref}, nil)[ref]; got != "unreachable" || elsewhere.Load() {
		t.Fatalf("a redirect to another host was followed: %s", got)
	}
}

func TestRegistryUnknownCertificateAuthorityIsUnreachable(t *testing.T) {
	registry, _ := serve(t, func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write(manifest) })
	registry.Roots = x509.NewCertPool()
	if got := registry.States(context.Background(), []string{ref}, nil)[ref]; got != "unreachable" {
		t.Fatalf("%s", got)
	}
}

func TestRegistryStopsWhenTheContextEnds(t *testing.T) {
	registry, _ := serve(t, func(w http.ResponseWriter, r *http.Request) { t.Error("requested after cancel") })
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if got := registry.States(ctx, []string{ref}, nil)[ref]; got != "unreachable" {
		t.Fatalf("%s", got)
	}
}

func TestSplit(t *testing.T) {
	for in, want := range map[string][3]string{
		"ghcr.io/a/b:1":          {"ghcr.io", "a/b", "1"},
		"ghcr.io/a/b@sha256:abc": {"ghcr.io", "a/b", "sha256:abc"},
	} {
		h, r, x, ok := split(in)
		if !ok || h != want[0] || r != want[1] || x != want[2] {
			t.Errorf("%s: %s %s %s %v", in, h, r, x, ok)
		}
	}
	if _, _, _, ok := split("ghcr.io/a/b"); ok {
		t.Error("a reference without tag or digest")
	}
}
