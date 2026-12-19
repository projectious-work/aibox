//go:build !pvtest

package preview

// Seam returns "" in a release build: the executables read only the inputs of executables.inputsFromEnvironment.
func Seam(name string) string { return "" }
