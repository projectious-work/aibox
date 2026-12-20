package doctorfacts

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"
)

// The bounds of doctor@v3 readOnly.probes.online.
const (
	perRequest    = 5 * time.Second
	manifestBytes = 64 << 10
	tokenBytes    = 16384
	tokenMember   = 8192
	maxRedirects  = 2
)

// Registry is the anonymous client of feature.lock-current (DR-015):
//
//   - one GET of the manifest per reference, https only, to the registry host
//     of the reference; TLS 1.2 or later; HTTPS_PROXY and NO_PROXY honoured;
//   - never a credential of the user: no credential store, no
//     ~/.docker/config.json, no helper;
//   - after a 401 with a Bearer challenge, exactly one anonymous token request
//     for this reference on the same host (a token is valid for one repository
//     only) and one retry of the manifest request with that token; the token
//     lives in this call and is never printed, logged or sent anywhere else;
//   - no redirect to another host, to http, to a URL with userinfo or more than
//     two redirects, and no Authorization or Referer header over a redirect;
//   - at most 5 seconds for each request and 64 KiB for each manifest.
type Registry struct {
	// HostOverride replaces the registry host of every reference (test seam).
	HostOverride string
	// Roots replaces the system roots (test seam).
	Roots *x509.CertPool
	// Timeout bounds each request; zero is 5 seconds (limits.probeTimeoutSeconds).
	Timeout time.Duration
}

const accept = "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, " +
	"application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json"

// States returns, for each reference, same, changed, unreachable or
// auth_required, in the words of the registry reasons of doctor@v3. Where less
// than the bound of one request remains of the run, the references that have
// not started are unreachable and no request is made: the findings that exist
// are returned, not lost to the total limit (DR-044).
func (r Registry) States(ctx context.Context, refs []string, lock map[string]string) map[string]string {
	out := map[string]string{}
	for _, ref := range refs {
		if deadline, ok := ctx.Deadline(); ctx.Err() != nil || ok && time.Until(deadline) < r.bound() {
			out[ref] = "unreachable"
			continue
		}
		out[ref] = r.one(ctx, ref, lock[ref])
	}
	return out
}

func (r Registry) bound() time.Duration {
	if r.Timeout > 0 {
		return r.Timeout
	}
	return perRequest
}

// client builds the one client of a request: no cookie, no credential, no
// redirect to another host, to http or with userinfo, at most two redirects,
// and no Authorization or Referer header carried over a redirect.
func (r Registry) client(host string, follow bool) *http.Client {
	return &http.Client{
		Timeout: r.bound(),
		Transport: &http.Transport{
			Proxy:           proxyFromEnvironment,
			TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: r.Roots},
		},
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if !follow {
				return http.ErrUseLastResponse
			}
			if len(via) > maxRedirects || req.URL.Scheme != "https" || req.URL.Host != host || req.URL.User != nil {
				return errors.New("redirect refused")
			}
			req.Header.Del("Authorization")
			req.Header.Del("Referer")
			return nil
		},
	}
}

// proxyFromEnvironment honours HTTPS_PROXY and NO_PROXY of the process and reads no other variable
// (readOnly.probes.online.transport); it reads them on each call, not once per process. A request to
// localhost or a loopback address never goes through a proxy.
func proxyFromEnvironment(req *http.Request) (*url.URL, error) {
	value := firstEnv("HTTPS_PROXY", "https_proxy")
	if value == "" || bypass(req.URL.Hostname(), req.URL.Port(), firstEnv("NO_PROXY", "no_proxy")) {
		return nil, nil
	}
	if !strings.Contains(value, "://") {
		value = "http://" + value
	}
	proxy, err := url.Parse(value)
	if err != nil || proxy.Host == "" {
		return nil, errors.New("HTTPS_PROXY is not a URL")
	}
	return proxy, nil
}

func firstEnv(names ...string) string {
	for _, name := range names {
		if v := os.Getenv(name); v != "" {
			return v
		}
	}
	return ""
}

// bypass reports whether NO_PROXY, a comma-separated list of hosts, domains, addresses with an optional port
// or *, names the host.
func bypass(host, port, list string) bool {
	if addr, err := netip.ParseAddr(host); host == "localhost" || err == nil && addr.IsLoopback() {
		return true
	}
	for _, entry := range strings.Split(list, ",") {
		entry = strings.ToLower(strings.TrimSpace(entry))
		if entry == "" {
			continue
		}
		if entry == "*" {
			return true
		}
		name, entryPort, hasPort := strings.Cut(entry, ":")
		if strings.Count(entry, ":") > 1 { // an IPv6 address
			name, entryPort, hasPort = entry, "", false
		}
		if hasPort && entryPort != port {
			continue
		}
		name = strings.TrimPrefix(name, "*")
		host := strings.ToLower(host)
		if host == strings.TrimPrefix(name, ".") || strings.HasPrefix(name, ".") && strings.HasSuffix(host, name) {
			return true
		}
	}
	return false
}

var digestForm = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

func (r Registry) one(ctx context.Context, ref, locked string) string {
	host, repository, reference, ok := split(ref)
	if !ok {
		return "unreachable"
	}
	if r.HostOverride != "" {
		host = r.HostOverride
	}
	target := "https://" + host + "/v2/" + repository + "/manifests/" + reference
	client := r.client(host, true)
	defer client.CloseIdleConnections() // a long-lived server must not keep the connections of an answered call
	response, err := r.get(ctx, client, target, "")
	if err != nil {
		return "unreachable"
	}
	if response.StatusCode == http.StatusUnauthorized {
		challenge := response.Header.Get("WWW-Authenticate")
		_ = response.Body.Close()
		token, state := r.token(ctx, host, repository, challenge)
		if state != "" {
			return state
		}
		response, err = r.get(ctx, client, target, token)
		if err != nil {
			return "unreachable"
		}
		if response.StatusCode == http.StatusUnauthorized {
			_ = response.Body.Close()
			return "auth_required"
		}
	}
	defer response.Body.Close()
	switch response.StatusCode {
	case http.StatusForbidden:
		return "auth_required"
	case http.StatusOK:
	default:
		return "unreachable"
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, manifestBytes+1))
	if err != nil || len(body) > manifestBytes || !isManifest(body) {
		return "unreachable"
	}
	digest := response.Header.Get("Docker-Content-Digest")
	if digest == "" {
		sum := sha256.Sum256(body)
		digest = "sha256:" + hex.EncodeToString(sum[:])
	} else if !digestForm.MatchString(digest) {
		return "unreachable"
	}
	if strings.HasSuffix(locked, "@"+digest) {
		return "same"
	}
	return "changed"
}

// isManifest accepts a JSON object of an OCI or Docker manifest or index: the member schemaVersion is 2.
func isManifest(body []byte) bool {
	var m struct {
		SchemaVersion *int `json:"schemaVersion"`
	}
	return json.Unmarshal(body, &m) == nil && m.SchemaVersion != nil && *m.SchemaVersion == 2
}

func (r Registry) get(ctx context.Context, client *http.Client, target, token string) (*http.Response, error) {
	ctx, cancel := context.WithTimeout(ctx, r.bound())
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
	if err != nil {
		cancel()
		return nil, err
	}
	request.Header.Set("Accept", accept)
	if token != "" {
		request.Header.Set("Authorization", "Bearer "+token)
	}
	response, err := client.Do(request)
	if err != nil {
		cancel()
		return nil, err
	}
	response.Body = &cancelOnClose{response.Body, cancel}
	return response, nil
}

type cancelOnClose struct {
	io.ReadCloser
	cancel context.CancelFunc
}

func (c *cancelOnClose) Close() error { defer c.cancel(); return c.ReadCloser.Close() }

// token runs the anonymous token flow of one reference: the state is empty
// where the token was obtained, else the state of the finding.
func (r Registry) token(ctx context.Context, host, repository, challenge string) (token, state string) {
	params, ok := bearer(challenge)
	if !ok {
		return "", "auth_required"
	}
	realm, err := url.Parse(params["realm"])
	if err != nil || realm.Scheme != "https" || realm.Host != host || realm.User != nil || realm.Fragment != "" || realm.Opaque != "" {
		return "", "auth_required"
	}
	query := realm.Query()
	if service := params["service"]; service != "" {
		query.Set("service", service)
	}
	query.Set("scope", "repository:"+repository+":pull")
	realm.RawQuery = query.Encode()
	// the token request follows no redirect and carries no credential
	client := r.client(host, false)
	defer client.CloseIdleConnections()
	response, err := r.get(ctx, client, realm.String(), "")
	if err != nil {
		return "", "unreachable"
	}
	defer response.Body.Close()
	switch {
	case response.StatusCode >= 300 && response.StatusCode < 400, response.StatusCode == http.StatusUnauthorized, response.StatusCode == http.StatusForbidden:
		return "", "auth_required"
	case response.StatusCode != http.StatusOK:
		return "", "unreachable"
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, tokenBytes+1))
	if err != nil || len(body) > tokenBytes {
		return "", "unreachable"
	}
	var answer struct {
		Token       *string `json:"token"`
		AccessToken *string `json:"access_token"`
	}
	if json.Unmarshal(body, &answer) != nil {
		return "", "unreachable"
	}
	switch {
	case answer.Token != nil:
		token = *answer.Token
	case answer.AccessToken != nil:
		token = *answer.AccessToken
	}
	if token == "" || len(token) > tokenMember || strings.ContainsAny(token, "\r\n\x00 ") {
		return "", "unreachable"
	}
	return token, ""
}

// bearer parses a WWW-Authenticate header of the scheme Bearer into its parameters.
func bearer(header string) (map[string]string, bool) {
	scheme, rest, _ := strings.Cut(strings.TrimSpace(header), " ")
	if !strings.EqualFold(scheme, "Bearer") {
		return nil, false
	}
	params := map[string]string{}
	for rest = strings.TrimSpace(rest); rest != ""; {
		key, after, found := strings.Cut(rest, "=")
		if !found {
			break
		}
		key = strings.ToLower(strings.TrimSpace(key))
		var value string
		if strings.HasPrefix(after, `"`) {
			end := strings.Index(after[1:], `"`)
			if end < 0 {
				return nil, false
			}
			value, rest = after[1:1+end], after[2+end:]
		} else {
			value, rest, _ = strings.Cut(after, ",")
			rest = "," + rest
			value = strings.TrimSpace(value)
		}
		params[key] = value
		rest = strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(rest), ","))
	}
	return params, params["realm"] != ""
}

// split gives host, repository and the tag or digest of an OCI reference.
func split(ref string) (host, repository, reference string, ok bool) {
	rest := ref
	reference = ""
	if i := strings.Index(rest, "@"); i >= 0 {
		rest, reference = rest[:i], rest[i+1:]
	} else if i := strings.LastIndex(rest, ":"); i >= 0 && !strings.Contains(rest[i:], "/") {
		rest, reference = rest[:i], rest[i+1:]
	}
	host, repository, found := strings.Cut(rest, "/")
	if !found || reference == "" {
		return "", "", "", false
	}
	if u, err := url.Parse("https://" + host); err != nil || u.Host != host || u.User != nil {
		return "", "", "", false
	}
	return host, repository, reference, true
}
