package knowledge

import (
	"embed"
	"io/fs"
)

//go:embed all:embedded
var embedded embed.FS

// Embedded returns the store that is embedded in the binary, loaded for the
// running product version (without a leading v).
func Embedded(version string) (*Store, error) {
	sub, err := fs.Sub(embedded, "embedded")
	if err != nil {
		return nil, err
	}
	return Load(sub, version)
}
