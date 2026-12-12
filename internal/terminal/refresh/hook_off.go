//go:build !twtest

package refresh

// afterStep is the crash seam of the offline gate (J-TW-17); the release
// build has none.
func afterStep(string) {}
