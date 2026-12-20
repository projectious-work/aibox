package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"sync"
	"testing"
)

const specRoot = "../../docs/specs/workspace-preview/v3/"

var (
	buildOnce sync.Once
	binPath   string
	buildErr  error
)

// build compiles the test build (tag pvtest) once.
func build(t *testing.T) string {
	t.Helper()
	buildOnce.Do(func() {
		dir, err := os.MkdirTemp("", "pvbin")
		if err != nil {
			buildErr = err
			return
		}
		binPath = filepath.Join(dir, "aibox-preview")
		cmd := exec.Command("go", "build", "-tags", "pvtest", "-o", binPath, ".")
		out, err := cmd.CombinedOutput()
		if err != nil {
			buildErr = &exec.ExitError{}
			t.Logf("%s", out)
		}
	})
	if buildErr != nil {
		t.Fatal("build failed")
	}
	return binPath
}

const fakeTool = `#!/bin/sh
# Fake tool of the offline journeys: logs the argument vector, answers from the case.
printf '%s\n' "$0 $*" >> "@LOG@"
case "${0##*/}" in
@FAIL@) exit 1 ;;
esac
for a in "$@"; do
  case "$a" in
    -sOutputFile=*) printf 'PNG' > "${a#-sOutputFile=}" ;;
    */tmp/*/out.png) printf 'PNG' > "$a" ;;
    */tmp/*/out) printf 'PNG' > "$a.png" ;;
  esac
done
case "${0##*/}" in
@TRUNC@) i=0; while [ $i -lt 40000 ]; do printf 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n'; i=$((i+1)); done ;;
esac
printf 'FAKE %s\n' "${0##*/}"
`

func TestRenderCasesEqualTheGoldens(t *testing.T) {
	bin := build(t)
	var in struct {
		Cases []struct {
			ID        string            `json:"id"`
			Path      string            `json:"path"`
			Kind      string            `json:"kind"`
			HeadHex   string            `json:"headHex"`
			Installed []string          `json:"installed"`
			Outcomes  map[string]string `json:"outcomes"`
			Width     int               `json:"width"`
			Height    int               `json:"height"`
			Page      int               `json:"page"`
			Mode      string            `json:"mode"`
			Size      *int64            `json:"size"`
			Pixels    int               `json:"pixels"`
		} `json:"cases"`
	}
	data, _ := os.ReadFile(specRoot + "fixtures/matrix/render-cases.json")
	if err := json.Unmarshal(data, &in); err != nil {
		t.Fatal(err)
	}
	var golden map[string]map[string]any
	data, _ = os.ReadFile(specRoot + "fixtures/matrix/render-cases.golden.json")
	_ = json.Unmarshal(data, &golden)
	for _, c := range in.Cases {
		c := c
		if c.Kind != "" && c.Kind != "file" && c.Kind != "directory" {
			continue
		}
		skip := false
		for _, o := range c.Outcomes {
			skip = skip || o == "timeout"
		}
		if skip || c.Size != nil || c.Pixels > 0 {
			continue // exercised by the unit tests of the planner
		}
		t.Run(c.ID, func(t *testing.T) {
			dir := t.TempDir()
			bindir := filepath.Join(dir, "bin")
			_ = os.MkdirAll(bindir, 0o755)
			for _, tool := range c.Installed {
				script := strings.NewReplacer("@LOG@", filepath.Join(dir, "log"), "@FAIL@", failTool(c.Outcomes, "fail"), "@TRUNC@", failTool(c.Outcomes, "truncated")).Replace(fakeTool)
				_ = os.WriteFile(filepath.Join(bindir, tool), []byte(script), 0o755)
			}
			// the file itself lives at the case path below a temp root
			root := filepath.Join(dir, "w")
			_ = os.MkdirAll(root, 0o755)
			head, _ := hex.DecodeString(c.HeadHex)
			target := filepath.Join(root, filepath.Base(c.Path))
			if c.Kind == "directory" {
				_ = os.MkdirAll(target, 0o755)
			} else {
				_ = os.WriteFile(target, head, 0o644)
			}
			args := []string{"render", target, "--format", "json"}
			if c.Width > 0 {
				args = append(args, "--width", itoa(c.Width))
			}
			if c.Height > 0 {
				args = append(args, "--height", itoa(c.Height))
			}
			if c.Page > 0 {
				args = append(args, "--page", itoa(c.Page))
			}
			if c.Mode != "" {
				args = append(args, "--mode", c.Mode)
			}
			cmd := exec.Command(bin, args...)
			cache := filepath.Join(dir, "cache")
			cmd.Env = []string{"HOME=" + dir, "PV_TEST_PATH=" + bindir, "PV_TEST_CACHE_ROOT=" + cache, "PATH=/usr/bin:/bin"}
			var out, errb bytes.Buffer
			cmd.Stdout, cmd.Stderr = &out, &errb
			if err := cmd.Run(); err != nil {
				t.Fatalf("%v: %s", err, errb.String())
			}
			var got map[string]any
			if err := json.Unmarshal(out.Bytes(), &got); err != nil {
				t.Fatalf("%v: %s", err, out.String())
			}
			want := golden[c.ID]
			// members that differ by design: the path of the file, the argv (placeholders carry the temp cache root), timing, output path, bytes, text
			for _, m := range []string{"timing", "path", "argv"} {
				delete(got, m)
				delete(want, m)
			}
			// sandbox_network_filter_unavailable may legitimately be present where the kernel refuses the filter.
			var fs []any
			for _, f := range got["findings"].([]any) {
				if f.(map[string]any)["id"] != "sandbox_network_filter_unavailable" {
					fs = append(fs, f)
				}
			}
			got["findings"] = fs
			o := got["output"].(map[string]any)
			for _, m := range []string{"path", "bytes", "text"} {
				delete(o, m)
			}
			wf, _ := want["findings"].([]any)
			if len(wf) == 0 {
				want["findings"] = []any(nil)
				if len(fs) == 0 {
					got["findings"] = []any(nil)
				}
			}
			if !reflect.DeepEqual(got, want) {
				t.Errorf("got  %v\nwant %v", got, want)
			}
		})
	}
}

func failTool(o map[string]string, kind string) string {
	for tool, v := range o {
		if v == kind {
			return tool
		}
	}
	return "-none-"
}

func itoa(n int) string { return strconv.Itoa(n) }
