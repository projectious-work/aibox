// Package preview implements the safe renderer, the classifier, the sanitizer and the cache of the Feature
// workspace/preview (workspace-preview@v2, PV-030 to PV-062). It runs no shell and opens no network connection.
package preview

import (
	_ "embed"
	"encoding/json"
	"sync"
)

//go:embed data/contract.json
var contractJSON []byte

// Magic is one signature of a format (interfaces.json formats[].magic).
type Magic struct {
	Ext    []string `json:"ext"`
	Hex    any      `json:"hex"`
	Offset int      `json:"offset"`
	Window int      `json:"window"`
	Also   *struct {
		Offset int    `json:"offset"`
		Hex    string `json:"hex"`
	} `json:"also"`
}

// Step is one step of a render chain.
type Step struct {
	Tool     string   `json:"tool"`
	Feature  string   `json:"feature"`
	Argv     []string `json:"argv"`
	Output   string   `json:"output"`
	Sanitize string   `json:"sanitize"`
	Builtin  string   `json:"builtin"`
	Modes    []string `json:"modes"`
	Pipe     *Step    `json:"pipe"`
}

// Bounds are the per-format limits.
type Bounds struct {
	MaxInputBytes  int64 `json:"maxInputBytes"`
	TimeoutSeconds int   `json:"timeoutSeconds"`
	MaxOutputBytes int   `json:"maxOutputBytes"`
	MaxLines       int   `json:"maxLines"`
}

// Format is a row of the format matrix.
type Format struct {
	ID         string   `json:"id"`
	Label      string   `json:"label"`
	Extensions []string `json:"extensions"`
	Magic      []Magic  `json:"magic"`
	Previewer  string   `json:"previewer"`
	Bounds     Bounds   `json:"bounds"`
	TextLike   bool     `json:"textLike"`
	Chain      []Step   `json:"chain"`
}

// Contract is the embedded projection of interfaces.json.
type Contract struct {
	Classification struct {
		TextProbeBytes        int      `json:"textProbeBytes"`
		UnsupportedExtensions []string `json:"unsupportedExtensions"`
		UnsupportedSignatures []struct {
			ID  string `json:"id"`
			Hex string `json:"hex"`
		} `json:"unsupportedSignatures"`
	} `json:"classification"`
	Limits struct {
		MaxPixels int `json:"maxPixels"`
		MaxPage   int `json:"maxPage"`
	} `json:"limits"`
	SQLiteSchemaQuery   string             `json:"sqliteSchemaQuery"`
	FormatMatrixVersion string             `json:"formatMatrixVersion"`
	Formats             []Format           `json:"formats"`
	ToolFeatures        map[string]*string `json:"toolFeatures"`
	Sandbox             struct {
		OutputCaps struct {
			ImageBytes int64 `json:"imageBytes"`
			Columns    int   `json:"columns"`
		} `json:"outputCaps"`
		Cache struct {
			Bounds struct {
				MaxBytes   int64 `json:"maxBytes"`
				MaxEntries int   `json:"maxEntries"`
			} `json:"bounds"`
		} `json:"cache"`
	} `json:"sandbox"`
	Raw map[string]json.RawMessage `json:"-"`
}

var (
	once     sync.Once
	contract *Contract
)

// Load returns the embedded contract.
func Load() *Contract {
	once.Do(func() {
		c := &Contract{}
		if err := json.Unmarshal(contractJSON, c); err != nil {
			panic("preview: embedded contract: " + err.Error())
		}
		_ = json.Unmarshal(contractJSON, &c.Raw)
		contract = c
	})
	return contract
}

// RawSection decodes a top-level member of the contract into v.
func (c *Contract) RawSection(name string, v any) error { return json.Unmarshal(c.Raw[name], v) }

// FormatByID returns the format with the id.
func (c *Contract) FormatByID(id string) *Format {
	for i := range c.Formats {
		if c.Formats[i].ID == id {
			return &c.Formats[i]
		}
	}
	return nil
}
