package refresh

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/projectious-work/aibox/internal/terminal/seam"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// MarkerItem is one entry of the marker items (delivery.feature.marker).
type MarkerItem struct {
	Name   string `json:"name"`
	Kind   string `json:"kind"`
	Value  string `json:"value"`
	SHA256 string `json:"sha256"`
}

// Marker is /usr/local/share/aibox/terminal/feature.json.
type Marker struct {
	FeatureVersion string       `json:"featureVersion"`
	ConfigPath     string       `json:"configPath"`
	AssetRoot      string       `json:"assetRoot"`
	Items          []MarkerItem `json:"items"`
}

func (s *Service) readMarker() (Marker, error) {
	var marker Marker
	file, err := os.Open(s.d.Marker)
	if err != nil {
		return marker, fmt.Errorf("the marker %s is absent; run refresh inside the workspace container with the Feature workspace/terminal", s.d.Marker)
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, 1<<20+1))
	if err != nil || len(data) > 1<<20 {
		return marker, fmt.Errorf("the marker %s cannot be read", s.d.Marker)
	}
	if err := json.Unmarshal(data, &marker); err != nil {
		return marker, fmt.Errorf("the marker %s is not valid", s.d.Marker)
	}
	if marker.FeatureVersion != s.d.FeatureVersion {
		return marker, fmt.Errorf("the marker %s names the Feature version %q, but this executable is %q", s.d.Marker, marker.FeatureVersion, s.d.FeatureVersion)
	}
	return marker, nil
}

// Observer returns the installed value of a marker item, in the form the
// pin states it.
type Observer func(ctx context.Context, runner Runner, item MarkerItem, assetRoot string) (string, error)

// checkItems compares every item of the marker with the installed one (TW-020).
func (s *Service) checkItems(ctx context.Context, marker Marker) error {
	for _, item := range marker.Items {
		observed, err := s.d.Observe(ctx, s.d.Runner, item, marker.AssetRoot)
		if err != nil {
			observed = "unavailable"
		}
		if !itemMatches(item, observed) {
			return fmt.Errorf("%s is installed at %q, but its pin is %q; rebuild the workspace image with the Feature at its pin", item.Name, observed, item.Value)
		}
	}
	return nil
}

func itemMatches(item MarkerItem, observed string) bool {
	observed = strings.TrimSpace(observed)
	want := strings.TrimSpace(item.Value)
	if observed == want {
		return true
	}
	if isProgram(item) && !strings.HasPrefix(item.Name, "aibox") && item.Name != "tmux" {
		for _, token := range strings.Fields(observed) {
			if token == want || token == "v"+want || "v"+token == want {
				return true
			}
		}
	}
	return false
}

func observeInstalled(ctx context.Context, runner Runner, item MarkerItem, assetRoot string) (string, error) {
	switch {
	case item.Name == "tmux":
		out, err := runner.Run(ctx, []string{"dpkg-query", "-W", "-f=${Version}", "tmux"})
		if err != nil || out.ExitCode != 0 {
			return "", errors.New("tmux is not installed by dpkg")
		}
		return out.Stdout, nil
	case item.Kind == "plugin" || item.Kind == "git-archive":
		if !safeName(item.Name) {
			return "", errors.New("invalid plugin name")
		}
		dir := item.Name
		if dir == "powerkit" { // delivery.items[powerkit].installPath is .../tmux/plugins/tmux-powerkit/
			dir = "tmux-powerkit"
		}
		data, err := os.ReadFile(filepath.Join(seam.AssetPath(assetRoot), "tmux", "plugins", dir, ".aibox-pin"))
		if err != nil {
			return "", err
		}
		return string(data), nil
	case isProgram(item):
		if !safeName(item.Name) {
			return "", errors.New("invalid executable name")
		}
		flag := "--version"
		if item.Name == "lnav" {
			flag = "-V"
		}
		out, err := runner.Run(ctx, []string{seam.Executable(item.Name), flag})
		if err != nil || out.ExitCode != 0 {
			return "", errors.New("the executable does not report its version")
		}
		if item.Name == "yazi" {
			// Yazi 26.x prints a block ("Yazi\n    Version: 26.9.1 (8dd895c 2026-09-01)\n    Debug  : false ..."): the first line is only its name. The version is
			// read as the preview part reads it (TW-292).
			if v := ParseYaziVersion(out.Stdout); v != "" {
				return v, nil
			}
		}
		return strings.TrimSpace(strings.SplitN(out.Stdout, "\n", 2)[0]), nil
	case isData(item):
		// A file of the package that install.sh checked against SHA256SUMS (aibox-attention.entries.json); TW-020 compares no value for it.
		if !safeName(item.Name) {
			return "", errors.New("invalid data item name")
		}
		if info, err := os.Stat(filepath.Join(seam.AssetPath(assetRoot), "harness", item.Name)); err != nil || !info.Mode().IsRegular() {
			return "", errors.New("the data file is not installed")
		}
		return item.Value, nil
	}
	return "", errors.New("unknown item kind")
}

// isProgram reports the items that are a program whose `--version` is read. The kinds of a marker are not one vocabulary: the marker that
// install.sh writes says `executable` (aibox) and `release-archive` (Yazi, lnav), the V1-11 tests and delivery.items say `executable`, and
// feature-marker.schema.json allows `built` for what the Feature builds; a `built` item with a program name is read like an executable.
func isProgram(item MarkerItem) bool {
	return item.Kind == "executable" || item.Kind == "release-archive" || (item.Kind == "built" && !isData(item))
}

// isData reports the item that is a file of the package, checked by install.sh against SHA256SUMS (the attention entries).
func isData(item MarkerItem) bool {
	return item.Kind == "data" || (item.Kind == "built" && strings.HasSuffix(item.Name, ".json"))
}
func safeName(name string) bool {
	return name != "" && !strings.ContainsAny(name, "/\x00") && name != "." && name != ".." && !bytes.ContainsRune([]byte(name), 0)
}
