package doctorfacts

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	perReference  = 5 * time.Second
	manifestBytes = 64 << 10
	maxRedirects  = 2
)

// Registry is the anonymous client of feature.lock-current (DR-015): one GET
// of the manifest per reference to the registry host of the reference,
// never an Authorization header, never a credential store, no redirect to
// another host, TLS 1.2 or later, proxy variables honoured, at most 5
// seconds and 64 KiB per reference.
type Registry struct {
	// HostOverride replaces the registry host of every reference (test seam).
	HostOverride string
	// Roots replaces the system roots (test seam).
	Roots *x509.CertPool
}

const accept = "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, " +
	"application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json"

// States returns, for each reference with a lock entry, same, changed, unreachable or auth_required.
func (r Registry) States(ctx context.Context, refs []string, lock map[string]string) map[string]string {
	out := map[string]string{}
	for _, ref := range refs {
		if ctx.Err() != nil {
			out[ref] = "unreachable"
			continue
		}
		out[ref] = r.one(ctx, ref, lock[ref])
	}
	return out
}

func (r Registry) one(ctx context.Context, ref, locked string) string {
	host, repository, reference, ok := split(ref)
	if !ok {
		return "unreachable"
	}
	if r.HostOverride != "" {
		host = r.HostOverride
	}
	ctx, cancel := context.WithTimeout(ctx, perReference)
	defer cancel()
	target := "https://" + host + "/v2/" + repository + "/manifests/" + reference
	client := &http.Client{
		Timeout: perReference,
		Transport: &http.Transport{
			Proxy:           http.ProxyFromEnvironment,
			TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: r.Roots},
		},
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if len(via) > maxRedirects || req.URL.Scheme != "https" || req.URL.Host != host {
				return errors.New("redirect refused")
			}
			return nil
		},
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
	if err != nil {
		return "unreachable"
	}
	request.Header.Set("Accept", accept)
	response, err := client.Do(request)
	if err != nil {
		return "unreachable"
	}
	defer response.Body.Close()
	switch response.StatusCode {
	case http.StatusUnauthorized, http.StatusForbidden:
		return "auth_required"
	case http.StatusOK:
	default:
		return "unreachable"
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, manifestBytes+1))
	if err != nil || len(body) > manifestBytes {
		return "unreachable"
	}
	digest := response.Header.Get("Docker-Content-Digest")
	if digest == "" {
		sum := sha256.Sum256(body)
		digest = "sha256:" + hex.EncodeToString(sum[:])
	}
	if strings.HasSuffix(locked, "@"+digest) {
		return "same"
	}
	return "changed"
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
	if _, err := url.Parse("https://" + host); err != nil {
		return "", "", "", false
	}
	return host, repository, reference, true
}
