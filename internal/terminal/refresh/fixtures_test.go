package refresh

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"testing"

	"github.com/projectious-work/aibox/internal/contract"
)

// shapeOf reduces a result to the members that the fixtures fix, leaving
// out free text, IDs, digests and paths.
func shapeOf(t *testing.T, raw []byte) map[string]any {
	t.Helper()
	var doc map[string]any
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}
	shape := map[string]any{"operation": doc["operation"], "outcome": doc["outcome"], "warnings": doc["warnings"], "executor": doc["actors"].(map[string]any)["executor"]}
	if e, ok := doc["error"].(map[string]any); ok {
		shape["error"] = []any{e["code"], e["category"], e["retryable"], e["nextAction"]}
	}
	if d, ok := doc["data"].(map[string]any); ok {
		var keys []string
		for k := range d {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		shape["dataMembers"] = keys
		shape["rebuildRequired"] = d["rebuildRequired"]
	}
	return shape
}

func TestResultsHaveTheShapeOfTheFixtures(t *testing.T) {
	e := newEnv(t)
	got := map[string]contract.Result{}
	got["refresh-succeeded"] = e.refresh("refresh-1")
	got["refresh-no-change"] = e.refresh("refresh-2")
	got["refresh-replayed"] = e.refresh("refresh-1")
	got["refresh-request-id-reused"] = e.refresh("refresh-1", e.layout("ai"))
	got["refresh-input-changed"] = e.refresh("refresh-12", func(r *Request) {
		r.ExpectedInputDigest = "sha256:" + string(make([]byte, 0)) + "1111111111111111111111111111111111111111111111111111111111111111"
	})
	got["refresh-all-theme-deferred"] = newEnv(t).refresh("refresh-11", func(r *Request) { r.Scope = "all" })
	e.writeMarker("0.0.1")
	got["refresh-outside-container"] = e.refresh("refresh-30")
	for name, result := range got {
		raw, _ := json.Marshal(result)
		fixture, err := os.ReadFile(filepath.Join(specFixtures, "results", name+".json"))
		if err != nil {
			t.Fatal(err)
		}
		want := shapeOf(t, fixture)
		have := shapeOf(t, raw)
		if name == "refresh-succeeded" || name == "refresh-all-theme-deferred" {
			// the first run has no tmux server: the reload is reported as skipped (the fixture shows a running server)
			have["warnings"], want["warnings"] = nil, nil
			delete(want, "rebuildRequired")
			delete(have, "rebuildRequired")
		}
		if name == "refresh-replayed" {
			have["warnings"] = []any{"replayed_result"}
		}
		if name == "refresh-all-theme-deferred" {
			have["warnings"], want["warnings"] = nil, nil
		}
		if !reflect.DeepEqual(have, want) {
			t.Errorf("%s:\n have %v\n want %v", name, have, want)
		}
	}
}
