package lifecycle

import (
	"crypto/sha256"
	"encoding/json"
	"math/big"
	"strings"
)

const (
	idLabelConfig     = "devcontainer.config_file"
	idLabelWorkspace  = "devcontainer.local_folder"
	devcontainerIDLen = 52
	homeVolumePrefix  = "aibox-home-"
)

// DevcontainerID computes the devcontainerId of the pinned Dev Container CLI
// 0.89.0 (function Q_ of dist/spec-node/devContainersSpecCLI.js, LC-312 f):
// the SHA-256 of the JSON text of the object of the two id labels with its
// keys sorted, read as a big-endian integer, written in base 32 with the
// digits 0-9a-v and left-padded with 0 to 52 characters.
// root and configPath are the canonical root and the canonical path of the
// selected configuration file.
func DevcontainerID(root, configPath string) string {
	// encoding/json sorts map keys and does not escape anything that JSON.stringify
	// leaves alone, except <, > and & which SetEscapeHTML(false) restores.
	var out strings.Builder
	encoder := json.NewEncoder(&out)
	encoder.SetEscapeHTML(false)
	_ = encoder.Encode(map[string]string{idLabelConfig: configPath, idLabelWorkspace: root})
	sum := sha256.Sum256([]byte(strings.TrimSuffix(out.String(), "\n")))
	text := new(big.Int).SetBytes(sum[:]).Text(32)
	if len(text) < devcontainerIDLen {
		text = strings.Repeat("0", devcontainerIDLen-len(text)) + text
	}
	return text
}

// HomeVolumeName is the name of the home volume of an environment,
// aibox-home- followed by the devcontainerId (LC-312 a, f).
func HomeVolumeName(root, configPath string) string {
	return homeVolumePrefix + DevcontainerID(root, configPath)
}
