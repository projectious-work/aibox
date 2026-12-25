package handover

import (
	"errors"
	"regexp"
	"slices"
	"strings"

	"github.com/projectious-work/aibox/internal/redact"
)

// access is one row of the table in target-handover@v1 TH-024: what an
// endpoint of a protocol offers and what it needs.
type access struct{ capabilities, credentials, trust []string }

var accessRules = map[string]access{
	"ssh": {[]string{"ssh", "docker", "podman"}, []string{"ssh-key", "ssh-certificate"},
		[]string{"ssh-known-hosts", "ssh-ca"}},
	"kubernetes": {[]string{"kubernetes"}, []string{"kubeconfig", "bearer-token", "client-certificate"},
		[]string{"x509-ca"}},
}

// secretShapes are the shapes that the redaction of aibox knows, and those of
// a Slack token and a JSON Web Token (target-handover@v1 TH-025).
var secretShapes = func() []*regexp.Regexp {
	shapes := []*regexp.Regexp{regexp.MustCompile(`xox[baprs]-`), regexp.MustCompile(`eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.`)}
	for _, shape := range redact.SecretShapes {
		if strings.HasPrefix(shape, "sk-") {
			// In a name such as "task-runner-production-east", "sk-" ends a word.
			shape = `(?:^|[^A-Za-z0-9])` + shape
		}
		shapes = append(shapes, regexp.MustCompile(shape))
	}
	return shapes
}()

func looksSecret(text string) bool {
	return slices.ContainsFunc(secretShapes, func(shape *regexp.Regexp) bool { return shape.MatchString(text) })
}

// check applies the rules that the schema cannot express: every reference
// resolves and is used, endpoints and capabilities belong together, and no
// name or text looks like a secret.
func (t Target) check(name string) error {
	if slices.ContainsFunc(append(t.texts(), name), looksSecret) {
		return errors.New("a target holds text that looks like a secret")
	}
	credentials, anchors, providers := map[string]bool{}, map[string]bool{}, map[string]bool{}
	protocols := map[string]bool{}
	for _, endpoint := range t.Endpoints {
		rule := accessRules[endpoint.Protocol]
		// An unknown name has the type "", which no rule lists.
		if !slices.Contains(rule.credentials, t.References.Credentials[endpoint.Credential].Type) {
			return errors.New("an endpoint names an unknown credential or one of the wrong type")
		}
		if !slices.Contains(rule.trust, t.References.Trust[endpoint.Trust].Type) {
			return errors.New("an endpoint names an unknown trust anchor or one of the wrong type")
		}
		protocols[endpoint.Protocol], credentials[endpoint.Credential], anchors[endpoint.Trust] = true, true, true
	}
	for protocol, rule := range accessRules {
		offered := slices.ContainsFunc(t.Capabilities, func(c string) bool { return slices.Contains(rule.capabilities, c) })
		if offered != protocols[protocol] {
			return errors.New("a capability has no endpoint, or an endpoint has no capability")
		}
	}
	for _, credential := range t.References.Credentials {
		if credential.Provider == "" {
			continue
		}
		if _, known := t.References.Providers[credential.Provider]; !known {
			return errors.New("a credential names an unknown provider")
		}
		providers[credential.Provider] = true
	}
	if len(credentials) != len(t.References.Credentials) || len(anchors) != len(t.References.Trust) ||
		len(providers) != len(t.References.Providers) {
		return errors.New("a reference is not used")
	}
	return nil
}

// texts are the names and texts of a target that are not a fixed word of the schema.
func (t Target) texts() []string {
	var texts []string
	for _, e := range t.Endpoints {
		texts = append(texts, e.Address, e.User, e.Credential, e.Trust)
	}
	for name, credential := range t.References.Credentials {
		texts = append(texts, name, credential.Provider)
	}
	for name := range t.References.Trust {
		texts = append(texts, name)
	}
	for name, provider := range t.References.Providers {
		texts = append(texts, name, provider.Address)
	}
	return texts
}
