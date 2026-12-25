package handover

import (
	"bytes"
	"crypto/ed25519"
	"crypto/x509"
	"encoding/json"
	"errors"
	"io"
	"slices"
	"time"

	"go.yaml.in/yaml/v3"
)

const timeLayout = "2006-01-02T15:04:05Z"

// maxPolicyNodes bounds the work for a policy whose aliases repeat content.
const maxPolicyNodes = 20000

// Policy says whom and what the user of a handover trusts.
type Policy struct {
	Deployments  []string `json:"deployments"`
	MaximumAge   string   `json:"maximumAge"`
	Unsigned     string   `json:"unsigned"`
	Threshold    *int     `json:"threshold"`
	Signers      []Signer `json:"signers"`
	Capabilities []string `json:"capabilities"`

	age time.Duration
}

// Signer is one trusted public key.
type Signer struct {
	Name      string `json:"name"`
	PublicKey []byte `json:"publicKey"`
	NotBefore string `json:"notBefore"`
	NotAfter  string `json:"notAfter"`
	Revoked   bool   `json:"revoked"`

	key        ed25519.PublicKey
	start, end time.Time
}

// ParsePolicy reads a policy file of kind TargetPolicy.
func ParsePolicy(contents []byte) (*Policy, error) {
	value, err := decodeYAML(contents)
	if err != nil {
		return nil, invalidPolicy("it is not one plain YAML document with distinct members")
	}
	if checkSchema("target-policy", value) != nil {
		return nil, invalidPolicy("it does not match its schema")
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		return nil, invalidPolicy("it has a value that is not supported")
	}
	policy := &Policy{}
	if json.Unmarshal(encoded, policy) != nil {
		return nil, invalidPolicy("it has a value that is not supported")
	}
	if policy.age, err = time.ParseDuration(policy.MaximumAge); err != nil {
		return nil, invalidPolicy("maximumAge is not a duration")
	}
	if policy.Threshold != nil && *policy.Threshold > len(policy.Signers) {
		return nil, invalidPolicy("the threshold exceeds the number of signers")
	}
	for i := range policy.Signers {
		if err := policy.Signers[i].parse(); err != nil {
			return nil, err
		}
		for _, other := range policy.Signers[:i] {
			if other.Name == policy.Signers[i].Name || other.key.Equal(policy.Signers[i].key) {
				return nil, invalidPolicy("a signer name or a public key occurs twice")
			}
		}
	}
	return policy, nil
}

func invalidPolicy(reason string) error {
	return refuse(CodeInvalid, "The target policy is invalid: %s.", reason)
}

func (s *Signer) parse() error {
	parsed, err := x509.ParsePKIXPublicKey(s.PublicKey)
	key, ok := parsed.(ed25519.PublicKey)
	if err != nil || !ok {
		return invalidPolicy("a public key is not an Ed25519 key")
	}
	s.key = key
	if s.NotBefore != "" {
		if s.start, err = time.Parse(timeLayout, s.NotBefore); err != nil {
			return invalidPolicy("notBefore is not a time")
		}
	}
	if s.NotAfter != "" {
		if s.end, err = time.Parse(timeLayout, s.NotAfter); err != nil {
			return invalidPolicy("notAfter is not a time")
		}
	}
	if s.NotBefore != "" && s.NotAfter != "" && !s.start.Before(s.end) {
		return invalidPolicy("notBefore is not before notAfter")
	}
	return nil
}

// counts reports whether a signature of the signer counts at a time.
func (s Signer) counts(now time.Time) bool {
	return !s.Revoked && (s.NotBefore == "" || !now.Before(s.start)) && (s.NotAfter == "" || !now.After(s.end))
}

func (p *Policy) requiredSigners() int {
	if p.Threshold == nil {
		return 1
	}
	return *p.Threshold
}

func (p *Policy) allows(deployment string) bool { return slices.Contains(p.Deployments, deployment) }

// decodeYAML decodes one YAML document into the values that decodeJSON gives,
// so that both notations meet the same schema rules. A time stays text.
func decodeYAML(contents []byte) (any, error) {
	decoder := yaml.NewDecoder(bytes.NewReader(contents))
	var document, trailing yaml.Node
	if err := decoder.Decode(&document); err != nil {
		return nil, err
	}
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return nil, errors.New("more than one document")
	}
	budget := maxPolicyNodes
	return yamlValue(document.Content[0], &budget)
}

func yamlValue(node *yaml.Node, budget *int) (any, error) {
	if *budget--; *budget < 0 {
		return nil, errors.New("too many values")
	}
	switch node.Kind {
	case yaml.AliasNode:
		return yamlValue(node.Alias, budget)
	case yaml.SequenceNode:
		list := []any{}
		for _, item := range node.Content {
			value, err := yamlValue(item, budget)
			if err != nil {
				return nil, err
			}
			list = append(list, value)
		}
		return list, nil
	case yaml.MappingNode:
		object := map[string]any{}
		for i := 0; i+1 < len(node.Content); i += 2 {
			name := node.Content[i]
			if name.Kind != yaml.ScalarNode || name.Tag != "!!str" {
				return nil, errors.New("a member name is not text")
			}
			if _, repeated := object[name.Value]; repeated {
				return nil, errors.New("a member occurs twice")
			}
			value, err := yamlValue(node.Content[i+1], budget)
			if err != nil {
				return nil, err
			}
			object[name.Value] = value
		}
		return object, nil
	}
	switch node.Tag {
	case "!!str", "!!timestamp":
		return node.Value, nil
	case "!!bool":
		var value bool
		err := node.Decode(&value)
		return value, err
	case "!!int":
		var value int
		err := node.Decode(&value)
		return float64(value), err
	}
	return nil, errors.New("a value has an unsupported type")
}
