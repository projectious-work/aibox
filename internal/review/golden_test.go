package review_test

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/reviewtest"
)

func TestClassifyGoldens(t *testing.T) {
	var f struct {
		Cases []struct {
			ID, Tool, Class, Reason string
			Argv                    []string
		} `json:"cases"`
	}
	reviewtest.Load(t, "fixtures/classify/cases.json", &f)
	if len(f.Cases) < 100 {
		t.Fatalf("only %d cases", len(f.Cases))
	}
	for _, c := range f.Cases {
		got := review.Classify(c.Tool, c.Argv)
		if got.Class != c.Class || got.Reason != c.Reason {
			t.Errorf("%s %s %q: got %s/%s, want %s/%s", c.ID, c.Tool, c.Argv, got.Class, got.Reason, c.Class, c.Reason)
		}
	}
	if v := review.Classify("rm", []string{"-rf"}); v.Class != "unclassified" || !review.MaybeWrite(v.Class) {
		t.Errorf("unknown tool: %v", v)
	}
}

func TestRemoteAndURLGoldens(t *testing.T) {
	var remotes struct {
		Cases []struct {
			ID, URL     string
			GithubHosts []string          `json:"githubHosts"`
			SSHAliases  map[string]string `json:"sshAliases"`
			Expect      json.RawMessage
		} `json:"cases"`
	}
	reviewtest.Load(t, "fixtures/web/remotes.json", &remotes)
	for _, c := range remotes.Cases {
		r, code := review.ParseRemote(c.URL, c.GithubHosts, c.SSHAliases)
		var want struct {
			Host, Owner, Repo  string
			UserinfoCredential bool
			Error              string
		}
		if err := json.Unmarshal(c.Expect, &want); err != nil {
			t.Fatal(err)
		}
		if want.Error != "" {
			if code != want.Error {
				t.Errorf("%s: error %q, want %q", c.ID, code, want.Error)
			}
			continue
		}
		if code != "" || r.Host != want.Host || r.Owner != want.Owner || r.Repo != want.Repo || r.UserinfoCredential != want.UserinfoCredential {
			t.Errorf("%s: got %+v (%s), want %+v", c.ID, r, code, want)
		}
	}
	var urls struct {
		Cases []struct {
			ID     string
			Remote review.Remote
			Kind   string
			Args   map[string]any
			Expect struct {
				URL   string
				Error string
			}
		} `json:"cases"`
	}
	reviewtest.Load(t, "fixtures/web/urls.json", &urls)
	for _, c := range urls.Cases {
		a, b := "", ""
		switch c.Kind {
		case "branch":
			a = c.Args["branch"].(string)
		case "pr":
			if n, ok := c.Args["number"].(float64); ok {
				a = formatInt(n)
			} else {
				a = "x"
			}
		case "compare":
			a, b = c.Args["base"].(string), c.Args["head"].(string)
		case "commit":
			a = c.Args["sha"].(string)
		}
		got, ok := review.WebURL(c.Remote, c.Kind, a, b)
		if c.Expect.Error != "" {
			if ok {
				t.Errorf("%s: want error, got %s", c.ID, got)
			}
			continue
		}
		if !ok || got != c.Expect.URL {
			t.Errorf("%s: got %q (%v), want %q", c.ID, got, ok, c.Expect.URL)
		}
	}
}

func formatInt(f float64) string {
	b, _ := json.Marshal(int64(f))
	return string(b)
}

func TestCredentialGoldens(t *testing.T) {
	var f struct {
		Canary string
		Cases  []struct {
			ID     string
			State  review.CredentialState
			Expect review.CredentialReport
		}
	}
	reviewtest.Load(t, "fixtures/credentials/cases.json", &f)
	for _, c := range f.Cases {
		got := review.BuildCredentialReport(c.State)
		if got.Credentials == nil {
			got.Credentials = []review.Credential{}
		}
		if !reflect.DeepEqual(canon(t, got), canon(t, c.Expect)) {
			t.Errorf("%s: got %s, want %s", c.ID, review.Canonical(got), review.Canonical(c.Expect))
		}
	}
}

func canon(t *testing.T, v any) string { return review.Canonical(v) }

func TestRenderGoldens(t *testing.T) {
	var in struct {
		Cases []struct {
			ID    string
			Input review.RenderInput
		}
	}
	reviewtest.Load(t, "fixtures/theme/inputs.json", &in)
	if len(in.Cases) != 7 {
		t.Fatalf("%d cases", len(in.Cases))
	}
	for _, c := range in.Cases {
		files, err := review.Render(c.Input)
		if err != nil {
			t.Fatalf("%s: %v", c.ID, err)
		}
		for name, text := range files {
			want, err := os.ReadFile(reviewtest.Spec(filepath.Join("fixtures/render", c.ID, name)))
			if err != nil {
				t.Fatal(err)
			}
			if string(want) != text {
				t.Errorf("%s/%s differs:\n%s\n--- want\n%s", c.ID, name, text, want)
			}
		}
		want, _ := os.ReadFile(reviewtest.Spec(filepath.Join("fixtures/render", c.ID, "manifest.json")))
		m := review.BuildManifest(c.Input, files)
		if string(m.Bytes()) != string(want) {
			t.Errorf("%s/manifest.json differs:\n%s\n--- want\n%s", c.ID, m.Bytes(), want)
		}
		if err := reviewtest.ValidateSchema(t, "generation-manifest.schema.json", m); err != nil {
			t.Errorf("%s: %v", c.ID, err)
		}
	}
	var bad struct {
		Cases []struct {
			ID     string
			Input  review.RenderInput
			Expect struct{ Error string }
		}
	}
	reviewtest.Load(t, "fixtures/theme/invalid-inputs.json", &bad)
	for _, c := range bad.Cases {
		_, err := review.Render(c.Input)
		e, ok := err.(*review.Error)
		if !ok || e.Code != c.Expect.Error {
			t.Errorf("%s: got %v, want %s", c.ID, err, c.Expect.Error)
		}
	}
}

func TestDoctorGoldens(t *testing.T) {
	var f struct {
		Cases []struct {
			ID     string
			State  review.DoctorState
			Expect json.RawMessage
		}
	}
	reviewtest.Load(t, "fixtures/doctor/cases.json", &f)
	for _, c := range f.Cases {
		got := review.BuildReport(c.State)
		var want any
		_ = json.Unmarshal(c.Expect, &want)
		if canon(t, got) != canon(t, want) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, canon(t, got), canon(t, want))
		}
		if err := reviewtest.ValidateSchema(t, "review-status.schema.json", got); err != nil {
			t.Errorf("%s: %v", c.ID, err)
		}
	}
}
