package tex

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"

	"github.com/projectious-work/aibox/internal/jsonc"
)

// Project is a located project definition.
type Project struct {
	Dir        string         // directory that holds the definition's workspace folder
	Definition string         // path of devcontainer.json
	Workspace  string         // workspace root: AIBOX_WORKSPACE or Dir
	Raw        map[string]any // the definition
}

// ErrProjectNotFound is returned where no definition is found.
var ErrProjectNotFound = errors.New("project_not_found")

func definitionIn(dir string) string {
	for _, p := range []string{filepath.Join(dir, ".devcontainer", "devcontainer.json"), filepath.Join(dir, ".devcontainer.json")} {
		if fi, err := os.Stat(p); err == nil && fi.Mode().IsRegular() {
			return p
		}
	}
	return ""
}

// Locate finds the project from --project DIR or by walking up from start (at most 8 levels), PV-120.
func Locate(explicit, start, aiboxWorkspace string) (*Project, error) {
	dir := explicit
	var def string
	if explicit != "" {
		abs, err := filepath.Abs(explicit)
		if err != nil {
			return nil, ErrProjectNotFound
		}
		dir = abs
		def = definitionIn(dir)
	} else {
		dir = start
		for i := 0; i <= 8; i++ {
			if def = definitionIn(dir); def != "" {
				break
			}
			parent := filepath.Dir(dir)
			if parent == dir {
				break
			}
			dir = parent
		}
	}
	if def == "" {
		return nil, ErrProjectNotFound
	}
	data, err := ReadRegular(def, 1<<20)
	if err != nil {
		return nil, ErrProjectNotFound
	}
	std, err := jsonc.Standardize(data)
	if err != nil {
		return nil, ErrProjectNotFound
	}
	var raw map[string]any
	if err := json.Unmarshal(std, &raw); err != nil {
		return nil, ErrProjectNotFound
	}
	ws := dir
	// an explicit --project names the workspace itself: AIBOX_WORKSPACE never overrides it (PV-238, M7)
	if explicit == "" && aiboxWorkspace != "" && filepath.IsAbs(aiboxWorkspace) {
		ws = filepath.Clean(aiboxWorkspace)
	}
	return &Project{Dir: dir, Definition: def, Workspace: ws, Raw: raw}, nil
}

// LatexConfig returns customizations.aibox.latex (an empty object where absent).
func (p *Project) LatexConfig() any {
	c, _ := p.Raw["customizations"].(map[string]any)
	a, _ := c["aibox"].(map[string]any)
	if l, ok := a["latex"]; ok {
		return l
	}
	return map[string]any{}
}

// ComposeFiles returns the Compose files that dockerComposeFile names, relative to the definition's directory.
func (p *Project) ComposeFiles() []string {
	var out []string
	switch x := p.Raw["dockerComposeFile"].(type) {
	case string:
		out = append(out, filepath.Join(filepath.Dir(p.Definition), x))
	case []any:
		for _, e := range x {
			if s, ok := e.(string); ok {
				out = append(out, filepath.Join(filepath.Dir(p.Definition), s))
			}
		}
	}
	return out
}
