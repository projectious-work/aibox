package handover

import (
	"bytes"
	"crypto/ed25519"
	"fmt"
	"reflect"
	"slices"
	"strings"
	"time"
)

// futureTolerance is how far the clock of the producer may be ahead.
const futureTolerance = 5 * time.Minute

// Files holds the exact bytes of a handover. Envelope is nil when the
// directory has no envelope.
type Files struct{ Result, Target, Provenance, Envelope []byte }

// Verdict is an accepted handover. It says what the producer recorded, not
// that the infrastructure still exists, and it grants no authority.
type Verdict struct {
	Description
	// Signers are the counted signers, sorted; empty for an unsigned handover.
	Signers []string
	Signed  bool
}

// Verify checks a handover against a policy at a time. The checks run in the
// order of target-handover@v1 TH-020; the first failure decides the code.
func Verify(files Files, policy *Policy, now time.Time) (Verdict, error) {
	documents, err := readDocuments(files)
	if err != nil {
		return Verdict{}, err
	}
	if err := documents.agree(files); err != nil {
		return Verdict{}, err
	}
	signers, signed, err := policy.trust(files.Provenance, documents.envelope, now)
	if err != nil {
		return Verdict{}, err
	}
	description := documents.description
	if !policy.allows(description.Deployment.Name) {
		return Verdict{}, refuse(CodeDeployment, "The target policy does not list the deployment of this handover.")
	}
	completed, _ := time.Parse(timeLayout, description.Run.CompletedAt)
	if age := now.Sub(completed); age > policy.age {
		return Verdict{}, refuse(CodeAge, "The handover is older than the target policy allows; ask its producer for a current one.")
	} else if age < -futureTolerance {
		return Verdict{}, refuse(CodeAge, "The handover was completed in the future; compare the clocks of both machines.")
	}
	for _, capability := range policy.Capabilities {
		offered := false
		for _, target := range description.Targets {
			offered = offered || slices.Contains(target.Capabilities, capability)
		}
		if !offered {
			return Verdict{}, refuse(CodeCapability, "No target of the handover offers the capability %s.", capability)
		}
	}
	return Verdict{Description: description, Signers: signers, Signed: signed}, nil
}

type documents struct {
	description Description
	statement   statement
	envelope    *envelope
	// The targets of both files as they were written.
	resultTargets, describedTargets any
}

func readDocuments(files Files) (documents, error) {
	var d documents
	var result struct {
		Targets map[string]Target `json:"targets"`
	}
	value, err := readDocument(ResultFile, "standard-output", files.Result, &result)
	if err != nil {
		return d, err
	}
	d.resultTargets = value.(map[string]any)["targets"]
	if d.resultTargets == nil {
		return d, refuse(CodeInvalid, "%s has no targets.", ResultFile)
	}
	if err := checkTargets(ResultFile, result.Targets); err != nil {
		return d, err
	}
	if value, err = readDocument(TargetFile, "target-description", files.Target, &d.description); err != nil {
		return d, err
	}
	if looksSecret(d.description.Deployment.Name) || looksSecret(d.description.Run.ID) {
		return d, refuse(CodeInvalid, "%s is invalid: the deployment name or the run ID looks like a secret.", TargetFile)
	}
	d.describedTargets = value.(map[string]any)["targets"]
	if err := checkTargets(TargetFile, d.description.Targets); err != nil {
		return d, err
	}
	if _, err = readDocument(ProvenanceFile, "deployment-provenance", files.Provenance, &d.statement); err != nil {
		return d, err
	}
	for _, input := range d.statement.Predicate.Inputs {
		if !validInputPath(input.Path) {
			return d, refuse(CodeInvalid, "%s does not match its schema.", ProvenanceFile)
		}
	}
	for _, text := range append(d.statement.times(), d.description.Run.AppliedAt, d.description.Run.CompletedAt) {
		if _, err := time.Parse(timeLayout, text); err != nil {
			return d, refuse(CodeInvalid, "The handover has a time that does not exist.")
		}
	}
	if files.Envelope != nil {
		d.envelope = &envelope{}
		if _, err = readDocument(EnvelopeFile, "provenance-envelope", files.Envelope, d.envelope); err != nil {
			return d, err
		}
	}
	return d, nil
}

func checkTargets(file string, targets map[string]Target) error {
	for name, target := range targets {
		if err := target.check(name); err != nil {
			return refuse(CodeInvalid, "%s is invalid: %s.", file, err)
		}
	}
	return nil
}

// agree checks that all files describe the same result, deployment and run.
func (d documents) agree(files Files) error {
	for i, file := range []struct {
		name     string
		contents []byte
	}{{ResultFile, files.Result}, {TargetFile, files.Target}} {
		if d.statement.Subject[i].Digest.SHA256 != digest(file.contents) {
			return refuse(CodeUntrusted, "%s differs from the digest in %s.", file.name, ProvenanceFile)
		}
	}
	description, predicate := d.description, d.statement.Predicate
	if !reflect.DeepEqual(d.describedTargets, d.resultTargets) ||
		description.Result.Digest != "sha256:"+digest(files.Result) {
		return refuse(CodeUntrusted, "%s does not agree with %s.", TargetFile, ResultFile)
	}
	if description.Deployment != predicate.Deployment || description.Run != predicate.Run.Run ||
		description.URI != "ainfra://"+predicate.Deployment.Name+"/runs/"+predicate.Run.ID {
		return refuse(CodeUntrusted, "%s does not agree with %s.", TargetFile, ProvenanceFile)
	}
	return nil
}

// trust returns the counted signers. An envelope that no signer of the policy
// can confirm is unsigned; only the policy can accept that.
func (p *Policy) trust(provenance []byte, signed *envelope, now time.Time) ([]string, bool, error) {
	if signed == nil || len(p.Signers) == 0 {
		if p.Unsigned != "allow" {
			return nil, false, refuse(CodeUntrusted, "The handover is not signed, and the target policy requires a signature.")
		}
		return []string{}, false, nil
	}
	if !bytes.Equal(signed.Payload, provenance) {
		return nil, false, refuse(CodeUntrusted, "The signed statement differs from %s.", ProvenanceFile)
	}
	message := fmt.Appendf(nil, "DSSEv1 %d %s %d %s", len(signed.PayloadType), signed.PayloadType, len(signed.Payload), signed.Payload)
	names := []string{}
	for _, signer := range p.Signers {
		if !signer.counts(now) {
			continue
		}
		for _, signature := range signed.Signatures {
			if ed25519.Verify(signer.key, message, signature.Sig) {
				names = append(names, signer.Name)
				break
			}
		}
	}
	if required := p.requiredSigners(); len(names) < required {
		return nil, false, refuse(CodeUntrusted, "The handover has %d of %d required signatures of trusted signers.", len(names), required)
	}
	slices.SortFunc(names, strings.Compare)
	return names, true, nil
}
