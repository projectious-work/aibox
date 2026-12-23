package lifecycle

import (
	"strings"
	"testing"
)

func TestViolationDetailNamesWhatTheEngineReports(t *testing.T) {
	want := expected{sources: map[string]bool{"/srv/project": true}, volumes: map[string]bool{"cache": true}}
	c := &Container{
		Host: HostSettings{NetworkMode: "host", SecurityOpt: []string{"label=disable", "seccomp=" + strings.Repeat("x", 500)}},
		Mounts: []Mount{
			{Type: "bind", Source: "/host_mnt/srv/project", Destination: "/workspace"},
			{Type: "bind", Source: "/srv/project", Destination: "/again"},
			{Type: "volume", Name: "other", Destination: "/data"},
		},
	}
	for _, test := range []struct {
		property, target string
		has              []string
	}{
		{"NetworkMode", "", []string{"HostConfig.NetworkMode `host`", "expects neither `host`"}},
		{"SecurityOpt", "", []string{"`label=disable`, `seccomp=", "...`; aibox expects nothing."}},
		{"", "/workspace", []string{"`/host_mnt/srv/project`; aibox expects", "`/srv/project`"}},
		{"", "/again", []string{"`/srv/project`, which the definition names"}},
		{"", "/data", []string{"volume `other`", "`cache`"}},
	} {
		got := violationDetail(nil, c, want, test.property, test.target)
		for _, part := range test.has {
			if !strings.Contains(got, part) {
				t.Errorf("%s%s: %q lacks %q", test.property, test.target, got, part)
			}
		}
		if len(got) > 800 {
			t.Errorf("%s%s: %d bytes", test.property, test.target, len(got))
		}
	}
}
