//go:build !(linux && (amd64 || arm64))

package preview

import "errors"

// InstallSocketFilter is unavailable on this platform; renders carry sandbox_network_filter_unavailable.
func InstallSocketFilter() error {
	return errors.New("seccomp is available on linux amd64 and arm64 only")
}
