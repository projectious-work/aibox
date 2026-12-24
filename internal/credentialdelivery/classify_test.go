package credentialdelivery

import (
	"encoding/json"
	"fmt"
	"os"
	"reflect"
	"regexp"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/redact"
	"github.com/projectious-work/aibox/internal/schematest"
)

func fixture(t *testing.T, name string) []byte {
	t.Helper()
	contents, err := os.ReadFile(schematest.CredentialTransferPath("fixtures/" + name))
	if err != nil {
		t.Fatal(err)
	}
	return contents
}

func golden(t *testing.T, name string) []contract.CredentialEntry {
	t.Helper()
	var entries []contract.CredentialEntry
	decoder := json.NewDecoder(strings.NewReader(string(fixture(t, name))))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&entries); err != nil {
		t.Fatal(err)
	}
	return entries
}

func classify(t *testing.T, declaration string) ([]contract.CredentialEntry, bool) {
	t.Helper()
	entries, truncated, err := Classify([]byte(declaration), redact.New(nil, "").Secrets)
	if err != nil {
		t.Fatal(err)
	}
	return entries, truncated
}

func sameEntries(t *testing.T, got, want []contract.CredentialEntry) {
	t.Helper()
	if reflect.DeepEqual(got, want) {
		return
	}
	for index := 0; index < len(got) || index < len(want); index++ {
		var g, w any
		if index < len(got) {
			g = got[index]
		}
		if index < len(want) {
			w = want[index]
		}
		if !reflect.DeepEqual(g, w) {
			t.Fatalf("entry %d differs:\n got  %+v\n want %+v\n(%d got, %d want)", index, g, w, len(got), len(want))
		}
	}
}

func validateEntries(t *testing.T, entries []contract.CredentialEntry) {
	t.Helper()
	schema, err := schematest.LoadCredentialDelivery()
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(entries)
	if err != nil {
		t.Fatal(err)
	}
	if err := schema.Validate(encoded); err != nil {
		t.Fatalf("%v: %s", err, encoded)
	}
}

func TestClassificationGolden(t *testing.T) {
	// CT-096: one case per rule, every kind, byte for byte.
	entries, truncated := classify(t, string(fixture(t, "classification/devcontainer.json")))
	want := golden(t, "classification/expected.json")
	sameEntries(t, entries, want)
	if truncated {
		t.Fatal("the golden has fewer than 256 entries")
	}
	validateEntries(t, entries)
	encoded, _ := json.MarshalIndent(entries, "", "  ")
	expected := strings.TrimSpace(string(fixture(t, "classification/expected.json")))
	if string(encoded) != expected {
		t.Fatalf("serialization differs from the golden file")
	}
	kinds := map[string]bool{}
	for _, entry := range entries {
		kinds[entry.Kind] = true
	}
	for _, kind := range Kinds {
		if !kinds[kind] {
			t.Errorf("classification fixture exercises no %s", kind)
		}
	}
}

func TestExamplesGolden(t *testing.T) {
	// CT-094: each example yields exactly its golden.
	for _, name := range []string{"credential-file-bind", "credential-agent", "credential-env", "credential-sops"} {
		t.Run(name, func(t *testing.T) {
			entries, _ := classify(t, string(fixture(t, "examples/"+name+".devcontainer.json")))
			sameEntries(t, entries, golden(t, "examples/"+name+".expected.json"))
			validateEntries(t, entries)
		})
	}
}

func TestMaliciousProjectGolden(t *testing.T) {
	// CT-036, J-CT-06.
	entries, _ := classify(t, string(fixture(t, "malicious-project/.devcontainer/devcontainer.json")))
	sameEntries(t, entries, golden(t, "credential-delivery/malicious-project.expected.json"))
	for _, entry := range entries {
		if entry.Class != "sensitive" {
			t.Fatalf("%+v is not sensitive", entry)
		}
	}
}

func TestCanaryProjectGolden(t *testing.T) {
	// J-CT-05: tokens @@CANARY_n@@ become AIBOX-CANARY- and 32 times the digit n.
	declaration := string(fixture(t, "canary-project/.devcontainer/devcontainer.json"))
	for n := 1; n <= 8; n++ {
		declaration = strings.ReplaceAll(declaration, fmt.Sprintf("@@CANARY_%d@@", n), "AIBOX-CANARY-"+strings.Repeat(fmt.Sprint(n), 32))
	}
	entries, _ := classify(t, declaration)
	sameEntries(t, entries, golden(t, "canary-project/expected.json"))
	encoded, _ := json.Marshal(entries)
	if strings.Contains(string(encoded), "AIBOX-CANARY") {
		t.Fatalf("a canary reached the result: %s", encoded)
	}
}

func TestInvalidEntriesFailTheSchema(t *testing.T) {
	var entries []json.RawMessage
	if err := json.Unmarshal(fixture(t, "credential-delivery/invalid-entries.json"), &entries); err != nil {
		t.Fatal(err)
	}
	schema, err := schematest.LoadCredentialDelivery()
	if err != nil {
		t.Fatal(err)
	}
	for index, entry := range entries {
		if err := schema.Validate([]byte("[" + string(entry) + "]")); err == nil {
			t.Errorf("invalid entry %d passes the schema: %s", index, entry)
		}
	}
}

func TestOverflowKeepsTheFirst256(t *testing.T) {
	// CT-098.
	var servers strings.Builder
	for index := 0; index < 300; index++ {
		if index > 0 {
			servers.WriteString(",")
		}
		fmt.Fprintf(&servers, `"type=bind,source=/srv/%d,target=/t/%d"`, index, index)
	}
	entries, truncated := classify(t, `{"mounts":[`+servers.String()+`]}`)
	if len(entries) != 256 || !truncated || entries[255].Input != "/mounts/255" {
		t.Fatalf("%d entries, truncated %v", len(entries), truncated)
	}
	validateEntries(t, entries)
	entries, truncated = classify(t, `{"mounts":["type=bind,source=/a,target=/b"]}`)
	if len(entries) != 1 || truncated {
		t.Fatalf("%d entries, truncated %v", len(entries), truncated)
	}
	exact := strings.Repeat(`"type=bind,source=/a,target=/b",`, 255) + `"type=bind,source=/a,target=/b"`
	if entries, truncated = classify(t, `{"mounts":[`+exact+`]}`); len(entries) != 256 || truncated {
		t.Fatalf("exactly 256 entries are not truncated: %d %v", len(entries), truncated)
	}
}

func TestEmptyDeclarationHasNoEntries(t *testing.T) {
	entries, truncated := classify(t, `{"name":"x","image":"debian"}`)
	if entries == nil || len(entries) != 0 || truncated {
		t.Fatalf("%#v %v", entries, truncated)
	}
}

func TestInputPointerIsEscaped(t *testing.T) {
	// CT-099: ~ as ~0 and / as ~1.
	entries, _ := classify(t, `{"containerEnv":{"A/B~C":"x"},"features":{"ghcr.io/a/b:1":{"o/p":"${localEnv:X}"}}}`)
	if len(entries) != 3 || entries[0].Input != "/containerEnv/A~1B~0C" || entries[1].Input != "/features/ghcr.io~1a~1b:1" ||
		entries[2].Input != "/features/ghcr.io~1a~1b:1/o~1p" {
		t.Fatalf("%+v", entries)
	}
}

func TestFieldsAreRedactedAndCut(t *testing.T) {
	// CT-099 and fieldRules: redact, then cut to 509 plus "..." beyond 512
	// (253 plus "..." beyond 256 for input).
	token := "ghp_0123456789abcdefghijklmnopqrstuvwxyz"
	entries, _ := classify(t, `{"containerEnv":{"`+token+`":"x"}}`)
	if len(entries) != 1 || strings.Contains(entries[0].Target, "ghp_") || strings.Contains(entries[0].Input, "ghp_") ||
		entries[0].Target != "[redacted]" {
		t.Fatalf("%+v", entries)
	}
	long := strings.Repeat("a", 600)
	entries, _ = classify(t, `{"containerEnv":{"`+long+`":"x"}}`)
	if len(entries[0].Target) != 512 || !strings.HasSuffix(entries[0].Target, "...") || len([]rune(entries[0].Input)) != 256 ||
		!strings.HasSuffix(entries[0].Input, "...") {
		t.Fatalf("%d %d", len(entries[0].Target), len(entries[0].Input))
	}
	validateEntries(t, entries)
	exact := strings.Repeat("b", 512)
	entries, _ = classify(t, `{"containerEnv":{"`+exact+`":"x"}}`)
	if entries[0].Target != exact {
		t.Fatal("a 512 character target is not cut")
	}
	secret := redact.New([]string{"MY_TOKEN=correct-horse-battery"}, "")
	entries, _, err := Classify([]byte(`{"containerEnv":{"correct-horse-battery":"x"}}`), secret.Secrets)
	if err != nil || entries[0].Target != "[redacted]" {
		t.Fatalf("%+v %v", entries, err)
	}
}

func TestNoValueSourcePathOrSecretIDIsReported(t *testing.T) {
	// neverReported.
	declaration := `{
	  "mounts":["type=bind,source=/home/u/private-source,target=/run/secrets/x,readonly"],
	  "containerEnv":{"A":"value-LITERAL-1234567890abcdefgh"},
	  "runArgs":["--env-file","/srv/envfile-path","-e","N=value-in-run-args-99"],
	  "build":{"options":["--secret","id=secret-id-77,src=/srv/secret-src"]},
	  "features":{"f":{"token":"feature-secret-value-0000000000"}}
	}`
	entries, _ := classify(t, declaration)
	encoded, _ := json.Marshal(entries)
	for _, leak := range []string{"private-source", "value-LITERAL", "envfile-path", "value-in-run-args", "secret-id-77", "secret-src", "feature-secret-value", "/home/u"} {
		if strings.Contains(string(encoded), leak) {
			t.Fatalf("%q reached the result: %s", leak, encoded)
		}
	}
}

func TestWrongTypedContainersProduceNoEntry(t *testing.T) {
	// J-CT-06 (c): a container member that is not an array or object produces no
	// entry and the run still succeeds; the native tool rejects it and no element
	// exists. Scope members themselves (privileged, workspaceMount) are different:
	// see TestWrongTypedScopeMembersAreUnrecognized.
	entries, _ := classify(t, `{
	  "mounts":"type=bind,source=/a,target=/b",
	  "containerEnv":["x"],
	  "runArgs":"--init",
	  "capAdd":"X",
	  "features":["a"],
	  "build":{"args":["x"],"options":"x"}
	}`)
	if len(entries) != 0 {
		t.Fatalf("%+v", entries)
	}
	if entries, _ = classify(t, `{"build":5,"securityOpt":{"a":1},"privileged":false}`); len(entries) != 0 {
		t.Fatalf("%+v", entries)
	}
}

func TestWrongTypedScopeMembersAreUnrecognized(t *testing.T) {
	// B-2, defaultRule: privileged and workspaceMount are scope members.
	for _, declaration := range []string{`{"privileged":"true"}`, `{"privileged":1}`, `{"workspaceMount":5}`, `{"workspaceMount":["x"]}`} {
		entries, _ := classify(t, declaration)
		if len(entries) != 1 || entries[0].Kind != "unrecognized" || entries[0].Class != "sensitive" {
			t.Fatalf("%s: %+v", declaration, entries)
		}
		validateEntries(t, entries)
	}
}

func TestAmbiguousMountKeysAreUnrecognized(t *testing.T) {
	// B-1: the engine takes the last of a repeated key, so a repeated key or two
	// aliases of one key leave the mount unrecognized, never ordinary.
	for _, spec := range []string{
		"type=volume,source=v,target=/a,type=bind,source=/home/u/.ssh",
		"type=bind,source=${localWorkspaceFolder}/a,source=/var/run/docker.sock,target=/w",
		"source=${localWorkspaceFolder},src=/home/u,type=bind,target=/w",
		"type=bind,source=/a,target=/b,dst=/c",
		"type=bind,source=/a,target=/b,target=/c",
		"type=bind,source=/a,target=/b,readonly,ro=false",
	} {
		for _, declaration := range []string{`{"mounts":["` + spec + `"]}`, `{"workspaceMount":"` + spec + `"}`, `{"runArgs":["--mount","` + spec + `"]}`} {
			entries, _ := classify(t, declaration)
			if len(entries) != 1 || entries[0].Kind != "unrecognized" || entries[0].Class != "sensitive" {
				t.Fatalf("%s: %+v", declaration, entries)
			}
		}
	}
	entries, _ := classify(t, `{"mounts":["type=volume,source=v,target=/a,volume-opt=a=b,volume-opt=c=d"]}`)
	if len(entries) != 1 || entries[0].Kind != "named_volume_mount" || entries[0].Class != "sensitive" {
		t.Fatalf("%+v", entries)
	}
}

func TestUnparsableElementsAreUnrecognized(t *testing.T) {
	// defaultRule: an element that no rule accepts is unrecognized and sensitive.
	entries, _ := classify(t, `{"mounts":[5,null,[],"not a mount",{"type":"bind","extra":1}],"containerEnv":{"A":5},"runArgs":[1,{}]}`)
	if len(entries) != 8 {
		t.Fatalf("%d %+v", len(entries), entries)
	}
	for _, entry := range entries {
		if entry.Kind != "unrecognized" || entry.Class != "sensitive" {
			t.Fatalf("%+v", entry)
		}
	}
	validateEntries(t, entries)
}

func TestEmptyNamesStaySchemaValid(t *testing.T) {
	entries, _ := classify(t, `{"containerEnv":{"":"x"},"mounts":["type=bind,source=/a"],"runArgs":["-v",""],"features":{"":{}}}`)
	validateEntries(t, entries)
	for _, entry := range entries {
		if entry.Target == "" {
			t.Fatalf("%+v", entry)
		}
	}
}

func TestDocumentOrderAndComments(t *testing.T) {
	// order: document order of the member; JSONC comments and trailing commas.
	entries, _ := classify(t, "{\n// c\n\"mounts\":[\"type=volume,source=h,target=/h\",],\n\"initializeCommand\":\"x\", /* b */ \"privileged\":true,\n}")
	if len(entries) != 3 || entries[0].Kind != "named_volume_mount" || entries[1].Kind != "host_hook" || entries[2].Kind != "privileged" {
		t.Fatalf("%+v", entries)
	}
}

func TestNotJSONObjectGivesNoEntry(t *testing.T) {
	// wrongTypes.neverCrashes: a document that is not an object gives no entry.
	for _, scalar := range []string{`[]`, `"x"`, `5`, `null`, `[{"mounts":["type=bind,source=/etc,target=/x"]}]`} {
		if entries, truncated, err := Classify([]byte(scalar), nil); err != nil || len(entries) != 0 || truncated {
			t.Errorf("%q: %v %v %v", scalar, entries, truncated, err)
		}
	}
	for _, bad := range []string{`{`, ``} {
		if _, _, err := Classify([]byte(bad), nil); err == nil {
			t.Errorf("%q accepted", bad)
		}
	}
}

func TestRuleTable(t *testing.T) {
	// One focused case per rule and reading, beside the golden.
	type want struct{ kind, class, form, target, access string }
	mount := func(spec string) string {
		b, _ := json.Marshal(map[string]any{"mounts": []string{spec}})
		return string(b)
	}
	run := func(args ...string) string { b, _ := json.Marshal(map[string]any{"runArgs": args}); return string(b) }
	cases := []struct {
		name, declaration string
		want              []want
	}{
		{"bare .ssh relative", mount("type=bind,source=.ssh,target=/x"), []want{{"broad_bind_mount", "sensitive", "relative_path", "/x", "read_write"}}},
		{"trailing slash broad", mount("type=bind,source=/etc/,target=/x,ro"), []want{{"broad_bind_mount", "sensitive", "absolute_path", "/x", "read_only"}}},
		{"src alias and dst alias", mount("type=bind,src=${localWorkspaceFolder}/data,dst=/data"), []want{{"bind_mount", "ordinary", "workspace_relative", "/data", "read_write"}}},
		{"readonly=false", mount("type=bind,source=/srv/a,target=/a,readonly=false"), []want{{"bind_mount", "sensitive", "absolute_path", "/a", "read_write"}}},
		{"comma inside a reference is rule 1 in v2", mount("type=bind,source=${localEnv:A,B},target=/a"), []want{{"unrecognized", "sensitive", "none", "mounts", "not_applicable"}}},
		{"volume driver", mount("type=volume,source=v,target=/v,volume-driver=local"), []want{{"named_volume_mount", "sensitive", "volume_name", "/v", "read_write"}}},
		{"mount object wrong type", `{"mounts":[{"type":"bind","source":5,"target":"/a"}]}`, []want{{"unrecognized", "sensitive", "none", "mounts", "not_applicable"}}},
		{"workspaceMount unrecognized", `{"workspaceMount":"junk"}`, []want{{"unrecognized", "sensitive", "none", "mounts", "not_applicable"}}},
		{"workspaceMount volume keeps a schema valid kind", `{"workspaceMount":"type=volume,source=w,target=/w"}`, []want{{"named_volume_mount", "ordinary", "volume_name", "/w", "read_write"}}},
		{"-v anonymous", run("-v", "/data"), []want{{"named_volume_mount", "ordinary", "none", "/data", "read_write"}}},
		{"-v joined bind", run("-v/srv/a:/b:ro"), []want{{"bind_mount", "sensitive", "absolute_path", "/b", "read_only"}}},
		{"valued flag without value", run("--network"), []want{{"unrecognized", "sensitive", "none", "runArgs", "not_applicable"}}},
		{"valued flag consumes the next flag", run("-e", "--init"), []want{{"run_args_env", "sensitive", "literal_or_ref", "-e", "not_applicable"}}},
		{"env-file forms", run("--env-file", "~/e", "--env-file=rel", "--env-file", "${localEnv:F}"), []want{
			{"run_args_env", "sensitive", "home_relative", "--env-file", "not_applicable"},
			{"run_args_env", "sensitive", "relative_path", "--env-file", "not_applicable"},
			{"run_args_env", "sensitive", "variable_reference", "--env-file", "not_applicable"}}},
		{"host and container namespaces", run("--pid=host", "--ipc=container:x", "--uts=private"), []want{{"host_namespace", "sensitive", "none", "--pid", "not_applicable"}, {"host_namespace", "sensitive", "none", "--ipc", "not_applicable"}}},
		{"ignored flags", run("--init", "--rm", "-it", "-p", "80:80", "-m512m", "--memory=1g", "--user", "root", "-h", "x", "--label", "a=b"), nil},
		{"build-arg forms", `{"build":{"options":["--build-arg","NAME","--build-arg","X=1","--build-arg=T=${localEnv:Z}","--secret","id=a,env=A","--ssh"]}}`, []want{
			{"build_arg", "sensitive", "variable_reference", "NAME", "not_applicable"},
			{"build_arg", "sensitive", "variable_reference", "T", "not_applicable"},
			{"build_secret", "sensitive", "variable_reference", "--secret", "not_applicable"},
			{"build_secret", "sensitive", "none", "--ssh", "not_applicable"}}},
		{"initializeCommand empty", `{"initializeCommand":""}`, nil},
		{"privileged false", `{"privileged":false}`, nil},
		{"compose any form", `{"dockerComposeFile":"c.yaml"}`, []want{{"not_inspected", "sensitive", "none", "dockerComposeFile", "not_applicable"}}},
		{"duplicate key keeps first position, last value", `{"mounts":["type=bind,source=/a,target=/a"],"privileged":true,"mounts":["type=volume,source=h,target=/h"]}`, []want{
			{"named_volume_mount", "ordinary", "volume_name", "/h", "read_write"},
			{"privileged", "sensitive", "none", "privileged", "not_applicable"}}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			entries, _ := classify(t, c.declaration)
			if len(entries) != len(c.want) {
				t.Fatalf("%d entries: %+v", len(entries), entries)
			}
			for index, w := range c.want {
				got := entries[index]
				form := w.form
				if form == "literal_or_ref" {
					form = got.SourceForm
					if form != "variable_reference" && form != "literal" {
						t.Fatalf("%+v", got)
					}
				}
				if got.Kind != w.kind || got.Class != w.class || got.SourceForm != form || got.Target != w.target || got.Access != w.access {
					t.Fatalf("entry %d: got %+v want %+v", index, got, w)
				}
			}
			validateEntries(t, entries)
		})
	}
}

func TestNoFileOrNetworkImports(t *testing.T) {
	// CT-091: the classifier is a pure function of the declaration bytes.
	files, _ := os.ReadDir(".")
	forbidden := regexp.MustCompile(`"(os|os/exec|net|net/http|io/ioutil|path/filepath)"`)
	for _, file := range files {
		if strings.HasSuffix(file.Name(), "_test.go") || !strings.HasSuffix(file.Name(), ".go") {
			continue
		}
		contents, _ := os.ReadFile(file.Name())
		if forbidden.Match(contents) {
			t.Errorf("%s imports a package that reaches the host", file.Name())
		}
	}
}

func FuzzClassify(f *testing.F) {
	// Whatever the declaration holds, an accepted one yields entries that
	// satisfy the schema and no more than the limit, and nothing panics.
	f.Add(`{"mounts":["type=bind,source=${localEnv:A,b},target=/x,ro"],"runArgs":["-v","a:b:ro","-e","--x=y","-eA=B"]}`)
	f.Add(`{"build":{"options":["--secret","src=~/x,env=Y"]},"features":{"":{"":"${env:X}"}},"containerEnv":{"":"x"}}`)
	f.Add(`{"mounts":[{"type":"volume","readOnly":true},[],null,5]}`)
	schema, err := schematest.LoadCredentialDelivery()
	if err != nil {
		f.Fatal(err)
	}
	f.Fuzz(func(t *testing.T, declaration string) {
		entries, _, err := Classify([]byte(declaration), nil)
		if err != nil {
			return
		}
		encoded, _ := json.Marshal(entries)
		if err := schema.Validate(encoded); err != nil || len(entries) > MaxEntries {
			t.Fatalf("%v: %s", err, encoded)
		}
	})
}

func TestCredentialExamplesYieldTheirGoldens(t *testing.T) {
	// CT-094, J-CT-02: the checked-in examples classify exactly as their goldens.
	for _, name := range []string{"credential-file-bind", "credential-agent", "credential-env", "credential-sops"} {
		t.Run(name, func(t *testing.T) {
			declaration, err := os.ReadFile(schematest.CredentialTransferPath("../../../../examples/" + name + "/.devcontainer/devcontainer.json"))
			if err != nil {
				t.Fatal(err)
			}
			entries, truncated := classify(t, string(declaration))
			sameEntries(t, entries, golden(t, "examples/"+name+".expected.json"))
			if truncated {
				t.Fatal("truncated")
			}
		})
	}
}

func TestWrongTypesGolden(t *testing.T) {
	// CT-106: every case of fixtures/classification/wrong-types.json.
	var cases []struct {
		Name       string                     `json:"name"`
		Definition json.RawMessage            `json:"definition"`
		Expected   []contract.CredentialEntry `json:"expected"`
	}
	if err := json.Unmarshal(fixture(t, "classification/wrong-types.json"), &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) != 73 {
		t.Fatalf("%d cases", len(cases))
	}
	for _, c := range cases {
		t.Run(c.Name, func(t *testing.T) {
			entries, _ := classify(t, string(c.Definition))
			sameEntries(t, entries, c.Expected)
			validateEntries(t, entries)
		})
	}
}

func TestSecondVersionMountAmbiguities(t *testing.T) {
	// CT-105: each of these is unrecognized and sensitive, never ordinary.
	for _, declaration := range []string{
		`{"mounts":["type=bind,source=${localWorkspaceFolder}/a,target=/w/${containerWorkspaceFolder}"]}`,
		`{"mounts":["type=bind,source=${localWorkspaceFolder},target=/w,consistency=${x,y}"]}`,
		`{"mounts":["type=bind,source=${localWorkspaceFolder},target=/w,consistency=${containerWorkspaceFolder}"]}`,
		`{"mounts":["type=volume,source=a${localEnv:H},target=/v"]}`,
		`{"mounts":[{"type":"bind","source":"${localWorkspaceFolder}","target":"/w","readOnly":true,"readonly":true}]}`,
		`{"mounts":[{"type":"bind","source":"${localWorkspaceFolder}","target":"/w,src=/etc"}]}`,
		`{"mounts":[{"type":["bind"],"source":"/a","target":"/b"}]}`,
		`{"mounts":["type=Bind,source=/a,target=/b"]}`,
		`{"mounts":["SRC=/a,type=bind,target=/b"]}`,
		`{"runArgs":["-v","${localEnv:X}"]}`,
		`{"mounts":["type=bind,source=${localWorkspaceFolder},target=/w,consistency=a,consistency=b"]}`,
		`{"mounts":["type=bind,source=${localWorkspaceFolder},target=/w,bind-propagation=a,bind-propagation=b"]}`,
		`{"mounts":["type=volume,source=v,target=/w,volume-subpath=a,volume-subpath=b"]}`,
		`{"mounts":[{"type":"bind","source":"${localWorkspaceFolder}","target":"/w","readOnly":"${localEnv:X}"}]}`,
		`{"mounts":[{"type":"bind","source":"${localWorkspaceFolder}","target":"/w","readOnly":"true,src=/home/u"}]}`,
	} {
		entries, _ := classify(t, declaration)
		if len(entries) != 1 || entries[0].Kind != "unrecognized" || entries[0].Class != "sensitive" {
			t.Fatalf("%s: %+v", declaration, entries)
		}
	}
	for _, declaration := range []string{
		`{"mounts":["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]}`,
		`{"mounts":[{"type":"bind","source":"${localWorkspaceFolder}/d","target":"/w","readOnly":"yes"}]}`,
	} {
		if entries, _ := classify(t, declaration); len(entries) != 1 || entries[0].Kind == "unrecognized" {
			t.Fatalf("%s: %+v", declaration, entries)
		}
	}
}

// TR-022, TR-023: each element gives the entry, its twin gives none.
func TestTrustBoundaryRules(t *testing.T) {
	runArgs := func(elements ...string) string {
		raw, _ := json.Marshal(map[string]any{"runArgs": elements})
		return string(raw)
	}
	options := func(elements ...string) string {
		raw, _ := json.Marshal(map[string]any{"build": map[string]any{"options": elements}})
		return string(raw)
	}
	cacheFrom := func(value string) string {
		raw, _ := json.Marshal(map[string]any{"build": map[string]any{"cacheFrom": value}})
		return string(raw)
	}
	for _, c := range []struct{ kind, attack, twin string }{
		{"host_namespace", runArgs("--network=container:abc"), runArgs("--network=net1")},
		{"host_namespace", runArgs("--pid=${localEnv:P}"), runArgs("--pid=private")},
		{"host_namespace", runArgs("--network", "name=container:abc"), runArgs("--network", "name=net1,ip=10.0.0.2")},
		{"host_namespace", runArgs("--net=name=net1,alias=${localEnv:A}"), runArgs("--net=name=net1,alias=a")},
		{"privileged", runArgs("${localEnv:FLAG}"), runArgs("--init")},
		{"privileged", runArgs("-${localEnv:L}"), runArgs("-u", "${localEnv:U}")},
		{"privileged", runArgs("--priv${localEnv:X}"), runArgs("--name=${localEnv:X}")},
		{"privileged", runArgs("--volumes-from", "abc"), runArgs("--hostname", "abc")},
		{"privileged", runArgs("--volumes-from"), runArgs("--init")},
		{"privileged", runArgs("--device-cgroup-rule=c 1:3 r"), runArgs("--cpus=1")},
		{"privileged", runArgs("--use-api-socket"), runArgs("--read-only")},
		{"privileged", runArgs("-itv/s:/d"), runArgs("-it")},
		{"unrecognized", runArgs("--restart=always"), runArgs("--restart=no")},
		{"privileged", options("--output=type=local,dest=/x"), options("--progress", "plain", "--pull", "--no-cache")},
		{"privileged", options("-o", "x"), options("--pull")},
		{"privileged", cacheFrom("type=local,src=/x"), cacheFrom("registry.example/app:cache")},
		{"privileged", cacheFrom("--output"), cacheFrom("app")},
	} {
		entries, _ := classify(t, c.attack)
		if len(entries) == 0 || entries[0].Kind != c.kind || entries[0].Class != "sensitive" {
			t.Errorf("%s: %+v", c.attack, entries)
		}
		validateEntries(t, entries)
		if entries, _ := classify(t, c.twin); len(entries) != 0 {
			t.Errorf("twin %s: %+v", c.twin, entries)
		}
	}
}
