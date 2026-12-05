package lifecycle

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

const specResults = "../../spec/environment-lifecycle/v1/fixtures/results"

const goldenHome = "aibox-home-0gm6pq1tird67vtq57l6jfb34cov3106bjmsvfrjkm5m3os5j5vr"

// normalized is the actual result with the normalization of results.normalization
// applied, as a generic value without the message of an error.
func (f *svcFixture) normalized(res *contract.Result) map[string]any {
	raw, _ := json.Marshal(res)
	text := string(raw)
	text = strings.ReplaceAll(text, f.root, "/ROOT")
	text = strings.ReplaceAll(text, res.InputDigest, "sha256:"+strings.Repeat("0", 64))
	text = strings.ReplaceAll(text, HomeVolumeName(f.root, f.config), goldenHome)
	text = strings.ReplaceAll(text, "sha256:"+strings.Repeat("e", 64), imgOld)
	var m map[string]any
	_ = json.Unmarshal([]byte(text), &m)
	if e, ok := m["error"].(map[string]any); ok {
		delete(e, "message")
	}
	if data, ok := m["data"].(map[string]any); ok {
		if _, ok := data["observedAt"]; ok {
			data["observedAt"] = "2026-01-01T00:00:00Z"
		}
	}
	return m
}

// golden reads a frozen result; adjust applies the readings of the dev note
// where the requirement text wins over the fixture.
func golden(t *testing.T, name string, adjust func(map[string]any)) map[string]any {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(specResults, name))
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatal(err)
	}
	if e, ok := m["error"].(map[string]any); ok {
		delete(e, "message")
	}
	if adjust != nil {
		adjust(m)
	}
	return m
}

func (f *svcFixture) matches(t *testing.T, res *contract.Result, name string, adjust func(map[string]any)) {
	t.Helper()
	got, want := f.normalized(res), golden(t, name, adjust)
	g, _ := json.MarshalIndent(got, "", " ")
	w, _ := json.MarshalIndent(want, "", " ")
	if string(g) != string(w) {
		gl, wl := strings.Split(string(g), "\n"), strings.Split(string(w), "\n")
		var diff []string
		for i := 0; i < len(gl) || i < len(wl); i++ {
			a, b := "", ""
			if i < len(gl) {
				a = gl[i]
			}
			if i < len(wl) {
				b = wl[i]
			}
			if a != b {
				diff = append(diff, "got  "+a, "want "+b)
			}
		}
		t.Fatalf("%s differs:\n%s", name, strings.Join(diff, "\n"))
	}
}

func withID(id string) func(*Request) { return func(r *Request) { r.RequestID = id } }

func chain(fs ...func(*Request)) func(*Request) {
	return func(r *Request) {
		for _, f := range fs {
			f(r)
		}
	}
}

func goldenFixture(t *testing.T) *svcFixture {
	f := newSvc(t, "minimal")
	_ = os.Remove(filepath.Join(f.root, ".devcontainer", ".gitignore"))
	return f
}

func TestGoldenBuildUpStatusStop(t *testing.T) {
	f := goldenFixture(t)
	f.imageID = imgOld
	f.matches(t, f.run(contract.BuildEnvironment, withID("lc-s01-1")), "r01-build-succeeded.json", nil)
	f.matches(t, f.run(contract.StartEnvironment, withID("lc-s03-1")), "r03-up-succeeded.json", nil)
	// r18 holds the evidence of a record that a read never takes (LC-088)
	f.matches(t, f.run(contract.InspectEnvironment, withID("lc-s03-3")), "r18-status-running.json", func(m map[string]any) { m["evidence"] = []any{} })
	f.matches(t, f.run(contract.StartEnvironment, withID("lc-s04-1")), "r04-up-no-change.json", func(m map[string]any) {
		// the creation input is recorded, so no warning
	})
	digest := f.digest()
	stop := chain(func(r *Request) { r.ResourceID, r.ExpectedInputDigest = cid("c1"), digest })
	// r06 lists only the volume; LC-141 lists the image of the container too (reading)
	f.matches(t, f.run(contract.StopEnvironment, chain(stop, withID("lc-s05-1"))), "r06-stop-succeeded.json", func(m map[string]any) {
		d := m["data"].(map[string]any)
		d["retainedData"] = []any{"image:" + imgOld, "volume:" + goldenHome}
	})
	f.matches(t, f.run(contract.StopEnvironment, chain(stop, withID("lc-s05-2"))), "r07-stop-no-change.json", func(m map[string]any) {
		d := m["data"].(map[string]any)
		d["retainedData"] = []any{"image:" + imgOld, "volume:" + goldenHome}
	})
	f.box.containers[cid("c1")].Status = "running"
	rm := chain(stop, func(r *Request) { r.Yes = true })
	f.matches(t, f.run(contract.RemoveEnvironment, chain(rm, withID("lc-s06-1"))), "r08-remove-succeeded.json", nil)
	// r09 gives an absent container the image and name of its last inspection, which nothing keeps (reading)
	f.matches(t, f.run(contract.RemoveEnvironment, chain(rm, withID("lc-s06-2"))), "r09-remove-no-change.json", func(m map[string]any) {
		r := m["data"].(map[string]any)["resources"].([]any)[0].(map[string]any)
		delete(r, "imageId")
		delete(r, "names")
	})
}

func TestGoldenFailuresAndRebuild(t *testing.T) {
	f := goldenFixture(t)
	f.upCreates = false
	f.matches(t, f.run(contract.StartEnvironment, withID("lc-s09-1")), "r12-up-partial-postcondition.json", nil)
	g := goldenFixture(t)
	g.buildExit = 1
	// r02: a failed build is failed with child_failed and the record
	g.matches(t, g.run(contract.BuildEnvironment, withID("lc-s02-1")), "r02-build-child-failed.json", nil)
	h := goldenFixture(t)
	h.addContainer(cid("c1"), "running", h.homeMount())
	h.upID = cid("c2")
	h.box.images["old:latest"] = imgOld
	digest := h.digest()
	yes := func(r *Request) { r.Yes, r.ResourceID, r.ExpectedInputDigest = true, cid("c1"), digest }
	h.buildExit = 1
	h.matches(t, h.run(contract.RebuildEnvironment, chain(yes, withID("lc-s10-1"))), "r24-rebuild-preflight-failed.json", nil)
	h.buildExit = 0
	// LC-141 lists the image of the removed container as retained
	h.matches(t, h.run(contract.RebuildEnvironment, chain(yes, withID("lc-s10-2"))), "r17-rebuild-succeeded.json", func(m map[string]any) {
		m["data"].(map[string]any)["retainedData"] = []any{"image:" + imgOld, "volume:" + goldenHome}
	})
}

func TestGoldenPurge(t *testing.T) {
	f := goldenFixture(t)
	name := HomeVolumeName(f.root, f.config)
	f.box.volumes[name] = true
	f.addContainer(cid("c1"), "exited", f.homeMount())
	f.record(contract.StartEnvironment, "succeeded", map[string]any{"retainedData": []string{"volume:" + name}})
	digest := f.digest()
	purge := func(r *Request) {
		r.Yes, r.ResourceID, r.ExpectedInputDigest, r.PurgeHome, r.HomeVolume = true, cid("c1"), digest, true, name
	}
	f.matches(t, f.run(contract.RemoveEnvironment, chain(purge, withID("lc-s15-1"))), "r25-purge-succeeded.json", nil)
	f.matches(t, f.run(contract.RemoveEnvironment, chain(purge, withID("lc-s15-2"))), "r26-purge-no-change.json", func(m map[string]any) {
		r := m["data"].(map[string]any)["resources"].([]any)[0].(map[string]any)
		delete(r, "imageId")
		delete(r, "names")
	})
}
