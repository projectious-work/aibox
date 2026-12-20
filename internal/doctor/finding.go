package doctor

import "strings"

// Finding is one closed finding (schemas/check-result.schema.json).
type Finding struct {
	Code        string `json:"code"`
	Severity    string `json:"severity"`
	Status      string `json:"status"`
	Message     string `json:"message"`
	Source      string `json:"source"`
	Path        string `json:"path,omitempty"`
	ObservedAt  string `json:"observedAt"`
	Remediation string `json:"remediation"`
}

// Data is data of check_workspace and check_environment.
type Data struct {
	Findings []Finding `json:"findings"`
	Complete bool      `json:"complete"`
}

// Reason returns the bracketed reason of the message; "ok" for a passed finding.
func (f Finding) Reason() string {
	if strings.HasPrefix(f.Message, "[") {
		if end := strings.IndexByte(f.Message, ']'); end > 1 {
			return f.Message[1:end]
		}
	}
	return ""
}

const maxText = 512

// safePath replaces a path with a control or bidirectional character as a whole (findings.path, DR-013).
func safePath(p string) string {
	for _, c := range p {
		switch {
		case c < 0x20, c >= 0x7f && c <= 0x9f, c >= 0x200b && c <= 0x200f, c >= 0x202a && c <= 0x202e,
			c >= 0x2060 && c <= 0x2064, c >= 0x2066 && c <= 0x2069, c == 0xfeff:
			return "<invalid>"
		}
	}
	return p
}

func bound(text string) string {
	if len(text) <= maxText {
		return text
	}
	cut := maxText
	for cut > 0 && text[cut]&0xC0 == 0x80 { // do not split a UTF-8 sequence
		cut--
	}
	return text[:cut]
}

func newFinding(observedAt, code, status, why, d, source, path string) Finding {
	r := byCode[code]
	var message string
	switch {
	case status == Passed:
		message = passedMessage
	default:
		message = ""
		for _, re := range r.reasons {
			if re.name == why && re.status == status {
				message = "[" + why + "] " + strings.ReplaceAll(re.template, "{d}", subject(d))
				break
			}
		}
		if message == "" {
			message = "[" + why + "] " + genericReasons[status][why]
		}
	}
	if source == "" {
		source = "probe:fs"
	}
	return Finding{Code: code, Severity: r.severity, Status: status, Message: bound(message), Source: source, Path: bound(safePath(path)), ObservedAt: observedAt, Remediation: Remediation(code)}
}
