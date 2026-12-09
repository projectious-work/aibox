//go:build aibox_testseams

package settings

// seamEnvironment holds the environment names of the acceptance test seams,
// accepted only in a build with the tag aibox_testseams, and only these.
var seamEnvironment = []string{
	"AIBOX_TEST_KNOWLEDGE_STORE", "AIBOX_TEST_PRODUCT_VERSION", "AIBOX_TEST_REGISTRY_COLLISION",
	"AIBOX_TEST_FILE_ACCESS_LOG", "AIBOX_TEST_SOCKET_LOG",
}
