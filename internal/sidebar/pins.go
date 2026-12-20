package sidebar

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
)

var featureVersionRe = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)

// Marker is the member set of sidebar/feature.json that the helper reads.
type Marker struct {
	FeatureVersion string `json:"featureVersion"`
	AssetRoot      string `json:"assetRoot"`
}

// ReadMarker reads <root>/sidebar/feature.json; ok is false where it is absent or unreadable.
func ReadMarker(root string) (Marker, bool) {
	var m Marker
	data, err := os.ReadFile(filepath.Join(root, "sidebar", "feature.json"))
	if err != nil || len(data) > 1<<16 || json.Unmarshal(data, &m) != nil || !featureVersionRe.MatchString(m.FeatureVersion) {
		return Marker{}, false
	}
	return m, true
}

// LoadPins reads pins.json of the installed Feature (<root>/<featureVersion>/sidebar/pins.json). Where the Feature is
// not installed or the file is unreadable the pins are empty and every metric reads source_not_qualified (SB-038).
func LoadPins(root string) Pins {
	pins := Pins{}
	m, ok := ReadMarker(root)
	if !ok {
		return pins
	}
	data, err := os.ReadFile(filepath.Join(root, m.FeatureVersion, "sidebar", "pins.json"))
	if err != nil || len(data) > 1<<16 {
		return pins
	}
	var doc struct {
		Sources []struct {
			Name            string            `json:"name"`
			VerifiedVersion *string           `json:"verifiedVersion"`
			Metrics         map[string]string `json:"metrics"`
		} `json:"sources"`
	}
	if json.Unmarshal(data, &doc) != nil {
		return pins
	}
	for _, s := range doc.Sources {
		e := PinEntry{Metrics: s.Metrics}
		if s.VerifiedVersion != nil {
			e.VerifiedVersion = *s.VerifiedVersion
		}
		pins[s.Name] = e
	}
	return pins
}

// SourceQualified reports whether every metric that the source provides is verified (setup.sources[].qualified).
func SourceQualified(p Pins, src string) bool {
	for _, n := range SourceProvides[src] {
		if p.Status(src, n) != "verified" {
			return false
		}
	}
	return p[src].VerifiedVersion != ""
}
