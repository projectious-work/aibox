package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func call(args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	code := run(process{args: args, env: func(k string) string {
		if k == "HOME" {
			return "/nonexistent-home"
		}
		return ""
	}, stdout: &out, stderr: &errb})
	return code, out.String(), errb.String()
}

func TestUsage(t *testing.T) {
	for _, a := range [][]string{nil, {"--watch"}, {"--plugin-json"}, {"--plugin-json", "nope"}, {"list", "middle", "x"}, {"list", "left"}, {"--once", "x"}} {
		if code, out, errs := call(a...); code != 2 || out != "" || !strings.HasPrefix(errs, "usage:") {
			t.Errorf("%v: %d %q %q", a, code, out, errs)
		}
	}
}

func TestPluginJSONShape(t *testing.T) {
	code, out, _ := call("--plugin-json", "aibox_mig")
	if code != 0 {
		t.Fatal(code)
	}
	var m map[string]any
	if err := json.Unmarshal([]byte(out), &m); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"name", "value", "health", "icon", "degraded"} {
		if _, ok := m[k]; !ok {
			t.Errorf("missing %s", k)
		}
	}
	if _, ok := m["degraded"].(bool); !ok {
		t.Error("degraded must be boolean")
	}
}

func TestVersionIsTheFeatureVersion(t *testing.T) {
	if code, out, _ := call("--version"); code != 0 || out != "1.0.0\n" {
		t.Fatal(code, out)
	}
}
