package signals

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

const dir = "../../../docs/specs/terminal-workspace/v3/fixtures/signals/"

func read(t *testing.T, name string) Signals {
	t.Helper()
	data, err := os.ReadFile(dir + name)
	if err != nil {
		t.Fatal(err)
	}
	var s Signals
	if err := json.Unmarshal(data, &s); err != nil {
		t.Fatal(err)
	}
	return s
}

func TestRecordedFixturesAreRoundTripped(t *testing.T) {
	for _, name := range []string{"recorded.json", "absent-defaults.json", "rxvt-default.json", "no-color-empty.json"} {
		want := read(t, name)
		p := filepath.Join(t.TempDir(), "s", "terminal-signals.json")
		if err := RecordSignals(p, want); err != nil {
			t.Fatal(err)
		}
		if info, _ := os.Stat(p); info.Mode().Perm() != 0o600 {
			t.Errorf("%s: mode %v", name, info.Mode())
		}
		if got := ReadSignals(p); !reflect.DeepEqual(got, want) {
			t.Errorf("%s: %+v != %+v", name, got, want)
		}
	}
}

func TestCollect(t *testing.T) {
	yes := func(string) *bool { v := true; return &v }
	if s := CollectSignals("15;default;0", "", "xterm", yes); s.Colorfgbg != nil || s.NoColor || s.Italic == nil || !*s.Italic {
		t.Errorf("rxvt: %+v", s) // the rxvt value does not match the pattern and counts as null (rxvt-default.json)
	}
	if s := CollectSignals("0;15", "", "", func(string) *bool { return nil }); s.Colorfgbg == nil || *s.Colorfgbg != "0;15" || s.Italic != nil {
		t.Errorf("recorded: %+v", s)
	}
	if s := CollectSignals("0;15;$(x)", "1", "", nil); s.Colorfgbg != nil || !s.NoColor {
		t.Errorf("injection: %+v", s)
	}
	if s := CollectSignals("", "", "", nil); s.NoColor {
		t.Error("an empty NO_COLOR is not set")
	}
}

func TestInvalidFileGivesDefaults(t *testing.T) {
	for _, bad := range []string{"{", `{"colorfgbg":"0;15"}`, `{"colorfgbg":"x","noColor":false,"italic":null}`, `{"colorfgbg":null,"noColor":false,"italic":null,"x":1}`} {
		p := filepath.Join(t.TempDir(), "f.json")
		os.WriteFile(p, []byte(bad), 0o600)
		if got := ReadSignals(p); !reflect.DeepEqual(got, Signals{}) {
			t.Errorf("%s: %+v", bad, got)
		}
	}
	if got := ReadSignals("/nonexistent/x"); !reflect.DeepEqual(got, Signals{}) {
		t.Error("absent file")
	}
}
