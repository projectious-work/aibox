// Package theme is the theme core of workspace-theme@v1: the catalog of 37 families and 82 variants, the selection,
// the emphasis and accessibility rules, and the deterministic renderers of the theme part of a generation (tmux
// palette, PowerKit theme, Starship presets, shell environment, Yazi and lnav). It has no side effect and reads no
// environment; the callers (aibox refresh, aibox-theme) supply every input.
package theme

import (
	"embed"
	"encoding/json"
	"fmt"
	"sort"
	"sync"
)

//go:embed catalog
var catalogFS embed.FS

// CatalogFiles lists the embedded catalog files (relative to catalog/), the unit of the SHA-256 check of TH-014.
func CatalogFiles() []string {
	var out []string
	var walk func(dir string)
	walk = func(dir string) {
		entries, _ := catalogFS.ReadDir(dir)
		for _, e := range entries {
			p := dir + "/" + e.Name()
			if e.IsDir() {
				walk(p)
			} else {
				out = append(out, p[len("catalog/"):])
			}
		}
	}
	walk("catalog")
	sort.Strings(out)
	return out
}

// CatalogFile returns the bytes of an embedded catalog file.
func CatalogFile(rel string) ([]byte, error) { return catalogFS.ReadFile("catalog/" + rel) }

// Variant is one entry of catalog/themes.json.
type Variant struct {
	ID             string             `json:"id"`
	V0Name         string             `json:"v0Name"`
	Family         string             `json:"family"`
	V0Family       string             `json:"v0Family"`
	Mode           string             `json:"mode"`
	Variant        *string            `json:"variant"`
	Palette        map[string]string  `json:"palette"`
	Chrome         map[string]string  `json:"chrome"`
	Derived        map[string]any     `json:"derived"`
	Attributes     map[string]any     `json:"attributes"`
	EmphasisMin    string             `json:"emphasisMin"`
	NoneAllowed    bool               `json:"noneAllowed"`
	ContrastFloor  *float64           `json:"contrastFloor"`
	ContrastFloors map[string]float64 `json:"contrastFloors"`
	V0Suspect      string             `json:"v0Suspect"`
}

type themesFile struct {
	Floors         map[string]float64 `json:"floors"`
	SelectionFloor map[string]float64 `json:"selectionFloor"`
	Variants       []Variant          `json:"variants"`
}

// ModeEntry is the default and the named variants of one mode of a family.
type ModeEntry struct {
	Default  string            `json:"default"`
	Variants map[string]string `json:"variants"`
}

// Family is one entry of catalog/families.json.
type Family struct {
	ID    string               `json:"id"`
	Modes map[string]ModeEntry `json:"modes"`
}

// Preset is one prompt preset of catalog/prompts.json.
type Preset struct {
	ID       string `json:"id"`
	Template string `json:"template"`
	Summary  string `json:"summary"`
}

type loaded struct {
	floors    map[string]float64
	selFloor  map[string]float64
	variants  []Variant
	byID      map[string]*Variant
	families  []Family
	familyMap map[string]*Family
	presets   []Preset
	presetMap map[string]*Preset
	fontClass map[string]string
}

var (
	once sync.Once
	cat  *loaded
)

func catalog() *loaded {
	once.Do(func() {
		c := &loaded{byID: map[string]*Variant{}, familyMap: map[string]*Family{}, presetMap: map[string]*Preset{}}
		must := func(name string, v any) {
			data, err := catalogFS.ReadFile("catalog/" + name)
			if err == nil {
				err = json.Unmarshal(data, v)
			}
			if err != nil {
				panic(fmt.Sprintf("theme: embedded catalog %s: %v", name, err))
			}
		}
		var t themesFile
		must("themes.json", &t)
		c.floors, c.selFloor, c.variants = t.Floors, t.SelectionFloor, t.Variants
		for i := range c.variants {
			c.byID[c.variants[i].ID] = &c.variants[i]
		}
		var f struct {
			Families []Family `json:"families"`
		}
		must("families.json", &f)
		c.families = f.Families
		for i := range c.families {
			c.familyMap[c.families[i].ID] = &c.families[i]
		}
		var p struct {
			Presets []Preset `json:"presets"`
		}
		must("prompts.json", &p)
		c.presets = p.Presets
		for i := range c.presets {
			c.presetMap[c.presets[i].ID] = &c.presets[i]
		}
		cat = c
	})
	return cat
}

// Variants returns the 82 variants in catalog order.
func Variants() []Variant { return catalog().variants }

// VariantByID returns the variant of a catalog id.
func VariantByID(id string) (Variant, bool) {
	v, ok := catalog().byID[id]
	if !ok {
		return Variant{}, false
	}
	return *v, true
}

// Families returns the 37 families in catalog order.
func Families() []Family { return catalog().families }

// FamilyByID returns a family.
func FamilyByID(id string) (Family, bool) {
	f, ok := catalog().familyMap[id]
	if !ok {
		return Family{}, false
	}
	return *f, true
}

// Presets returns the eight prompt presets.
func Presets() []Preset { return catalog().presets }

// PresetIDs returns the ids of the presets.
func PresetIDs() []string {
	var out []string
	for _, p := range catalog().presets {
		out = append(out, p.ID)
	}
	return out
}

// Error is a theme refusal; Code is always invalid_input.
type Error struct{ Code, Message string }

func (e *Error) Error() string { return e.Message }

func invalid(format string, a ...any) *Error {
	return &Error{Code: "invalid_input", Message: fmt.Sprintf(format, a...)}
}
