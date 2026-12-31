//go:build !pvtest

package preview

// Seam returns "" in a release build: the executables read only the inputs of executables.inputsFromEnvironment.
func Seam(name string) string { return "" }

// SeamEnv returns no environment entry in a release build.
func SeamEnv(name, value string) []string { return nil }

// RendererEnv returns env: the sandbox stage of a release build receives no seam, only the variables of
// sandbox.environment.set (PV-051).
func RendererEnv(env []string) []string { return env }
