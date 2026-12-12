//go:build !twtest

package refresh

// afterStep is the crash seam of the offline gate (J-TW-17); the release
// build has none.
func afterStep(string) {}

// seamReloadFailure and seamRestoreFailure are the failure seams of the offline gate; the release
// build has none.
func seamReloadFailure() error  { return nil }
func seamRestoreFailure() error { return nil }
