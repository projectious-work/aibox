package migrate

import (
	"os"
	"path/filepath"
)

// StateInside reports that the state directory is the project root or lies below it, links resolved. Apply would then
// write the backups and private notes into the project (MG-063). The directory need not exist yet.
func StateInside(stateRoot, root string) bool {
	project, err := os.Stat(root)
	if err != nil || stateRoot == "" {
		return false
	}
	dir, err := filepath.Abs(stateRoot)
	if err != nil {
		return false
	}
	missing := "" // the part that does not exist yet
	for {
		resolved, err := filepath.EvalSymlinks(dir)
		if err == nil {
			dir = filepath.Join(resolved, missing)
			break
		}
		if filepath.Dir(dir) == dir {
			return false
		}
		dir, missing = filepath.Dir(dir), filepath.Join(filepath.Base(dir), missing)
	}
	for {
		if info, err := os.Stat(dir); err == nil && os.SameFile(info, project) {
			return true
		}
		if filepath.Dir(dir) == dir {
			return false
		}
		dir = filepath.Dir(dir)
	}
}
