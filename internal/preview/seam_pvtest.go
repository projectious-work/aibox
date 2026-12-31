//go:build pvtest

package preview

import (
	"os"
	"slices"
	"strings"
)

// Seam returns the value of the test seam PV_TEST_<name> (executables.testSeams); only test builds (tag pvtest) honour
// them, and only release builds lack the names: the release executables hold no PV_TEST_ string.
func Seam(name string) string { return os.Getenv("PV_TEST_" + name) }

// SeamEnv returns the environment entry that passes a seam to a child process.
func SeamEnv(name, value string) []string { return []string{"PV_TEST_" + name + "=" + value} }

// RendererEnv drops the test seams that the sandbox stage received: a renderer holds exactly the variables of
// sandbox.environment.set (PV-051).
func RendererEnv(env []string) []string {
	return slices.DeleteFunc(slices.Clone(env), func(kv string) bool { return strings.HasPrefix(kv, "PV_TEST_") })
}
