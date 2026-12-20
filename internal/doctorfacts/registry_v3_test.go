package doctorfacts

import (
	"bufio"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// recorder keeps every request of a fake registry with its headers.
type recorder struct {
	mu       sync.Mutex
	requests []seen
}

type seen struct{ method, uri, authorization, referer string }

func (r *recorder) add(req *http.Request) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.requests = append(r.requests, seen{req.Method, req.URL.RequestURI(), req.Header.Get("Authorization"), req.Header.Get("Referer")})
}

func (r *recorder) all() []seen {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]seen(nil), r.requests...)
}

func (r *recorder) count(prefix string) int {
	n := 0
	for _, q := range r.all() {
		if strings.HasPrefix(q.uri, prefix) {
			n++
		}
	}
	return n
}

func digestOf(body []byte) string {
	sum := sha256.Sum256(body)
	return "sha256:" + hex.EncodeToString(sum[:])
}

func lockFor(ref string, body []byte) map[string]string {
	return map[string]string{ref: ref + "@" + digestOf(body)}
}

// fake serves handler over TLS and records everything it sees.
func fake(t *testing.T, handler func(w http.ResponseWriter, r *http.Request, host string)) (Registry, *recorder) {
	t.Helper()
	rec := &recorder{}
	var host string
	server := httptest.NewUnstartedServer(nil)
	server.Config.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { rec.add(r); handler(w, r, host) })
	server.StartTLS()
	t.Cleanup(server.Close)
	pool := x509.NewCertPool()
	pool.AddCert(server.Certificate())
	u, _ := url.Parse(server.URL)
	host = u.Host
	return Registry{HostOverride: host, Roots: pool}, rec
}

func serveManifest(w http.ResponseWriter) { _, _ = w.Write(manifest) }

func state(t *testing.T, r Registry, reference string, locked map[string]string) string {
	t.Helper()
	return r.States(context.Background(), []string{reference}, locked)[reference]
}

// F9: a redirect to the same host with userinfo is refused; Go would add a Basic Authorization header.
func TestRedirectWithUserinfoIsRefused(t *testing.T) {
	registry, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		if strings.HasPrefix(r.URL.Path, "/v2/example/feature/manifests/") {
			http.Redirect(w, r, "https://user:secret@"+host+"/elsewhere", http.StatusFound)
			return
		}
		serveManifest(w)
	})
	if got := state(t, registry, ref, nil); got != "unreachable" {
		t.Fatalf("%s", got)
	}
	for _, q := range rec.all() {
		if q.authorization != "" || q.referer != "" {
			t.Fatalf("a header was sent: %+v", q)
		}
	}
	if rec.count("/elsewhere") != 0 {
		t.Fatal("the redirect with userinfo was followed")
	}
}

// m26: a redirect to http is never followed (the plain server would see it).
func TestRedirectToHTTPIsRefused(t *testing.T) {
	var plain int
	var mu sync.Mutex
	insecure := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { mu.Lock(); plain++; mu.Unlock(); serveManifest(w) }))
	defer insecure.Close()
	registry, _ := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		http.Redirect(w, r, insecure.URL+"/v2/x", http.StatusFound)
	})
	if got := state(t, registry, ref, nil); got != "unreachable" {
		t.Fatalf("%s", got)
	}
	mu.Lock()
	defer mu.Unlock()
	if plain != 0 {
		t.Fatal("the redirect to http was followed")
	}
}

// m26 (the scheme alone): the redirect names the same host and port with the scheme http. One port serves both, so only the
// scheme check refuses it; a client that followed it would reach the plain handler.
func TestRedirectToHTTPOnTheSameHostIsRefused(t *testing.T) {
	var plain atomic.Int32
	plainServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { plain.Add(1); serveManifest(w) }))
	defer plainServer.Close()
	var front string
	secure := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "http://"+front+"/v2/x", http.StatusFound)
	}))
	secure.StartTLS()
	defer secure.Close()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	front = ln.Addr().String()
	go func() {
		for {
			conn, err := ln.Accept()
			if err != nil {
				return
			}
			go func() {
				defer conn.Close()
				reader := bufio.NewReader(conn)
				first, err := reader.Peek(1)
				if err != nil {
					return
				}
				backend := strings.TrimPrefix(plainServer.URL, "http://")
				if first[0] == 0x16 { // a TLS handshake
					backend = strings.TrimPrefix(secure.URL, "https://")
				}
				out, err := net.Dial("tcp", backend)
				if err != nil {
					return
				}
				defer out.Close()
				go func() { _, _ = io.Copy(out, reader) }()
				_, _ = io.Copy(conn, out)
			}()
		}
	}()
	pool := x509.NewCertPool()
	pool.AddCert(secure.Certificate())
	registry := Registry{HostOverride: front, Roots: pool}
	if got := state(t, registry, ref, nil); got != "unreachable" {
		t.Fatalf("%s", got)
	}
	if plain.Load() != 0 {
		t.Fatal("the redirect to http on the same host was followed")
	}
}

// m21: at most two redirects are followed.
func TestRedirectsAreBoundedAtTwo(t *testing.T) {
	for hops, want := range map[int]string{2: "same", 3: "unreachable", 10: "unreachable"} {
		registry, _ := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
			var n int
			if _, err := fmt.Sscanf(r.URL.Path, "/hop/%d", &n); err != nil {
				http.Redirect(w, r, "/hop/1", http.StatusFound)
				return
			}
			if n >= hops {
				w.Header().Set("Docker-Content-Digest", digestOf(manifest))
				serveManifest(w)
				return
			}
			http.Redirect(w, r, fmt.Sprintf("/hop/%d", n+1), http.StatusFound)
		})
		if got := state(t, registry, ref, lockFor(ref, manifest)); got != want {
			t.Errorf("%d hops: %s, want %s", hops, got, want)
		}
	}
}

// F9: no Referer and no Authorization over a redirect of the same host.
func TestNoRefererOverARedirect(t *testing.T) {
	registry, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		if r.URL.Path != "/final" {
			http.Redirect(w, r, "/final", http.StatusFound)
			return
		}
		serveManifest(w)
	})
	if got := state(t, registry, ref, nil); got != "changed" {
		t.Fatalf("%s", got)
	}
	for _, q := range rec.all() {
		if q.referer != "" || q.authorization != "" {
			t.Fatalf("%+v", q)
		}
	}
}

// m23: the manifest limit is 64 KiB: the last byte of the limit is read, one more is refused.
func TestManifestBoundIs64KiB(t *testing.T) {
	pad := func(n int) []byte {
		body := []byte(`{"schemaVersion":2,"x":"`)
		tail := []byte(`"}`)
		return append(append(body, []byte(strings.Repeat("a", n-len(body)-len(tail)))...), tail...)
	}
	for size, want := range map[int]string{manifestBytes: "same", manifestBytes + 1: "unreachable", 1 << 20: "unreachable"} {
		body := pad(size)
		registry, _ := fake(t, func(w http.ResponseWriter, r *http.Request, host string) { _, _ = w.Write(body) })
		if got := state(t, registry, ref, lockFor(ref, body)); got != want {
			t.Errorf("%d bytes: %s, want %s", size, got, want)
		}
	}
}

// m24: TLS 1.2 or later; a server that offers 1.1 at most is unreachable.
func TestTLSBefore12IsRefused(t *testing.T) {
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { serveManifest(w) }))
	server.TLS = &tls.Config{MinVersion: tls.VersionTLS10, MaxVersion: tls.VersionTLS11}
	server.StartTLS()
	defer server.Close()
	pool := x509.NewCertPool()
	pool.AddCert(server.Certificate())
	u, _ := url.Parse(server.URL)
	if got := state(t, Registry{HostOverride: u.Host, Roots: pool}, ref, nil); got != "unreachable" {
		t.Fatalf("%s", got)
	}
}

// m25: HTTPS_PROXY is honoured: the request goes through the proxy that the environment names.
func TestHTTPSProxyIsHonoured(t *testing.T) {
	registry, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		w.Header().Set("Docker-Content-Digest", digestOf(manifest))
		serveManifest(w)
	})
	target := registry.HostOverride
	var connects []string
	var mu sync.Mutex
	proxy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		connects = append(connects, r.Method+" "+r.Host)
		mu.Unlock()
		upstream, err := net.Dial("tcp", target)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadGateway)
			return
		}
		client, _, _ := w.(http.Hijacker).Hijack()
		_, _ = client.Write([]byte("HTTP/1.1 200 Connection Established\r\n\r\n"))
		go func() { _, _ = io.Copy(upstream, client); upstream.Close() }()
		go func() { _, _ = io.Copy(client, upstream); client.Close() }()
	}))
	defer proxy.Close()
	_, port, _ := net.SplitHostPort(target)
	registry.HostOverride = "example.com:" + port // the certificate of the test server names example.com
	t.Setenv("HTTPS_PROXY", proxy.URL)
	t.Setenv("https_proxy", proxy.URL)
	t.Setenv("NO_PROXY", "")
	t.Setenv("no_proxy", "")
	if got := state(t, registry, ref, lockFor(ref, manifest)); got != "same" {
		t.Fatalf("%s", got)
	}
	mu.Lock()
	defer mu.Unlock()
	if len(connects) != 1 || connects[0] != "CONNECT example.com:"+port {
		t.Fatalf("%q", connects)
	}
	if len(rec.all()) != 1 {
		t.Fatal("the server saw no request")
	}
}

// F9: a 200 whose digest header is malformed, or whose body is not a manifest, is unreachable, not a changed digest.
func TestMalformedAnswersAreUnreachable(t *testing.T) {
	for name, handler := range map[string]http.HandlerFunc{
		"html": func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write([]byte("<html>login</html>")) },
		"garbage digest": func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Docker-Content-Digest", "nonsense")
			serveManifest(w)
		},
		"short digest": func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Docker-Content-Digest", "sha256:abc")
			serveManifest(w)
		},
		"not schema 2": func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write([]byte(`{"schemaVersion":1}`)) },
		"an array":     func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write([]byte(`[]`)) },
	} {
		registry, _ := fake(t, func(w http.ResponseWriter, r *http.Request, host string) { handler(w, r) })
		if got := state(t, registry, ref, nil); got != "unreachable" {
			t.Errorf("%s: %s", name, got)
		}
	}
}

// the Docker-Content-Digest header is the digest, and no request carries a credential
func TestNoCredentialIsEverSent(t *testing.T) {
	registry, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		w.Header().Set("Docker-Content-Digest", digestOf(manifest))
		serveManifest(w)
	})
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("DOCKER_CONFIG", home)
	if got := state(t, registry, ref, lockFor(ref, manifest)); got != "same" {
		t.Fatalf("%s", got)
	}
	for _, q := range rec.all() {
		if q.authorization != "" || q.referer != "" {
			t.Fatalf("%+v", q)
		}
	}
}

// ---- the anonymous token flow (doctor@v3 readOnly.probes.online.tokenFlow)

// ghcr imitates a registry with a token endpoint: the manifest of each repository wants the token that the
// endpoint gave for that repository only.
type ghcr struct {
	mu      sync.Mutex
	tokens  map[string]string // repository -> token
	issued  []string          // the scopes asked for
	tokenFn func(w http.ResponseWriter, r *http.Request, repository string)
	realm   func(host string) string
}

func (g *ghcr) handler(rec *recorder, bodies map[string][]byte) func(http.ResponseWriter, *http.Request, string) {
	return func(w http.ResponseWriter, r *http.Request, host string) {
		switch {
		case r.URL.Path == "/token":
			scope := r.URL.Query().Get("scope")
			g.mu.Lock()
			g.issued = append(g.issued, scope)
			g.mu.Unlock()
			repository := strings.TrimSuffix(strings.TrimPrefix(scope, "repository:"), ":pull")
			if g.tokenFn != nil {
				g.tokenFn(w, r, repository)
				return
			}
			_, _ = fmt.Fprintf(w, `{"token":%q}`, g.tokens[repository])
		case strings.HasPrefix(r.URL.Path, "/v2/"):
			repository := strings.TrimSuffix(strings.TrimPrefix(r.URL.Path, "/v2/"), "/manifests/1")
			if r.Header.Get("Authorization") != "Bearer "+g.tokens[repository] {
				realm := "https://" + host + "/token"
				if g.realm != nil {
					realm = g.realm(host)
				}
				w.Header().Set("WWW-Authenticate", fmt.Sprintf(`Bearer realm=%q,service="ghcr.io",scope="repository:%s:pull"`, realm, repository))
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			w.Header().Set("Docker-Content-Digest", digestOf(bodies[repository]))
			_, _ = w.Write(bodies[repository])
		}
	}
}

func bodyFor(name string) []byte {
	return []byte(fmt.Sprintf(`{"schemaVersion":2,"annotations":{"name":%q}}`, name))
}

// F10: a ghcr-like flow: one anonymous token request, scope pull of the repository, one retry with the token.
func TestAnonymousTokenFlow(t *testing.T) {
	g := &ghcr{tokens: map[string]string{"example/feature": "tok-secret-1"}}
	bodies := map[string][]byte{"example/feature": bodyFor("a")}
	registry, rec := fake(t, nil)
	registry, rec = rewire(t, g.handler(nil, bodies))
	if got := state(t, registry, ref, lockFor(ref, bodies["example/feature"])); got != "same" {
		t.Fatalf("%s", got)
	}
	if got := state(t, registry, ref, lockFor(ref, bodyFor("other"))); got != "changed" {
		t.Fatalf("%s", got)
	}
	_ = rec
	all := rec.all()
	var tokenRequests []seen
	for _, q := range all {
		if strings.HasPrefix(q.uri, "/token") {
			tokenRequests = append(tokenRequests, q)
			if q.authorization != "" {
				t.Fatalf("the token request carried a credential: %+v", q)
			}
		}
	}
	if len(tokenRequests) != 2 { // one for each of the two runs, never two for one reference
		t.Fatalf("%d token requests", len(tokenRequests))
	}
	if !strings.Contains(tokenRequests[0].uri, "scope=repository%3Aexample%2Ffeature%3Apull") || !strings.Contains(tokenRequests[0].uri, "service=ghcr.io") {
		t.Fatalf("%s", tokenRequests[0].uri)
	}
	bearer := 0
	for _, q := range all {
		if q.authorization != "" {
			if q.authorization != "Bearer tok-secret-1" || !strings.HasPrefix(q.uri, "/v2/") {
				t.Fatalf("%+v", q)
			}
			bearer++
		}
	}
	if bearer != 2 {
		t.Fatalf("%d retries", bearer)
	}
}

// rewire starts a fake whose handler is built by the caller.
func rewire(t *testing.T, handler func(http.ResponseWriter, *http.Request, string)) (Registry, *recorder) {
	return fake(t, handler)
}

// The new offline case: two public references of one registry, each with its own token.
func TestTwoReferencesOfOneRegistryHaveOneTokenEach(t *testing.T) {
	refA, refB := "ghcr.io/example/feature:1", "ghcr.io/example/other:1"
	g := &ghcr{tokens: map[string]string{"example/feature": "token-for-a", "example/other": "token-for-b"}}
	bodies := map[string][]byte{"example/feature": bodyFor("a"), "example/other": bodyFor("b")}
	registry, rec := rewire(t, g.handler(nil, bodies))
	lock := map[string]string{refA: refA + "@" + digestOf(bodies["example/feature"]), refB: refB + "@" + digestOf(bodyFor("changed"))}
	got := registry.States(context.Background(), []string{refA, refB}, lock)
	if got[refA] != "same" || got[refB] != "changed" {
		t.Fatalf("%v", got)
	}
	g.mu.Lock()
	issued := append([]string(nil), g.issued...)
	g.mu.Unlock()
	if len(issued) != 2 || issued[0] != "repository:example/feature:pull" || issued[1] != "repository:example/other:pull" {
		t.Fatalf("scopes %q", issued)
	}
	for _, q := range rec.all() {
		switch {
		case strings.HasPrefix(q.uri, "/v2/example/feature/") && q.authorization != "" && q.authorization != "Bearer token-for-a":
			t.Fatalf("the token of another reference was sent: %+v", q)
		case strings.HasPrefix(q.uri, "/v2/example/other/") && q.authorization != "" && q.authorization != "Bearer token-for-b":
			t.Fatalf("the token of another reference was sent: %+v", q)
		}
	}
}

func TestTokenFlowRefusals(t *testing.T) {
	foreignHits := 0
	var mu sync.Mutex
	foreign := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		foreignHits++
		mu.Unlock()
		_, _ = w.Write([]byte(`{"token":"x"}`))
	}))
	defer foreign.Close()
	cases := map[string]struct {
		realm   func(host string) string
		tokenFn func(w http.ResponseWriter, r *http.Request, repository string)
		want    string
	}{
		"realm on another host": {realm: func(string) string { return foreign.URL + "/token" }, want: "auth_required"},
		"realm over http":       {realm: func(host string) string { return "http://" + host + "/token" }, want: "auth_required"},
		"realm with userinfo":   {realm: func(host string) string { return "https://u:p@" + host + "/token" }, want: "auth_required"},
		"realm with a fragment": {realm: func(host string) string { return "https://" + host + "/token#x" }, want: "auth_required"},
		"realm that redirects": {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) {
			http.Redirect(w, r, "/token2", http.StatusFound)
		}, want: "auth_required"},
		"token request refused": {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) { w.WriteHeader(http.StatusUnauthorized) }, want: "auth_required"},
		"huge answer": {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) {
			_, _ = w.Write([]byte(`{"token":"` + strings.Repeat("a", tokenBytes) + `"}`))
		}, want: "unreachable"},
		"token member too long": {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) {
			_, _ = fmt.Fprintf(w, `{"token":%q}`, strings.Repeat("a", tokenMember+1))
		}, want: "unreachable"},
		"not an object":           {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) { _, _ = w.Write([]byte(`["x"]`)) }, want: "unreachable"},
		"no token member":         {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) { _, _ = w.Write([]byte(`{"expires_in":1}`)) }, want: "unreachable"},
		"token of the wrong type": {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) { _, _ = w.Write([]byte(`{"token":1}`)) }, want: "unreachable"},
		"endless answer": {tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) {
			w.Header().Set("Content-Type", "application/json")
			for i := 0; i < 1<<12; i++ {
				if _, err := w.Write([]byte(strings.Repeat("a", 1024))); err != nil {
					return
				}
			}
		}, want: "unreachable"},
	}
	for name, c := range cases {
		g := &ghcr{tokens: map[string]string{"example/feature": "tok"}, realm: c.realm, tokenFn: c.tokenFn}
		registry, rec := rewire(t, g.handler(nil, map[string][]byte{"example/feature": manifest}))
		if got := state(t, registry, ref, nil); got != c.want {
			t.Errorf("%s: %s, want %s", name, got, c.want)
		}
		for _, q := range rec.all() {
			if strings.HasPrefix(q.uri, "/v2/") && q.authorization != "" {
				t.Errorf("%s: a retry was made with a token that was not allowed: %+v", name, q)
			}
		}
		if rec.count("/token") > 1 {
			t.Errorf("%s: %d token requests", name, rec.count("/token"))
		}
	}
	mu.Lock()
	defer mu.Unlock()
	if foreignHits != 0 {
		t.Fatalf("the realm on another host was contacted %d times", foreignHits)
	}
}

// the second 401 after the retry, and a 401 without a Bearer challenge, are auth_required.
func TestSecond401AndNoChallenge(t *testing.T) {
	g := &ghcr{tokens: map[string]string{"example/feature": "tok"}, tokenFn: func(w http.ResponseWriter, r *http.Request, _ string) { _, _ = w.Write([]byte(`{"token":"wrong"}`)) }}
	registry, rec := rewire(t, g.handler(nil, map[string][]byte{"example/feature": manifest}))
	if got := state(t, registry, ref, nil); got != "auth_required" {
		t.Fatalf("second 401: %s", got)
	}
	if rec.count("/token") != 1 || rec.count("/v2/") != 2 {
		t.Fatalf("%d token requests, %d manifest requests", rec.count("/token"), rec.count("/v2/"))
	}
	registry, rec = fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		w.Header().Set("WWW-Authenticate", `Basic realm="x"`)
		w.WriteHeader(http.StatusUnauthorized)
	})
	if got := state(t, registry, ref, nil); got != "auth_required" || rec.count("/token") != 0 {
		t.Fatalf("a Basic challenge: %s", got)
	}
}

func TestBearerChallengeParsing(t *testing.T) {
	params, ok := bearer(`Bearer realm="https://ghcr.io/token",service="ghcr.io",scope="repository:a/b:pull"`)
	if !ok || params["realm"] != "https://ghcr.io/token" || params["service"] != "ghcr.io" || params["scope"] != "repository:a/b:pull" {
		t.Fatalf("%v %v", params, ok)
	}
	params, ok = bearer(`bearer service=reg, realm="https://h/t"`)
	if !ok || params["realm"] != "https://h/t" || params["service"] != "reg" {
		t.Fatalf("%v %v", params, ok)
	}
	for _, bad := range []string{``, `Basic realm="x"`, `Bearer`, `Bearer service="x"`, `Bearer realm="unterminated`} {
		if _, ok := bearer(bad); ok {
			t.Errorf("%q", bad)
		}
	}
}

// DR-044: a slow registry is unreachable; the findings of the others are kept, and with too little time left no request is made.
func TestSlowRegistriesDoNotLoseTheOtherFindings(t *testing.T) {
	slow, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		select {
		case <-r.Context().Done():
		case <-time.After(5 * time.Second):
		}
	})
	slow.Timeout = 150 * time.Millisecond
	refs := []string{}
	for i := 0; i < 8; i++ {
		refs = append(refs, fmt.Sprintf("ghcr.io/example/slow%d:1", i))
	}
	ctx, cancel := context.WithTimeout(context.Background(), 700*time.Millisecond)
	defer cancel()
	got := slow.States(ctx, refs, nil)
	if len(got) != len(refs) {
		t.Fatalf("%d states", len(got))
	}
	for ref, st := range got {
		if st != "unreachable" {
			t.Errorf("%s: %s", ref, st)
		}
	}
	if n := len(rec.all()); n >= len(refs) {
		t.Fatalf("%d requests: the references after the time ran short were requested", n)
	}
}

func TestLessThanTheBoundRemainingMakesNoRequest(t *testing.T) {
	registry, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) { serveManifest(w) })
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	if got := registry.States(ctx, []string{ref}, nil)[ref]; got != "unreachable" || len(rec.all()) != 0 {
		t.Fatalf("%s, %d requests", got, len(rec.all()))
	}
}

func TestNoProxyList(t *testing.T) {
	for _, c := range []struct {
		host, port, list string
		want             bool
	}{
		{"ghcr.io", "443", "", false},
		{"ghcr.io", "443", "ghcr.io", true},
		{"ghcr.io", "443", ".io", true},
		{"ghcr.io", "443", "other.io, ghcr.io:8443", false},
		{"ghcr.io", "443", "ghcr.io:443", true},
		{"ghcr.io", "443", "*", true},
		{"evilghcr.io", "443", "ghcr.io", false},
		{"127.0.0.1", "443", "", true},
		{"localhost", "443", "", true},
	} {
		if got := bypass(c.host, c.port, c.list); got != c.want {
			t.Errorf("%+v: %v", c, got)
		}
	}
}

// The MCP server lives long: a call leaves no connection to a registry open after its answer.
func TestNoConnectionStaysOpen(t *testing.T) {
	g := &ghcr{tokens: map[string]string{"example/feature": "tok"}}
	body := bodyFor("a")
	handler := g.handler(nil, map[string][]byte{"example/feature": body})
	var open atomic.Int64
	var host string
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { handler(w, r, host) }))
	server.Config.ConnState = func(_ net.Conn, s http.ConnState) {
		switch s {
		case http.StateNew:
			open.Add(1)
		case http.StateClosed, http.StateHijacked:
			open.Add(-1)
		}
	}
	server.StartTLS()
	defer server.Close()
	u, _ := url.Parse(server.URL)
	host = u.Host
	pool := x509.NewCertPool()
	pool.AddCert(server.Certificate())
	registry := Registry{HostOverride: host, Roots: pool}
	for i := 0; i < 5; i++ {
		if got := state(t, registry, ref, lockFor(ref, body)); got != "same" {
			t.Fatal(got)
		}
	}
	for i := 0; i < 100 && open.Load() > 0; i++ {
		time.Sleep(20 * time.Millisecond)
	}
	if n := open.Load(); n != 0 {
		t.Fatalf("%d connections stay open", n)
	}
}

// DR-015: the token is sent on the retry only, never over a redirect, not even one to the same host.
func TestTokenIsNotCarriedOverARedirect(t *testing.T) {
	g := &ghcr{tokens: map[string]string{"example/feature": "tok"}}
	handler := g.handler(nil, map[string][]byte{"example/feature": manifest})
	registry, rec := fake(t, func(w http.ResponseWriter, r *http.Request, host string) {
		switch {
		case r.URL.Path == "/moved":
			serveManifest(w)
		case r.Header.Get("Authorization") == "Bearer tok":
			http.Redirect(w, r, "https://"+host+"/moved", http.StatusFound)
		default:
			handler(w, r, host)
		}
	})
	if got := state(t, registry, ref, lockFor(ref, manifest)); got != "same" {
		t.Fatal(got)
	}
	moved := 0
	for _, q := range rec.all() {
		if q.uri == "/moved" {
			moved++
			if q.authorization != "" || q.referer != "" {
				t.Errorf("the redirect carried %+v", q)
			}
		}
	}
	if moved != 1 {
		t.Fatalf("%d requests of the redirect target", moved)
	}
}

// DR-015: a token answer above 16 KiB is refused even where its token member is short.
func TestTokenAnswerIsBounded(t *testing.T) {
	g := &ghcr{tokens: map[string]string{"example/feature": "tok"}}
	g.tokenFn = func(w http.ResponseWriter, _ *http.Request, _ string) {
		_, _ = fmt.Fprintf(w, `{"token":"tok","pad":%q}`, strings.Repeat("x", 17000))
	}
	registry, _ := fake(t, g.handler(nil, map[string][]byte{"example/feature": manifest}))
	if got := state(t, registry, ref, lockFor(ref, manifest)); got != "unreachable" {
		t.Fatal(got)
	}
}
