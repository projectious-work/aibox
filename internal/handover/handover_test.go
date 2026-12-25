package handover

import (
	"bytes"
	"crypto/ed25519"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/pelletier/go-toml/v2"
)

const contract = "../../docs/specs/target-handover/v1/fixtures/ainfra"

// clock is the time that the cases of ainfra are written for.
var clock = time.Date(2026, 12, 24, 21, 0, 0, 0, time.UTC)

// producerCodes maps the codes of ainfra to those of aibox (interfaces.json producerCodes).
var producerCodes = map[string]string{"AINFRA-E7010": CodeInvalid, "AINFRA-E7011": CodeUntrusted,
	"AINFRA-E7012": CodeAge, "AINFRA-E7013": CodeDeployment, "AINFRA-E7014": CodeCapability}

func read(t *testing.T, parts ...string) []byte {
	t.Helper()
	contents, err := os.ReadFile(filepath.Join(append([]string{contract}, parts...)...))
	if err != nil {
		t.Fatal(err)
	}
	return contents
}

func code(err error) string {
	var refusal *Failure
	if errors.As(err, &refusal) {
		return refusal.Code
	}
	return fmt.Sprint(err)
}

// The vendored contract is what ainfra froze, and the embedded schemas are the vendored ones.
func TestTheContractOfAinfraIsUnchanged(t *testing.T) {
	frozen := map[string]string{}
	for line := range strings.Lines(string(read(t, "AINFRA-FREEZE.sha256"))) {
		sum, name, _ := strings.Cut(strings.TrimSpace(line), "  ")
		frozen[name] = sum
	}
	seen := 0
	err := filepath.WalkDir(contract, func(path string, entry os.DirEntry, err error) error {
		if err != nil || entry.IsDir() || entry.Name() == "AINFRA-FREEZE.sha256" {
			return err
		}
		name, _ := filepath.Rel(contract, path)
		if contents := read(t, name); frozen[name] != digest(contents) {
			t.Errorf("%s differs from target-handover@v1 of ainfra", name)
		}
		seen++
		return nil
	})
	if err != nil || seen < 60 {
		t.Fatalf("%d files, %v", seen, err)
	}
	embedded, _ := schemaFiles.ReadDir("schemas")
	if len(embedded) != 5 {
		t.Fatalf("%d schemas are embedded", len(embedded))
	}
	for _, entry := range embedded {
		product, _ := schemaFiles.ReadFile("schemas/" + entry.Name())
		if !bytes.Equal(product, read(t, "schemas", entry.Name())) {
			t.Errorf("the embedded %s differs from the contract", entry.Name())
		}
	}
	provenance, _ := schemaFiles.ReadFile("schemas/deployment-provenance.schema.json")
	if !bytes.Contains(provenance, []byte(inputPathPattern)) {
		t.Error("the pattern that Go cannot compile is no longer in the schema")
	}
}

func TestEveryCaseOfAinfraGivesItsDecision(t *testing.T) {
	var catalog struct {
		Case []struct {
			Handover, Policy, Expect string
			Signers                  []string
		}
	}
	if err := toml.Unmarshal(read(t, "interfaces.toml"), &catalog); err != nil {
		t.Fatal(err)
	}
	if len(catalog.Case) != 16 {
		t.Fatalf("%d cases, want 16", len(catalog.Case))
	}
	for _, c := range catalog.Case {
		t.Run(c.Handover+"/"+c.Policy, func(t *testing.T) {
			directory := filepath.Join(contract, "fixtures/handover", c.Handover)
			if c.Handover == "examples" {
				directory = filepath.Join(contract, "examples/handover")
			}
			files, err := ReadFiles(directory)
			if err != nil {
				t.Fatal(err)
			}
			policy, err := ParsePolicy(read(t, "fixtures/policies", c.Policy+".yaml"))
			if err != nil {
				t.Fatal(err)
			}
			verdict, err := Verify(files, policy, clock)
			if want, refused := producerCodes[c.Expect]; refused {
				if code(err) != want {
					t.Fatalf("%v, want %s", err, want)
				}
				return
			}
			if err != nil || verdict.Signed != (c.Expect == "signed") || !slices.Equal(verdict.Signers, c.Signers) {
				t.Fatalf("signed %t by %v, %v; want %s by %v", verdict.Signed, verdict.Signers, err, c.Expect, c.Signers)
			}
		})
	}
}

var testKey = ed25519.NewKeyFromSeed(bytes.Repeat([]byte{7}, ed25519.SeedSize))

func testPolicy(t *testing.T, extra string) *Policy {
	t.Helper()
	der, err := x509.MarshalPKIXPublicKey(testKey.Public())
	if err != nil {
		t.Fatal(err)
	}
	policy, err := ParsePolicy(fmt.Appendf(nil, "apiVersion: ainfra.projectious.work/v1\nkind: TargetPolicy\ndeployments: [development]\nmaximumAge: 2h\nsigners:\n  - name: tester\n    publicKey: %s\n%s",
		base64.StdEncoding.EncodeToString(der), extra))
	if err != nil {
		t.Fatal(err)
	}
	return policy
}

func object(t *testing.T, contents []byte) map[string]any {
	t.Helper()
	var value map[string]any
	if err := json.Unmarshal(contents, &value); err != nil {
		t.Fatal(err)
	}
	return value
}

func encode(t *testing.T, value any) []byte {
	t.Helper()
	contents, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return contents
}

// forge builds a handover whose digests and signature are right for any
// result, target description and statement, so that only the change is wrong.
func forge(t *testing.T, result []byte, change func(description, statement map[string]any)) Files {
	t.Helper()
	description, statement := object(t, read(t, "examples/handover", TargetFile)), object(t, read(t, "examples/handover", ProvenanceFile))
	if targets, ok := object(t, result)["targets"]; ok {
		description["targets"] = targets
	}
	description["result"].(map[string]any)["digest"] = "sha256:" + digest(result)
	if change != nil {
		change(description, statement)
	}
	files := Files{Result: result, Target: encode(t, description)}
	for i, contents := range [][]byte{files.Result, files.Target} {
		statement["subject"].([]any)[i].(map[string]any)["digest"] = map[string]any{"sha256": digest(contents)}
	}
	files.Provenance = encode(t, statement)
	files.Envelope = seal(t, files.Provenance)
	return files
}

func seal(t *testing.T, payload []byte) []byte {
	t.Helper()
	const kind = "application/vnd.in-toto+json"
	message := fmt.Appendf(nil, "DSSEv1 %d %s %d %s", len(kind), kind, len(payload), payload)
	return encode(t, map[string]any{"payloadType": kind, "payload": payload,
		"signatures": []any{map[string]any{"sig": ed25519.Sign(testKey, message)}}})
}

func exampleResult(t *testing.T) []byte { return read(t, "examples/handover", ResultFile) }

func TestAForgedHandoverIsAcceptedOnlyWhenItIsRight(t *testing.T) {
	if _, err := Verify(forge(t, exampleResult(t), nil), testPolicy(t, ""), clock); err != nil {
		t.Fatal(err)
	}
	run := func(m map[string]any) map[string]any { return m["run"].(map[string]any) }
	predicate := func(m map[string]any) map[string]any { return m["predicate"].(map[string]any) }
	for name, c := range map[string]struct {
		change func(description, statement map[string]any)
		want   string
	}{
		"other run":        {func(d, _ map[string]any) { run(d)["id"] = "20261224T200000Z-ffffffffffffffff" }, CodeUntrusted},
		"other completion": {func(d, _ map[string]any) { run(d)["completedAt"] = "2026-12-24T20:10:00Z" }, CodeUntrusted},
		"other apply time": {func(d, _ map[string]any) { run(d)["appliedAt"] = "2026-12-24T20:06:00Z" }, CodeUntrusted},
		"other deployment": {func(d, _ map[string]any) { d["deployment"].(map[string]any)["name"] = "production" }, CodeUntrusted},
		"other manifest": {func(d, _ map[string]any) {
			d["deployment"].(map[string]any)["digest"] = "sha256:" + strings.Repeat("0", 64)
		}, CodeUntrusted},
		"other result digest": {func(d, _ map[string]any) {
			d["result"].(map[string]any)["digest"] = "sha256:" + strings.Repeat("0", 64)
		}, CodeUntrusted},
		"other address": {func(d, _ map[string]any) { d["uri"] = "ainfra://development/runs/20261224T200000Z-ffffffffffffffff" }, CodeUntrusted},
		"other targets": {func(d, _ map[string]any) {
			d["targets"].(map[string]any)["runner"].(map[string]any)["endpoints"].([]any)[0].(map[string]any)["address"] = "10.42.0.66"
		}, CodeUntrusted},
		"unknown member":   {func(d, _ map[string]any) { d["note"] = "x" }, CodeInvalid},
		"other letters":    {func(d, _ map[string]any) { d["URI"] = d["uri"]; delete(d, "uri") }, CodeInvalid},
		"impossible time":  {func(_, s map[string]any) { run(predicate(s))["plannedAt"] = "2026-02-30T20:00:00Z" }, CodeInvalid},
		"input above":      {func(_, s map[string]any) { setInput(s, "a/../../b") }, CodeInvalid},
		"absolute input":   {func(_, s map[string]any) { setInput(s, "/etc/passwd") }, CodeInvalid},
		"failed run":       {func(_, s map[string]any) { run(predicate(s))["state"] = "failed" }, CodeInvalid},
		"other predicate":  {func(_, s map[string]any) { s["predicateType"] = "https://example.com/v1" }, CodeInvalid},
		"allowed dot name": {func(_, s map[string]any) { setInput(s, "a/..b/c") }, "<nil>"},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := Verify(forge(t, exampleResult(t), c.change), testPolicy(t, ""), clock); code(err) != c.want {
				t.Fatalf("%v, want %s", err, c.want)
			}
		})
	}
}

func setInput(statement map[string]any, path string) {
	statement["predicate"].(map[string]any)["inputs"].([]any)[0].(map[string]any)["path"] = path
}

func TestInvalidResultsAreRefusedEvenWhenSigned(t *testing.T) {
	for _, pattern := range []string{"fixtures/invalid/result-*.json", "fixtures/refused/result-*.json"} {
		paths, _ := filepath.Glob(filepath.Join(contract, pattern))
		if len(paths) < 7 {
			t.Fatalf("%s: %d files", pattern, len(paths))
		}
		for _, path := range paths {
			result, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := Verify(forge(t, result, nil), testPolicy(t, ""), clock); code(err) != CodeInvalid || !strings.Contains(err.Error(), ResultFile) {
				t.Errorf("%s: %v", filepath.Base(path), err)
			}
		}
	}
	unused := object(t, exampleResult(t))
	references := unused["targets"].(map[string]any)["cluster"].(map[string]any)["references"].(map[string]any)
	delete(references["credentials"].(map[string]any)["cluster-admin"].(map[string]any), "provider")
	if _, err := Verify(forge(t, encode(t, unused), nil), testPolicy(t, ""), clock); code(err) != CodeInvalid {
		t.Errorf("an unused provider: %v", err)
	}
	version1 := []byte(`{"schema_version":"1","hosts":{"a":{"groups":["g"],"connection":{"type":"local"}}}}`)
	if _, err := Verify(forge(t, version1, nil), testPolicy(t, ""), clock); code(err) != CodeInvalid {
		t.Errorf("a result without targets: %v", err)
	}
}

func TestSecretShapedTargetsAreRefusedWithoutAnEcho(t *testing.T) {
	for _, secret := range []string{"AKIA" + strings.Repeat("A", 16), "ghp_" + strings.Repeat("a", 36), "xoxb-123456"} {
		result := bytes.ReplaceAll(exampleResult(t), []byte(`"deployer"`), []byte(`"`+secret+`"`))
		_, err := Verify(forge(t, result, nil), testPolicy(t, ""), clock)
		if code(err) != CodeInvalid || strings.Contains(err.Error(), secret) || !strings.Contains(err.Error(), "secret") {
			t.Errorf("%s: %v", secret, err)
		}
	}
}

func TestDocumentsAreReadStrictly(t *testing.T) {
	good := forge(t, exampleResult(t), nil)
	for name, change := range map[string]func(*Files){
		"duplicate member": func(f *Files) {
			f.Target = bytes.Replace(f.Target, []byte(`{`), []byte(`{"apiVersion":"ainfra.target/v1",`), 1)
		},
		"escaped duplicate": func(f *Files) {
			f.Target = bytes.Replace(f.Target, []byte(`{`), []byte(`{"\u0061piVersion":"ainfra.target/v1",`), 1)
		},
		"trailing data": func(f *Files) { f.Provenance = append(slices.Clone(f.Provenance), "{}"...) },
		"not UTF-8":     func(f *Files) { f.Target = append([]byte{0xff}, f.Target...) },
		"empty":         func(f *Files) { f.Result = []byte{} },
		"no array":      func(f *Files) { f.Result = []byte(`[]`) },
		"bad payload": func(f *Files) {
			f.Envelope = []byte(`{"payloadType":"application/vnd.in-toto+json","payload":"abcde","signatures":[{"sig":"abcd"}]}`)
		},
		"no signatures": func(f *Files) {
			f.Envelope = []byte(`{"payloadType":"application/vnd.in-toto+json","payload":"abcd","signatures":[]}`)
		},
		"other envelope": func(f *Files) {
			f.Envelope = bytes.Replace(f.Envelope, []byte("in-toto+json"), []byte("other+json"), 1)
		},
	} {
		files := good
		change(&files)
		if _, err := Verify(files, testPolicy(t, ""), clock); code(err) != CodeInvalid {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func TestTheTimeLimitsAreExact(t *testing.T) {
	completed := time.Date(2026, 12, 24, 20, 9, 0, 0, time.UTC)
	files, policy := forge(t, exampleResult(t), nil), testPolicy(t, "")
	for offset, want := range map[time.Duration]string{2 * time.Hour: "<nil>", 2*time.Hour + 1: CodeAge, -5 * time.Minute: "<nil>", -5*time.Minute - 1: CodeAge} {
		if _, err := Verify(files, policy, completed.Add(offset)); code(err) != want {
			t.Errorf("%s: %v, want %s", offset, err, want)
		}
	}
	limits := "    notBefore: 2026-12-24T20:30:00Z\n    notAfter: \"2026-12-24T21:00:00Z\"\n"
	policy = testPolicy(t, limits)
	for at, want := range map[string]string{"2026-12-24T20:29:59Z": CodeUntrusted, "2026-12-24T20:30:00Z": "<nil>", "2026-12-24T21:00:00Z": "<nil>", "2026-12-24T21:00:01Z": CodeUntrusted} {
		now, _ := time.Parse(time.RFC3339, at)
		if _, err := Verify(files, policy, now); code(err) != want {
			t.Errorf("%s: %v, want %s", at, err, want)
		}
	}
}

func TestInvalidPoliciesAreRefused(t *testing.T) {
	valid := string(read(t, "examples/target-policy.yaml"))
	policies := map[string]string{
		"threshold": valid + "threshold: 2\n", "null": valid + "capabilities:\n", "two documents": valid + "---\n" + valid,
		"duplicate member": valid + "kind: TargetPolicy\n", "not a map": "- a\n", "empty": "", "no text": "\x00",
		"threshold without signers": "apiVersion: ainfra.projectious.work/v1\nkind: TargetPolicy\ndeployments: [a1]\nmaximumAge: 1h\nunsigned: allow\nthreshold: 1\n",
	}
	signer := valid[strings.Index(valid, "  - name:"):]
	policies["double key"] = valid + strings.Replace(signer, "platform-team", "other-team", 1)
	otherKey, err := x509.MarshalPKIXPublicKey(testKey.Public())
	if err != nil {
		t.Fatal(err)
	}
	policies["double name"] = valid + "  - name: platform-team\n    publicKey: " + base64.StdEncoding.EncodeToString(otherKey) + "\n"
	// Without the limit, these aliases expand to 10^12 values.
	var bomb strings.Builder
	bomb.WriteString("a0: &a0 [x]\n")
	for level := 1; level <= 12; level++ {
		fmt.Fprintf(&bomb, "a%d: &a%d [%s]\n", level, level, strings.TrimSuffix(strings.Repeat(fmt.Sprintf("*a%d,", level-1), 10), ","))
	}
	policies["aliases"] = bomb.String()
	policies["reversed period"] = valid + "    notBefore: 2027-01-01T00:00:00Z\n    notAfter: 2026-01-01T00:00:00Z\n"
	policies["impossible time"] = valid + "    notAfter: 2026-13-01T00:00:00Z\n"
	paths, _ := filepath.Glob(filepath.Join(contract, "fixtures/invalid/policy-*.yaml"))
	if len(paths) != 3 {
		t.Fatalf("%d invalid policies", len(paths))
	}
	for _, path := range paths {
		contents, _ := os.ReadFile(path)
		policies[filepath.Base(path)] = string(contents)
	}
	for name, contents := range policies {
		if _, err := ParsePolicy([]byte(contents)); code(err) != CodeInvalid {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := ParsePolicy([]byte(valid)); err != nil {
		t.Error(err)
	}
}

func copyHandover(t *testing.T) string {
	t.Helper()
	directory := filepath.Join(t.TempDir(), "handover")
	if err := os.CopyFS(directory, os.DirFS(filepath.Join(contract, "examples/handover"))); err != nil {
		t.Fatal(err)
	}
	return directory
}

func TestOnlyTheFilesOfAHandoverAreRead(t *testing.T) {
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	for name, change := range map[string]func(directory string){
		"additional file": func(d string) { must(os.WriteFile(filepath.Join(d, "README"), nil, 0o600)) },
		"missing file":    func(d string) { must(os.Remove(filepath.Join(d, TargetFile))) },
		"link": func(d string) {
			must(os.Rename(filepath.Join(d, TargetFile), filepath.Join(d, "..", "t")))
			must(os.Symlink("../t", filepath.Join(d, TargetFile)))
		},
		"folder": func(d string) {
			must(os.Remove(filepath.Join(d, EnvelopeFile)))
			must(os.Mkdir(filepath.Join(d, EnvelopeFile), 0o700))
		},
		"pipe": func(d string) {
			must(os.Remove(filepath.Join(d, EnvelopeFile)))
			must(syscall.Mkfifo(filepath.Join(d, EnvelopeFile), 0o600))
		},
		"too large": func(d string) { must(os.Truncate(filepath.Join(d, ResultFile), MaxFileBytes+1)) },
		"absent":    func(d string) { must(os.RemoveAll(d)) },
	} {
		directory := copyHandover(t)
		change(directory)
		if _, err := ReadFiles(directory); code(err) != CodeInvalid {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func TestThePolicyFileMustBeControlledByItsUser(t *testing.T) {
	directory := copyHandover(t)
	base := filepath.Dir(directory)
	policy := filepath.Join(base, "policy.yaml")
	if err := os.WriteFile(policy, read(t, "examples/target-policy.yaml"), 0o600); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(base, "link.yaml")
	if err := os.Symlink(policy, link); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{policy, link} {
		if _, err := ReadPolicy(path, directory); err != nil {
			t.Errorf("%s: %v", path, err)
		}
	}
	inside, alias := filepath.Join(directory, "policy.yaml"), filepath.Join(base, "alias")
	if err := errors.Join(os.Link(policy, inside), os.Symlink(directory, alias), os.Symlink(inside, filepath.Join(base, "in.yaml"))); err != nil {
		t.Fatal(err)
	}
	for _, c := range [][2]string{{inside, directory}, {inside, alias}, {filepath.Join(base, "in.yaml"), alias}, {base, directory}, {filepath.Join(base, "none"), directory}} {
		if _, err := ReadPolicy(c[0], c[1]); code(err) != CodeInvalid {
			t.Errorf("%v: %v", c, err)
		}
	}
	for _, mode := range []os.FileMode{0o620, 0o602} {
		if err := os.Chmod(policy, mode); err != nil {
			t.Fatal(err)
		}
		if _, err := ReadPolicy(policy, directory); code(err) != CodeInvalid {
			t.Errorf("mode %o: %v", mode, err)
		}
	}
}
