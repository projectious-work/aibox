package knowledge

import (
	"embed"
	"io/fs"
)

//go:embed all:generated
var embedded embed.FS

// Embedded returns the store that is embedded in the binary, loaded for the
// running product version (without a leading v).
func Embedded(version string) (*Store, error) {
	sub, err := fs.Sub(embedded, "generated")
	if err != nil {
		return nil, err
	}
	return Load(sub, version)
}
