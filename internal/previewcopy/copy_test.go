package previewcopy

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"strings"
	"testing"
)

const specRoot = "../../docs/specs/workspace-preview/v3/"

type fake struct{ tmuxOK, ttyOK bool }

func (f fake) LoadTmuxBuffer([]byte) error {
	if f.tmuxOK {
		return nil
	}
	return errors.New("tmux failed")
}
func (f fake) WriteTTY([]byte) error {
	if f.ttyOK {
		return nil
	}
	return errors.New("tty failed")
}

func TestCasesEqualTheGolden(t *testing.T) {
	var in struct {
		Cases []struct {
			ID         string `json:"id"`
			PayloadHex string `json:"payloadHex"`
			PayloadLen int    `json:"payloadLen"`
			MaxBytes   *int   `json:"maxBytes"`
			Env        struct {
				Tmux       bool  `json:"tmux"`
				TmuxBinary bool  `json:"tmuxBinary"`
				TmuxOK     *bool `json:"tmuxOk"`
				TTY        bool  `json:"tty"`
			} `json:"env"`
		} `json:"cases"`
	}
	data, err := os.ReadFile(specRoot + "fixtures/clipboard/cases.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, &in); err != nil {
		t.Fatal(err)
	}
	var golden map[string]any
	data, _ = os.ReadFile(specRoot + "fixtures/clipboard/cases.golden.json")
	_ = json.Unmarshal(data, &golden)
	for _, c := range in.Cases {
		payload, _ := hex.DecodeString(c.PayloadHex)
		if c.PayloadHex == "" {
			payload = []byte(strings.Repeat("x", c.PayloadLen))
		}
		max := MaxBytes
		if c.MaxBytes != nil {
			max = *c.MaxBytes
		}
		ok := c.Env.TmuxOK == nil || *c.Env.TmuxOK
		got := Copy(payload, max, Env{c.Env.Tmux, c.Env.TmuxBinary, c.Env.TTY}, fake{tmuxOK: ok, ttyOK: true})
		b, _ := json.Marshal(got)
		var g any
		_ = json.Unmarshal(b, &g)
		if !reflect.DeepEqual(g, golden[c.ID]) {
			t.Errorf("%s: %v want %v", c.ID, g, golden[c.ID])
		}
	}
}
