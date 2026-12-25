// Package handover reads and verifies a target handover, the directory in
// which ainfra names the places where a workload can be deployed
// (target-handover@v1). It needs no ainfra, no network and no credential, and
// it changes nothing. It implements the published contract of ainfra
// (docs/specs/target-handover/v1/fixtures/ainfra) and shares no code with it.
package handover

import (
	"bytes"
	"crypto/sha256"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"unicode/utf8"

	"github.com/google/jsonschema-go/jsonschema"
)

// The files of a handover directory. EnvelopeFile is optional.
const (
	ResultFile     = "result.json"
	TargetFile     = "target.json"
	ProvenanceFile = "provenance.json"
	EnvelopeFile   = "provenance.dsse.json"
)

// The refusals of a verification (interfaces.json errors).
const (
	CodeInvalid    = "handover_invalid"
	CodeUntrusted  = "handover_untrusted"
	CodeDeployment = "handover_deployment_not_allowed"
	CodeAge        = "handover_stale"
	CodeCapability = "handover_capability_missing"
)

// Failure is one refusal. Its message never holds text of the handover.
type Failure struct{ Code, Message string }

func (f *Failure) Error() string { return f.Message }

func refuse(code, format string, arguments ...any) error {
	return &Failure{Code: code, Message: fmt.Sprintf(format, arguments...)}
}

// schemaFiles are byte-identical to the schemas that ainfra published.
//
//go:embed schemas/*.schema.json
var schemaFiles embed.FS

// inputPathPattern is the one pattern of the schemas that Go cannot compile,
// because it looks ahead. validInputPath applies its rule instead.
const inputPathPattern = `^(?!/)(?!.*(?:^|/)\\.\\.(?:/|$)).+$`

func validInputPath(path string) bool {
	if path == "" || strings.HasPrefix(path, "/") || strings.ContainsAny(path, "\r\n\u2028\u2029") {
		return false
	}
	for _, segment := range strings.Split(path, "/") {
		if segment == ".." {
			return false
		}
	}
	return true
}

func loadSchema(name string) (*jsonschema.Resolved, error) {
	raw, err := schemaFiles.ReadFile("schemas/" + name + ".schema.json")
	if err != nil {
		return nil, err
	}
	raw = bytes.ReplaceAll(raw, []byte(inputPathPattern), []byte(".+"))
	var schema jsonschema.Schema
	if err := json.Unmarshal(raw, &schema); err != nil {
		return nil, err
	}
	return schema.Resolve(nil)
}

// checkSchema validates a decoded value against a published schema.
func checkSchema(name string, value any) error {
	schema, err := loadSchema(name)
	if err != nil {
		return err
	}
	return schema.Validate(value)
}

// decodeJSON decodes exactly one JSON value and refuses duplicate members,
// trailing data and text that is not UTF-8.
func decodeJSON(contents []byte) (any, error) {
	if !utf8.Valid(contents) || !json.Valid(contents) {
		return nil, errors.New("not exactly one JSON value")
	}
	return decodeValue(json.NewDecoder(bytes.NewReader(contents)))
}

func decodeValue(decoder *json.Decoder) (any, error) {
	token, err := decoder.Token()
	if err != nil {
		return nil, err
	}
	switch token {
	case json.Delim('{'):
		object := map[string]any{}
		for decoder.More() {
			name, err := decoder.Token()
			if err != nil {
				return nil, err
			}
			member := name.(string)
			if _, repeated := object[member]; repeated {
				return nil, errors.New("a member occurs twice")
			}
			if object[member], err = decodeValue(decoder); err != nil {
				return nil, err
			}
		}
		_, err = decoder.Token()
		return object, err
	case json.Delim('['):
		list := []any{}
		for decoder.More() {
			item, err := decodeValue(decoder)
			if err != nil {
				return nil, err
			}
			list = append(list, item)
		}
		_, err = decoder.Token()
		return list, err
	}
	return token, nil
}

// readDocument decodes one file of the handover, checks it against its schema
// and fills target. The closed schemas leave only members that target knows.
func readDocument(file, schema string, contents []byte, target any) (any, error) {
	value, err := decodeJSON(contents)
	if err != nil {
		return nil, refuse(CodeInvalid, "%s is not one JSON document with distinct members.", file)
	}
	if checkSchema(schema, value) != nil {
		return nil, refuse(CodeInvalid, "%s does not match its schema.", file)
	}
	if json.Unmarshal(contents, target) != nil {
		return nil, refuse(CodeInvalid, "%s has a value that is not supported.", file)
	}
	return value, nil
}

func digest(contents []byte) string {
	sum := sha256.Sum256(contents)
	return hex.EncodeToString(sum[:])
}

// Description is target.json.
type Description struct {
	URI        string     `json:"uri"`
	Deployment Deployment `json:"deployment"`
	Run        Run        `json:"run"`
	Result     struct {
		Digest string `json:"digest"`
	} `json:"result"`
	Targets map[string]Target `json:"targets"`
}

// Deployment is the ainfra deployment that a handover describes.
type Deployment struct {
	Name   string `json:"name"`
	Digest string `json:"digest"`
}

// Run is the exact infrastructure run. It is never the ID of an aibox request.
type Run struct {
	ID          string `json:"id"`
	AppliedAt   string `json:"appliedAt"`
	CompletedAt string `json:"completedAt"`
}

// Target is one place where a workload can be deployed. It names credentials
// and trust anchors and never contains them.
type Target struct {
	Capabilities []string   `json:"capabilities"`
	Platforms    []Platform `json:"platforms"`
	Endpoints    []Endpoint `json:"endpoints"`
	References   References `json:"references"`
}

// Platform is one operating system and processor architecture of a target.
type Platform struct {
	OS           string `json:"os"`
	Architecture string `json:"architecture"`
}

// Endpoint is one access path of a target.
type Endpoint struct {
	Protocol   string `json:"protocol"`
	Network    string `json:"network"`
	Address    string `json:"address"`
	Port       int    `json:"port"`
	User       string `json:"user,omitempty"`
	Credential string `json:"credential"`
	Trust      string `json:"trust"`
}

// References describes every name that the endpoints use.
type References struct {
	Credentials map[string]Credential `json:"credentials"`
	Trust       map[string]Trust      `json:"trust"`
	Providers   map[string]Provider   `json:"providers,omitempty"`
}

// Credential is the name of a credential, with the provider that issues it.
type Credential struct {
	Type     string `json:"type"`
	Provider string `json:"provider,omitempty"`
}

// Trust is the name of a trust anchor.
type Trust struct {
	Type string `json:"type"`
}

// Provider says where the user of a target can obtain a credential.
type Provider struct {
	Type    string   `json:"type"`
	Address string   `json:"address"`
	Auth    []string `json:"auth"`
}

type statement struct {
	Subject []struct {
		Digest struct {
			SHA256 string `json:"sha256"`
		} `json:"digest"`
	} `json:"subject"`
	Predicate struct {
		Deployment Deployment `json:"deployment"`
		Inputs     []struct {
			Path string `json:"path"`
		} `json:"inputs"`
		Run struct {
			Run
			PlannedAt string `json:"plannedAt"`
		} `json:"run"`
		Stages []struct {
			StartedAt  string `json:"startedAt"`
			FinishedAt string `json:"finishedAt"`
		} `json:"stages"`
	} `json:"predicate"`
}

// times are all times of the statement.
func (s statement) times() []string {
	run := s.Predicate.Run
	times := []string{run.PlannedAt, run.AppliedAt, run.CompletedAt}
	for _, stage := range s.Predicate.Stages {
		times = append(times, stage.StartedAt, stage.FinishedAt)
	}
	return times
}

type envelope struct {
	PayloadType string `json:"payloadType"`
	Payload     []byte `json:"payload"`
	Signatures  []struct {
		Sig []byte `json:"sig"`
	} `json:"signatures"`
}
