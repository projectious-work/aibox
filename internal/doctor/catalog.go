package doctor

import (
	_ "embed"
	"encoding/json"
)

//go:embed catalog_options.json
var catalogText []byte

// catalog holds the options of the Features of tool-catalog@v1 (registry and id to options).
var catalog struct {
	Registry string                    `json:"registry"`
	Features map[string]map[string]any `json:"features"`
}

func init() { _ = json.Unmarshal(catalogText, &catalog) }
