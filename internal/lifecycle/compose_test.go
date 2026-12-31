package lifecycle

import (
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"testing"
)

// composeRoot writes a project with the given files (path to text) and a
// Compose devcontainer.json naming the listed files; it returns the root.
func composeRoot(t *testing.T, files map[string]string, compose ...string) string {
	t.Helper()
	root := t.TempDir()
	list := `"` + strings.Join(compose, `","`) + `"`
	files[".devcontainer/devcontainer.json"] = `{"dockerComposeFile":[` + list + `],"service":"app"}`
	for path, text := range files {
		full := filepath.Join(root, path)
		if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(full, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

const appBase = "services:\n  app:\n    image: x\n"

func loadCode(t *testing.T, root string) (*Definition, string) {
	t.Helper()
	def, err := LoadDefinition(root, nil)
	if err == nil {
		return def, ""
	}
	var r *refusal
	if !errors.As(err, &r) {
		t.Fatalf("not a refusal: %v", err)
	}
	return nil, r.code
}

func TestComposeRefusals(t *testing.T) {
	cases := map[string]struct {
		yaml string
		code string
	}{
		"include":               {"include: [other.yaml]\n" + appBase, CodeUnsupportedDefinition},
		"unknown service key":   {appBase + "    gpus: all\n", CodeUnsupportedDefinition},
		"unknown top key":       {appBase + "models: {}\n", CodeUnsupportedDefinition},
		"cache_to":              {"services:\n  app:\n    build:\n      context: .\n      dockerfile_inline: FROM x\n      cache_to: [x]\n", CodeUnsupportedDefinition},
		"url context":           {"services:\n  app:\n    build: https://example.invalid/x.git\n", CodeUnsupportedDefinition},
		"git context":           {"services:\n  app:\n    build:\n      context: git@example.invalid:x/y.git\n", CodeUnsupportedDefinition},
		"context outside":       {"services:\n  app:\n    build:\n      context: ../..\n      dockerfile_inline: FROM x\n", CodeUnsupportedDefinition},
		"interpolated mount":    {appBase + "    volumes:\n      - ${D}:/d\n", CodeUnsupportedDefinition},
		"interpolated cap":      {appBase + "    cap_add: [\"${C}\"]\n", CodeUnsupportedDefinition},
		"interpolated env_file": {appBase + "    env_file: ${F}\n", CodeUnsupportedDefinition},
		"duplicate key":         {appBase + "    image: y\n", CodeUnsupportedDefinition},
		"bad yaml":              {"services:\n  app: [unclosed\n", CodeUnsupportedDefinition},
		"custom tag":            {"services:\n  app:\n    image: !custom x\n", CodeUnsupportedDefinition},
		"binary tag":            {"services:\n  app:\n    image: !!binary eA==\n", CodeUnsupportedDefinition},
		"two documents":         {appBase + "---\n" + appBase, CodeUnsupportedDefinition},
		"merge non mapping":     {"services:\n  app:\n    <<: [1]\n", CodeUnsupportedDefinition},
		"name interpolated":     {"name: ${X}\n" + appBase, CodeUnsupportedDefinition},
		"extends cycle":         {"services:\n  app:\n    extends: {service: b}\n  b:\n    extends: {service: app}\n", CodeUnsupportedDefinition},
		"extends outside":       {"services:\n  app:\n    extends: {file: ../../x.yaml, service: b}\n", CodeUnsupportedDefinition},
		"extends absent":        {"services:\n  app:\n    extends: {file: nope.yaml, service: b}\n", CodeUnsupportedDefinition},
		"profiles":              {appBase + "    profiles: [dev]\n", CodeUnsupportedDefinition},
		"no primary":            {"services:\n  other:\n    image: x\n", CodeUnsupportedDefinition},
		"env_file absent":       {appBase + "    env_file: [missing.env]\n", CodeInvalidInput},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			root := composeRoot(t, map[string]string{".devcontainer/compose.yaml": c.yaml}, "compose.yaml")
			if _, code := loadCode(t, root); code != c.code {
				t.Fatalf("code %q, want %q", code, c.code)
			}
		})
	}
	t.Run("absent named file", func(t *testing.T) {
		root := composeRoot(t, map[string]string{".devcontainer/compose.yaml": appBase}, "compose.yaml", "compose.local.yaml")
		if _, code := loadCode(t, root); code != CodeInvalidInput {
			t.Fatalf("code %q", code)
		}
	})
	t.Run("alias depth", func(t *testing.T) {
		var b strings.Builder
		b.WriteString("x-a0: &a0 {k: v}\n")
		for i := 1; i <= 12; i++ {
			b.WriteString("x-a" + strconv.Itoa(i) + ": &a" + strconv.Itoa(i) + " [*a" + strconv.Itoa(i-1) + "]\n")
		}
		root := composeRoot(t, map[string]string{".devcontainer/compose.yaml": b.String() + appBase}, "compose.yaml")
		if _, code := loadCode(t, root); code != CodeUnsupportedDefinition {
			t.Fatalf("code %q", code)
		}
	})
}

func classification(t *testing.T, yaml string, extra map[string]string) []string {
	t.Helper()
	files := map[string]string{".devcontainer/compose.yaml": yaml}
	for k, v := range extra {
		files[k] = v
	}
	def, code := loadCode(t, composeRoot(t, files, "compose.yaml"))
	if def == nil {
		t.Fatalf("refused %s", code)
	}
	return def.ClassificationStrings()
}

func TestComposeClassification(t *testing.T) {
	cases := []struct {
		name string
		yaml string
		want []string
	}{
		{"root bind", appBase + "    volumes: ['..:/workspaces/x']\n", []string{"app/bind_mount:ordinary"}},
		{"devcontainer bind", appBase + "    volumes: ['.:/w']\n", []string{"app/bind_mount:ordinary"}},
		{"parent bind", appBase + "    volumes: ['../..:/p']\n", []string{"app/bind_mount:sensitive"}},
		{"socket long syntax", appBase + "    volumes:\n      - {type: bind, source: /var/run/docker.sock, target: /s}\n", []string{"app/runtime_socket_mount:sensitive"}},
		{"home bind", appBase + "    volumes: ['~/.ssh:/ssh']\n", []string{"app/broad_bind_mount:sensitive"}},
		{"named and anonymous", appBase + "    volumes: ['data:/d', '/anon']\nvolumes:\n  data:\n", []string{"app/named_volume_mount:ordinary"}},
		{"disguised volume", appBase + "    volumes: ['data:/d']\nvolumes:\n  data:\n    driver_opts: {type: none, o: bind, device: /}\n", []string{"app/named_volume_mount:sensitive"}},
		{"privileged", appBase + "    privileged: true\n", []string{"app/privileged:sensitive"}},
		{"privileged false", appBase + "    privileged: false\n", []string{}},
		{"cap_add", appBase + "    cap_add: [SYS_ADMIN]\n", []string{"app/privileged:sensitive"}},
		{"host pid", appBase + "    pid: host\n", []string{"app/host_namespace:sensitive"}},
		{"service network member", "services:\n  app:\n    image: x\n    network_mode: service:db\n  db:\n    image: y\n", []string{}},
		{"service network non-member", appBase + "    network_mode: service:other\n", []string{"app/host_namespace:sensitive"}},
		{"container network", appBase + "    network_mode: container:abc\n", []string{"app/host_namespace:sensitive"}},
		{"env map", appBase + "    environment:\n      MODE: dev\n      TOKEN: x\n      EMPTY:\n", []string{"app/container_env:sensitive", "app/container_env:ordinary"}},
		{"env interpolated", appBase + "    environment:\n      MODE: ${M}\n", []string{"app/container_env:sensitive"}},
		{"env list passthrough", appBase + "    environment: [HOME, A=b]\n", []string{"app/container_env:ordinary", "app/container_env:sensitive"}},
		{"build secrets", "services:\n  app:\n    build:\n      context: .\n      dockerfile_inline: FROM x\n      secrets: [s]\n      network: host\n", []string{"app/build_secret:sensitive", "app/host_namespace:sensitive"}},
		{"merge precedence", "x-b: &b\n  image: z\n  privileged: true\nservices:\n  app:\n    <<: *b\n    privileged: false\n", []string{}},
		{"merge list", "x-a: &a {privileged: true}\nx-b: &b {image: z}\nservices:\n  app:\n    <<: [*a, *b]\n", []string{"app/privileged:sensitive"}},
		{"extends same file", "services:\n  base:\n    privileged: true\n  app:\n    extends: {service: base}\n", []string{"app/privileged:sensitive", "base/privileged:sensitive"}},
		{"secret file", appBase + "    secrets: [s]\nsecrets:\n  s:\n    file: ./s.txt\n", []string{"app/bind_mount:sensitive"}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := classification(t, c.yaml, map[string]string{".devcontainer/s.txt": "x"})
			if !reflect.DeepEqual(got, c.want) {
				t.Fatalf("got %v, want %v", got, c.want)
			}
		})
	}
}

func TestComposeBindSymlinkOutsideRoot(t *testing.T) {
	root := composeRoot(t, map[string]string{".devcontainer/compose.yaml": appBase + "    volumes: ['./link:/l']\n"}, "compose.yaml")
	if err := os.Symlink(t.TempDir(), filepath.Join(root, ".devcontainer", "link")); err != nil {
		t.Fatal(err)
	}
	if _, code := loadCode(t, root); code != CodeInvalidInput {
		t.Fatalf("code %q", code)
	}
}

func TestComposeInputSetOrderAndDigest(t *testing.T) {
	files := map[string]string{
		".devcontainer/a.yaml":        "services:\n  app:\n    image: x\n    env_file: [app.env]\n    extends: {file: base.yaml, service: base}\n  db:\n    build: ./db\n",
		".devcontainer/b.yaml":        "services:\n  db:\n    image: y\n",
		".devcontainer/base.yaml":     "services:\n  base:\n    image: z\n",
		".devcontainer/app.env":       "A=1\n",
		".devcontainer/.env":          "X=1\n",
		".env":                        "Y=1\n",
		".devcontainer/db/Dockerfile": "FROM x\n",
		".devcontainer/db/extra.txt":  "x\n",
	}
	root := composeRoot(t, files, "a.yaml", "b.yaml")
	def, code := loadCode(t, root)
	if def == nil {
		t.Fatalf("refused %s", code)
	}
	want := []string{
		".devcontainer/devcontainer.json",
		".devcontainer/a.yaml", ".devcontainer/b.yaml",
		".devcontainer/base.yaml",
		".devcontainer/.env", ".env",
		".devcontainer/app.env",
		".devcontainer/db/Dockerfile", ".devcontainer/db/extra.txt",
	}
	if !reflect.DeepEqual(def.InputFiles, want) {
		t.Fatalf("inputs %v", def.InputFiles)
	}
	_, digest, err := def.InputDigest("", "")
	if err != nil {
		t.Fatal(err)
	}
	// Reordering dockerComposeFile changes the digest.
	files[".devcontainer/devcontainer.json"] = `{"dockerComposeFile":["b.yaml","a.yaml"],"service":"app"}`
	if err := os.WriteFile(filepath.Join(root, ".devcontainer/devcontainer.json"), []byte(files[".devcontainer/devcontainer.json"]), 0o644); err != nil {
		t.Fatal(err)
	}
	def2, code := loadCode(t, root)
	if def2 == nil {
		t.Fatalf("refused %s", code)
	}
	_, digest2, err := def2.InputDigest("", "")
	if err != nil || digest == digest2 {
		t.Fatalf("digest not order bound: %v", err)
	}
}

func TestNativeDigestIsSortedAndCoversBuild(t *testing.T) {
	root := t.TempDir()
	write := func(path, text string) {
		full := filepath.Join(root, path)
		_ = os.MkdirAll(filepath.Dir(full), 0o755)
		if err := os.WriteFile(full, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	write(".devcontainer/devcontainer.json", "{\"build\":{\"dockerfile\":\"Dockerfile\"}} // c\n")
	write(".devcontainer/Dockerfile", "FROM x\n")
	write(".devcontainer/devcontainer-lock.json", "{}")
	write(".devcontainer/script.sh", "echo\n")
	def, err0 := LoadDefinition(root, nil)
	if err0 != nil {
		t.Fatalf("refused %v", err0)
	}
	if len(def.InputFiles) != 4 || !def.HasLockfile {
		t.Fatalf("inputs %v", def.InputFiles)
	}
	manifest, _, err := def.InputDigest("", "")
	if err != nil || manifest.Files[0].Path != ".devcontainer/Dockerfile" {
		t.Fatalf("manifest %v %v", manifest, err)
	}
}

func projectName(t *testing.T, files map[string]string) (string, string) {
	t.Helper()
	root := composeRoot(t, files, "compose.yaml")
	def, code := loadCode(t, root)
	if def == nil {
		return "", code
	}
	return def.Compose.ProjectName, ""
}

func TestComposeProjectName(t *testing.T) {
	base := func(extra map[string]string) map[string]string {
		files := map[string]string{".devcontainer/compose.yaml": appBase}
		for k, v := range extra {
			files[k] = v
		}
		return files
	}
	// (4) <basename(root)>_devcontainer, normalized.
	root := composeRoot(t, base(nil), "compose.yaml")
	def, _ := loadCode(t, root)
	if want := normalizeProjectName(filepath.Base(def.Root) + "_devcontainer"); def.Compose.ProjectName != want {
		t.Fatalf("name %q, want %q", def.Compose.ProjectName, want)
	}
	for name, c := range map[string]struct {
		files map[string]string
		want  string
		code  string
	}{
		"root env wins":        {base(map[string]string{".env": "COMPOSE_PROJECT_NAME= Root_Name \n", ".devcontainer/.env": "COMPOSE_PROJECT_NAME=dir\n"}), "root_name", ""},
		"first dir env":        {base(map[string]string{".devcontainer/.env": "COMPOSE_PROJECT_NAME=Shared.Name\r\n"}), "sharedname", ""},
		"last name wins":       {map[string]string{".devcontainer/compose.yaml": "name: first\n" + appBase}, "first", ""},
		"env beats name":       {map[string]string{".devcontainer/compose.yaml": "name: first\n" + appBase, ".devcontainer/.env": "COMPOSE_PROJECT_NAME=envname\n"}, "envname", ""},
		"env interpolated":     {base(map[string]string{".env": "COMPOSE_PROJECT_NAME=${X}\n"}), "", CodeUnsupportedDefinition},
		"dir env interpolated": {base(map[string]string{".devcontainer/.env": "COMPOSE_PROJECT_NAME=a${X}\n"}), "", CodeUnsupportedDefinition},
		"name devcontainer":    {map[string]string{".devcontainer/compose.yaml": "name: devcontainer\n" + appBase}, "devcontainer", ""},
	} {
		t.Run(name, func(t *testing.T) {
			got, code := projectName(t, c.files)
			if got != c.want || code != c.code {
				t.Fatalf("got %q %q, want %q %q", got, code, c.want, c.code)
			}
		})
	}
}

func TestComposeMemberLabels(t *testing.T) {
	root := composeRoot(t, map[string]string{".devcontainer/compose.yaml": appBase, ".devcontainer/compose.local.yaml": appBase}, "compose.yaml", "compose.local.yaml")
	def, _ := loadCode(t, root)
	c := def.Compose
	dir := filepath.Join(def.Root, ".devcontainer")
	files := filepath.Join(dir, "compose.yaml") + "," + filepath.Join(dir, "compose.local.yaml")
	labels := func(config string) map[string]string {
		return map[string]string{"com.docker.compose.project": c.ProjectName, "com.docker.compose.service": "app",
			"com.docker.compose.project.working_dir": dir, "com.docker.compose.project.config_files": config}
	}
	for name, ok := range map[string]bool{
		files: true,
		files + ",/tmp/x/docker-compose.devcontainer.build-1700000000.yml":    true,
		files + ",/tmp/x/docker-compose.devcontainer.containerFeatures-1.yml": true,
		files + ",/tmp/devcontainercli-x/docker-compose/docker-compose.devcontainer.build-1798712123452.yml,/tmp/devcontainercli-x/docker-compose/docker-compose.devcontainer.containerFeatures-1798712124150-546db1ea-19a8-446f-9095-671488d62a9c.yml": true,
		files + ",/tmp/x/docker-compose.devcontainer.containerFeatures-1-other.yml": false,
		files + ",/tmp/x/other.yml": false,
		files + "," + filepath.Join(dir, "docker-compose.devcontainer.build-1.yml"):         false,
		filepath.Join(dir, "compose.yaml"):                                                  false,
		filepath.Join(dir, "compose.local.yaml") + "," + filepath.Join(dir, "compose.yaml"): false,
	} {
		if got := c.MemberLabels(labels(name)); got != ok {
			t.Errorf("%s: %v", name, got)
		}
	}
	bad := labels(files)
	bad["com.docker.compose.oneoff"] = "True"
	if c.MemberLabels(bad) {
		t.Error("one-off accepted")
	}
	bad = labels(files)
	bad["com.docker.compose.service"] = "ghost"
	if c.MemberLabels(bad) {
		t.Error("unknown service accepted")
	}
}

func TestGateRefusals(t *testing.T) {
	def := &Definition{HostHooks: []string{"initializeCommand"}}
	def.Classification = []Entry{{}}
	def.Classification[0].Kind, def.Classification[0].Class = "host_hook", "sensitive"
	// a host hook is no gate refusal: its approval is part of the authorization
	if gate, err := def.Gate(Protected{}); err != nil || gate.NeedsApproval {
		t.Fatalf("gate %v %v", gate, err)
	}
}
