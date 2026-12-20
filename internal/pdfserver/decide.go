// Package pdfserver implements aibox-pdf-server (workspace-preview@v3 PV-175 to PV-186): a read-only,
// PDF-only HTTP server for the manifest written by aibox-tex.
package pdfserver

import (
	"regexp"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/preview"
)

// Config is previewSite.server as far as the decision needs it.
type Config struct {
	Methods []string `json:"methods"`
	Headers struct {
		All  map[string]string `json:"all"`
		HTML map[string]string `json:"html"`
		PDF  map[string]string `json:"pdf"`
	} `json:"headers"`
	Limits struct {
		MaxHeaderBytes           int   `json:"maxHeaderBytes"`
		MaxConnections           int   `json:"maxConnections"`
		MaxEventStreams          int   `json:"maxEventStreams"`
		MaxPdfBytes              int64 `json:"maxPdfBytes"`
		ReadHeaderTimeoutSeconds int   `json:"readHeaderTimeoutSeconds"`
		IdleTimeoutSeconds       int   `json:"idleTimeoutSeconds"`
		WriteTimeoutSecondsPdf   int   `json:"writeTimeoutSecondsPdf"`
	} `json:"limits"`
}

var nameRe = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)

// LoadConfig reads previewSite.server from the embedded contract.
func LoadConfig() *Config {
	var site struct {
		Server Config `json:"server"`
	}
	if err := preview.Load().RawSection("previewSite", &site); err != nil {
		panic("pdfserver: embedded contract: " + err.Error())
	}
	return &site.Server
}

// Doc is a manifest document.
type Doc struct{ Name, PDF string }

// Manifest is the parsed preview manifest.
type Manifest struct {
	Preferred string
	Docs      []Doc
}

func (m Manifest) find(name string) (Doc, bool) {
	for _, d := range m.Docs {
		if d.Name == name {
			return d, true
		}
	}
	return Doc{}, false
}

// File describes a manifest-listed path: Kind is missing, pdf, nonpdf or link-out.
type File struct {
	Kind string
	Size int64
}

// Request is the part of a request that the decision reads.
type Request struct {
	Method, Target string
	Headers        [][2]string
	Body           bool
}

// Env is what the decision knows about the world.
type Env struct {
	Manifest     Manifest
	File         func(pdf string) File
	OpenStreams  int
	AllowedHosts []string
}

// Decision is the outcome (fixtures/server/cases.golden.json).
type Decision struct {
	Status  int               `json:"status"`
	Type    string            `json:"type"`
	Body    any               `json:"body,omitempty"`
	View    string            `json:"view,omitempty"`
	Headers map[string]string `json:"headers"`
}

func (c *Config) headers(kind, name string) map[string]string {
	h := map[string]string{}
	for k, v := range c.Headers.All {
		h[k] = v
	}
	switch kind {
	case "html":
		for k, v := range c.Headers.HTML {
			h[k] = v
		}
	case "pdf":
		for k, v := range c.Headers.PDF {
			h[k] = strings.ReplaceAll(v, "<name>", name)
		}
	}
	return h
}

func (c *Config) fail(status int, id, allow string) Decision {
	h := c.headers("json", "")
	if allow != "" {
		h["Allow"] = allow
	}
	return Decision{Status: status, Type: "application/json", Body: map[string]string{"error": id}, Headers: h}
}

var (
	badEnc  = regexp.MustCompile(`(?i)%2f|%5c|%00`)
	dotEnc  = regexp.MustCompile(`(?i)%2e`)
	pctByte = regexp.MustCompile(`%([0-9A-Fa-f]{2})`)
	rangeRe = regexp.MustCompile(`^bytes=\d*-\d*$`)
)

func decodeOnce(s string) string {
	return pctByte.ReplaceAllStringFunc(s, func(m string) string {
		var b byte
		for _, c := range m[1:] {
			b <<= 4
			switch {
			case c >= '0' && c <= '9':
				b |= byte(c - '0')
			case c >= 'a' && c <= 'f':
				b |= byte(c-'a') + 10
			default:
				b |= byte(c-'A') + 10
			}
		}
		return string([]byte{b})
	})
}

// hostPart returns the host of a Host header value that is exactly `<host>` or `<host>:<port>` (one to five decimal
// digits); anything else gives "" and is refused (previewSite.server, m5).
func hostPart(hv string) string {
	host, port := hv, ""
	if strings.HasPrefix(hv, "[") {
		i := strings.Index(hv, "]")
		if i < 0 {
			return ""
		}
		host, port = hv[:i+1], hv[i+1:]
		if port != "" {
			if port[0] != ':' {
				return ""
			}
			port = port[1:]
			if port == "" {
				return ""
			}
		}
		for _, c := range host[1 : len(host)-1] {
			if !(c == ':' || c == '.' || c >= '0' && c <= '9' || c >= 'a' && c <= 'f' || c >= 'A' && c <= 'F') {
				return ""
			}
		}
	} else if i := strings.IndexByte(hv, ':'); i >= 0 {
		host, port = hv[:i], hv[i+1:]
		if strings.ContainsAny(host, "[]") || port == "" {
			return ""
		}
	}
	if strings.ContainsAny(host, ":[]") && !strings.HasPrefix(host, "[") {
		return ""
	}
	if port != "" {
		if len(port) > 5 {
			return ""
		}
		for _, c := range port {
			if c < '0' || c > '9' {
				return ""
			}
		}
	}
	return host
}

// Decide answers one request without side effects (PV-175 to PV-178).
func (c *Config) Decide(req Request, env Env) Decision {
	var hosts []string
	for _, h := range req.Headers {
		if strings.EqualFold(h[0], "host") {
			hosts = append(hosts, h[1])
		}
	}
	target := req.Target
	if len(hosts) > 1 || req.Body {
		return c.fail(400, "bad_request", "")
	}
	raw := target
	if i := strings.Index(raw, "?"); i >= 0 {
		raw = raw[:i]
	}
	if !strings.HasPrefix(target, "/") || strings.Contains(target, "\x00") || strings.Contains(target, "\\") || strings.Contains(raw, "//") {
		return c.fail(400, "bad_request", "")
	}
	dec := decodeOnce(raw)
	bad := badEnc.MatchString(raw) || strings.ContainsAny(dec, "\x00\\") || strings.Contains(dec, "//") || (dotEnc.MatchString(raw) && strings.Contains(dec, ".."))
	for _, p := range strings.Split(dec, "/") {
		bad = bad || p == ".."
	}
	if bad {
		return c.fail(400, "bad_request", "")
	}
	if len(hosts) == 0 {
		return c.fail(403, "host_not_allowed", "")
	}
	allowed := append([]string{"localhost", "127.0.0.1", "[::1]"}, env.AllowedHosts...)
	ok := false
	for _, a := range allowed {
		ok = ok || a == hostPart(hosts[0])
	}
	if !ok {
		return c.fail(403, "host_not_allowed", "")
	}
	for _, h := range req.Headers {
		if strings.EqualFold(h[0], "sec-fetch-site") {
			v := strings.ToLower(strings.TrimSpace(h[1]))
			if v != "same-origin" && v != "none" {
				return c.fail(403, "cross_site_refused", "")
			}
		}
	}
	allowedMethod := false
	for _, m := range c.Methods {
		allowedMethod = allowedMethod || m == req.Method
	}
	if !allowedMethod {
		return c.fail(405, "method_not_allowed", "GET, HEAD")
	}
	m := env.Manifest
	switch dec {
	case "/health":
		return Decision{Status: 200, Type: "application/json", Body: map[string]string{"status": "ok"}, Headers: c.headers("json", "")}
	case "/":
		if len(m.Docs) == 1 {
			return Decision{Status: 200, Type: "text/html; charset=utf-8", View: "viewer:" + m.Docs[0].Name, Headers: c.headers("html", "")}
		}
		return Decision{Status: 200, Type: "text/html; charset=utf-8", View: "index", Headers: c.headers("html", "")}
	case "/assets/viewer.js":
		return Decision{Status: 200, Type: "text/javascript; charset=utf-8", View: "asset", Headers: c.headers("html", "")}
	case "/assets/viewer.css":
		return Decision{Status: 200, Type: "text/css; charset=utf-8", View: "asset", Headers: c.headers("html", "")}
	}
	var name, endpoint string
	if dec == "/document.pdf" || dec == "/events" {
		name, endpoint = m.Preferred, dec[1:]
		if _, ok := m.find(name); !ok {
			return c.fail(404, "not_found", "")
		}
	} else {
		parts := strings.Split(strings.Trim(dec, "/"), "/")
		if parts[0] != "documents" || (len(parts) != 2 && len(parts) != 3) {
			return c.fail(404, "not_found", "")
		}
		if !nameRe.MatchString(parts[1]) {
			return c.fail(400, "bad_request", "")
		}
		name = parts[1]
		if _, ok := m.find(name); !ok {
			return c.fail(404, "not_found", "")
		}
		if len(parts) == 3 {
			endpoint = parts[2]
		}
	}
	switch endpoint {
	case "":
		return Decision{Status: 200, Type: "text/html; charset=utf-8", View: "viewer:" + name, Headers: c.headers("html", "")}
	case "events":
		if req.Method != "GET" {
			return c.fail(405, "method_not_allowed", "GET")
		}
		if env.OpenStreams >= c.Limits.MaxEventStreams {
			return c.fail(503, "too_many_streams", "")
		}
		return Decision{Status: 200, Type: "text/event-stream", View: "events:" + name, Headers: c.headers("json", "")}
	case "document.pdf":
		d, _ := m.find(name)
		f := env.File(d.PDF)
		switch {
		case f.Kind == "missing" || f.Kind == "link-out":
			return c.fail(404, "not_built", "")
		case f.Kind == "nonpdf":
			return c.fail(404, "not_a_pdf", "")
		case f.Size > c.Limits.MaxPdfBytes:
			return c.fail(404, "too_large", "")
		}
		status := 200
		for _, h := range req.Headers {
			if strings.EqualFold(h[0], "range") && rangeRe.MatchString(h[1]) && h[1] != "bytes=-" {
				status = 206
				break
			}
		}
		return Decision{Status: status, Type: "application/pdf", View: "pdf:" + name, Headers: c.headers("pdf", name)}
	}
	return c.fail(404, "not_found", "")
}

// SortedKeys returns the keys of a header map in order.
func SortedKeys(h map[string]string) []string {
	k := make([]string, 0, len(h))
	for x := range h {
		k = append(k, x)
	}
	sort.Strings(k)
	return k
}
