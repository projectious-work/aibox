package pdfserver

import (
	"encoding/json"
	"os"
	"reflect"
	"testing"
)

func TestDecisionsEqualTheGolden(t *testing.T) {
	var in struct {
		Manifest  jsonManifest            `json:"manifest"`
		Manifests map[string]jsonManifest `json:"manifests"`
		FS        map[string]struct {
			Kind string `json:"kind"`
			Size int64  `json:"size"`
		} `json:"fs"`
		Cases []struct {
			ID      string `json:"id"`
			Request struct {
				Method  string      `json:"method"`
				Target  string      `json:"target"`
				Headers [][2]string `json:"headers"`
				Body    bool        `json:"body"`
			} `json:"request"`
			ManifestKey  string   `json:"manifestKey"`
			OpenStreams  int      `json:"openStreams"`
			AllowedHosts []string `json:"allowedHosts"`
		} `json:"cases"`
	}
	b, err := os.ReadFile("../../docs/specs/workspace-preview/v3/fixtures/server/cases.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(b, &in); err != nil {
		t.Fatal(err)
	}
	var golden map[string]any
	b, _ = os.ReadFile("../../docs/specs/workspace-preview/v3/fixtures/server/cases.golden.json")
	_ = json.Unmarshal(b, &golden)
	c := LoadConfig()
	for _, tc := range in.Cases {
		jm := in.Manifest
		if tc.ManifestKey != "" {
			jm = in.Manifests[tc.ManifestKey]
		}
		m := Manifest{Preferred: jm.Preferred}
		for _, d := range jm.Documents {
			m.Docs = append(m.Docs, Doc{d.Name, d.PDF})
		}
		env := Env{Manifest: m, OpenStreams: tc.OpenStreams, AllowedHosts: tc.AllowedHosts, File: func(p string) File {
			f, ok := in.FS[p]
			if !ok {
				return File{Kind: "missing"}
			}
			return File{f.Kind, f.Size}
		}}
		d := c.Decide(Request{tc.Request.Method, tc.Request.Target, tc.Request.Headers, tc.Request.Body}, env)
		raw, _ := json.Marshal(d)
		var got any
		_ = json.Unmarshal(raw, &got)
		if !reflect.DeepEqual(got, golden[tc.ID]) {
			t.Errorf("%s:\n got %s\nwant %v", tc.ID, raw, golden[tc.ID])
		}
	}
}

type jsonManifest struct {
	Preferred string `json:"preferred"`
	Documents []struct {
		Name string `json:"name"`
		PDF  string `json:"pdf"`
	} `json:"documents"`
}
