package handover

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

func runnerOf(document map[string]any) map[string]any {
	return document["targets"].(map[string]any)["runner"].(map[string]any)
}

// changedResult is the example result with one change of its targets.
func changedResult(t *testing.T, change func(targets map[string]any)) []byte {
	t.Helper()
	result := object(t, exampleResult(t))
	change(result["targets"].(map[string]any))
	return encode(t, result)
}

// TH-024, TH-025: target.json meets the same rules, before it is compared.
func TestTheTargetsOfBothFilesAreChecked(t *testing.T) {
	for name, change := range map[string]func(endpoint map[string]any){
		"unknown credential": func(e map[string]any) { e["credential"] = "absent" },
		"secret":             func(e map[string]any) { e["user"] = "xoxb-123456" },
	} {
		files := forge(t, exampleResult(t), func(description, _ map[string]any) {
			change(runnerOf(description)["endpoints"].([]any)[0].(map[string]any))
		})
		if _, err := Verify(files, testPolicy(t, ""), clock); code(err) != CodeInvalid || !strings.Contains(err.Error(), TargetFile) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

// TH-027, TH-028: "unsigned: allow" does not excuse a wrong signature.
func TestAWrongSignatureIsNotAnUnsignedHandover(t *testing.T) {
	files, policy := forge(t, exampleResult(t), nil), testPolicy(t, "unsigned: allow\n")
	if verdict, err := Verify(files, policy, clock); err != nil || !verdict.Signed {
		t.Fatalf("signed %t, %v", verdict.Signed, err)
	}
	wrong := files
	wrong.Envelope = seal(t, append([]byte(" "), files.Provenance...))
	if _, err := Verify(wrong, policy, clock); code(err) != CodeUntrusted {
		t.Errorf("another payload: %v", err)
	}
	envelope := object(t, files.Envelope)
	envelope["signatures"] = []any{map[string]any{"sig": make([]byte, 64)}}
	wrong.Envelope = encode(t, envelope)
	if _, err := Verify(wrong, policy, clock); code(err) != CodeUntrusted {
		t.Errorf("no valid signature: %v", err)
	}
	wrong.Envelope = nil
	if verdict, err := Verify(wrong, policy, clock); err != nil || verdict.Signed {
		t.Errorf("no envelope: signed %t, %v", verdict.Signed, err)
	}
}

// TH-020: with two defects, the earlier check decides.
func TestTheFirstFailedCheckDecides(t *testing.T) {
	good := forge(t, exampleResult(t), nil)
	unsigned := good
	unsigned.Envelope = nil
	replace := func(old, changed string) *Policy {
		policy := testPolicy(t, "capabilities: [docker]\n")
		switch old {
		case "deployment":
			policy.Deployments = []string{changed}
		case "capability":
			policy.Capabilities = []string{changed}
		}
		return policy
	}
	late := clock.Add(100 * time.Hour)
	for _, c := range []struct {
		name   string
		files  Files
		policy *Policy
		now    time.Time
		want   string
	}{
		{"signature before deployment", unsigned, replace("deployment", "other"), clock, CodeUntrusted},
		{"deployment before age", good, replace("deployment", "other"), late, CodeDeployment},
		{"age before capability", good, replace("capability", "podman"), late, CodeAge},
		{"capability last", good, replace("capability", "podman"), clock, CodeCapability},
	} {
		if _, err := Verify(c.files, c.policy, c.now); code(err) != c.want {
			t.Errorf("%s: %v, want %s", c.name, err, c.want)
		}
	}
}

// TH-029: every required capability counts, at whichever target.
func TestEveryRequiredCapabilityIsOffered(t *testing.T) {
	files := forge(t, exampleResult(t), nil)
	for list, want := range map[string]string{"docker, kubernetes": "<nil>", "kubernetes": "<nil>", "docker, podman": CodeCapability} {
		if _, err := Verify(files, testPolicy(t, "capabilities: ["+list+"]\n"), clock); code(err) != want {
			t.Errorf("%s: %v, want %s", list, err, want)
		}
	}
}

// TH-022: every time of the handover must exist, and all text must be UTF-8.
func TestImpossibleTimesAndTextAreRefused(t *testing.T) {
	const impossible = "2026-02-30T20:00:00Z"
	statementRun := func(s map[string]any) map[string]any { return s["predicate"].(map[string]any)["run"].(map[string]any) }
	changes := map[string]func(d, s map[string]any){}
	for _, member := range []string{"appliedAt", "completedAt"} {
		changes["target "+member] = func(d, _ map[string]any) { d["run"].(map[string]any)[member] = impossible }
	}
	for _, member := range []string{"plannedAt", "appliedAt", "completedAt"} {
		changes["statement "+member] = func(_, s map[string]any) { statementRun(s)[member] = impossible }
	}
	for _, member := range []string{"startedAt", "finishedAt"} {
		changes["stage "+member] = func(_, s map[string]any) {
			stages := s["predicate"].(map[string]any)["stages"].([]any)
			stage := stages[len(stages)-1].(map[string]any)
			if _, known := stage[member]; !known {
				t.Fatalf("a stage has no %s: %v", member, stage)
			}
			stage[member] = impossible
		}
	}
	for name, change := range changes {
		if _, err := Verify(forge(t, exampleResult(t), change), testPolicy(t, ""), clock); code(err) != CodeInvalid {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := decodeJSON([]byte("{\"a\":\"\xff\"}")); err == nil {
		t.Error("a text that is not UTF-8 is accepted")
	}
}

// TH-025: every name and text of a target is searched, and ordinary names pass.
func TestSecretsAreFoundInEveryNameOfATarget(t *testing.T) {
	const token = "xoxb-123456"
	rename := func(members map[string]any, name string) {
		for old, value := range members {
			delete(members, old)
			members[name] = value
			return
		}
	}
	part := func(targets map[string]any, target string, names ...string) map[string]any {
		value := targets[target].(map[string]any)
		for _, name := range names {
			value = value[name].(map[string]any)
		}
		return value
	}
	endpoint := func(targets map[string]any, target string) map[string]any {
		return targets[target].(map[string]any)["endpoints"].([]any)[0].(map[string]any)
	}
	credential := func(name string) func(map[string]any) {
		return func(targets map[string]any) {
			rename(part(targets, "runner", "references", "credentials"), name)
			endpoint(targets, "runner")["credential"] = name
		}
	}
	for name, change := range map[string]func(map[string]any){
		"target":     func(m map[string]any) { m[token] = m["runner"]; delete(m, "runner") },
		"address":    func(m map[string]any) { endpoint(m, "runner")["address"] = token },
		"credential": credential(token),
		"API key":    credential("sk-" + strings.Repeat("a", 20)),
		"trust": func(m map[string]any) {
			rename(part(m, "runner", "references", "trust"), token)
			endpoint(m, "runner")["trust"] = token
		},
		"provider": func(m map[string]any) {
			rename(part(m, "cluster", "references", "providers"), token)
			for _, value := range part(m, "cluster", "references", "credentials") {
				value.(map[string]any)["provider"] = token
			}
		},
		"provider address": func(m map[string]any) {
			for _, value := range part(m, "cluster", "references", "providers") {
				value.(map[string]any)["address"] = "https://" + token + ".example.com"
			}
		},
	} {
		_, err := Verify(forge(t, changedResult(t, change), nil), testPolicy(t, ""), clock)
		if code(err) != CodeInvalid || !strings.Contains(err.Error(), "looks like a secret") || strings.Contains(err.Error(), token) {
			t.Errorf("%s: %v", name, err)
		}
	}
	for name, change := range map[string]func(d, s map[string]any){
		"deployment": func(d, s map[string]any) {
			name := "sk-" + strings.Repeat("a", 20)
			d["deployment"].(map[string]any)["name"] = name
			s["predicate"].(map[string]any)["deployment"].(map[string]any)["name"] = name
			d["uri"] = "ainfra://" + name + "/runs/" + d["run"].(map[string]any)["id"].(string)
		},
		"run ID": func(d, s map[string]any) {
			id := "ghp_" + strings.Repeat("a", 36)
			d["run"].(map[string]any)["id"] = id
			s["predicate"].(map[string]any)["run"].(map[string]any)["id"] = id
			d["uri"] = "ainfra://development/runs/" + id
		},
	} {
		_, err := Verify(forge(t, exampleResult(t), change), testPolicy(t, ""), clock)
		if code(err) != CodeInvalid || !strings.Contains(err.Error(), "looks like a secret") {
			t.Errorf("%s: %v", name, err)
		}
	}
	for _, name := range []string{"task-runner-production-east", "disk-encryption-key-production"} {
		if _, err := Verify(forge(t, changedResult(t, credential(name)), nil), testPolicy(t, ""), clock); err != nil {
			t.Errorf("%s: %v", name, err)
		}
	}
	if !looksSecret("eyJ" + strings.Repeat("a", 10) + "." + strings.Repeat("b", 10) + ".c") {
		t.Error("a JSON Web Token is not found")
	}
}

// TH-041, TH-042: limits that the schema does not express.
func TestThePolicyLimitsAreExact(t *testing.T) {
	valid := string(read(t, "examples/target-policy.yaml"))
	equal := valid + "    notBefore: 2026-01-01T00:00:00Z\n    notAfter: 2026-01-01T00:00:00Z\n"
	if _, err := ParsePolicy([]byte(equal)); code(err) != CodeInvalid || !strings.Contains(err.Error(), "notBefore") {
		t.Errorf("an empty period: %v", err)
	}
	// The last sign of the Base64 text has unused bits, so one key has several spellings.
	twice := valid + "  - name: other\n    publicKey: MCowBQYDK2VwAyEAU9B33ULPEvWghMwOPnafhNQvzNqu9UmkRqz6XNdq+8Z=\n"
	if _, err := ParsePolicy([]byte(twice)); code(err) != CodeInvalid || !strings.Contains(err.Error(), "twice") {
		t.Errorf("one key in two spellings: %v", err)
	}
	// A list of n texts has n+1 values.
	for count, accepted := range map[int]bool{maxPolicyNodes - 1: true, maxPolicyNodes: false} {
		if _, err := decodeYAML([]byte(strings.Repeat("- a\n", count))); (err == nil) != accepted {
			t.Errorf("%d values: %v", count+1, err)
		}
	}
	if maxPolicyNodes != 20000 || MaxPolicyBytes != 1<<20 || MaxFileBytes != 16<<20 {
		t.Error("a limit differs from target-handover@v1")
	}
}

type ownedFile struct {
	os.FileInfo
	owner uint32
}

func (f ownedFile) Sys() any { return &syscall.Stat_t{Uid: f.owner} }

// TH-040: the owner is the user or root, and the size is limited.
func TestThePolicyHasATrustedOwnerAndSize(t *testing.T) {
	directory := copyHandover(t)
	path := filepath.Join(filepath.Dir(directory), "policy.yaml")
	if err := os.WriteFile(path, bytes.Repeat([]byte("#"), MaxPolicyBytes), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := ReadPolicy(path, directory); err != nil {
		t.Errorf("a policy of 1 MiB: %v", err)
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	user := uint32(os.Geteuid())
	for owner, accepted := range map[uint32]bool{0: true, user: true, user + 1: false} {
		if err := onlyWritableByOwner(ownedFile{info, owner}); (err == nil) != accepted {
			t.Errorf("owner %d: %v", owner, err)
		}
	}
	if err := os.Truncate(path, MaxPolicyBytes+1); err != nil {
		t.Fatal(err)
	}
	if _, err := ReadPolicy(path, directory); code(err) != CodeInvalid {
		t.Errorf("a policy above 1 MiB: %v", err)
	}
}

// TH-021: a pipe in place of the directory is refused and does not block.
func TestAPipeIsNoHandoverDirectory(t *testing.T) {
	pipe := filepath.Join(t.TempDir(), "pipe")
	if err := syscall.Mkfifo(pipe, 0o600); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { _, err := ReadFiles(pipe); done <- err }()
	select {
	case err := <-done:
		if code(err) != CodeInvalid {
			t.Error(fmt.Sprint(err))
		}
	case <-time.After(5 * time.Second):
		t.Fatal("reading a pipe blocks")
	}
}
