//go:build !trtest

package harnessmerge

import "strings"

// beforeWrite is the place of the test seam trBeforeWrite; it does nothing in
// a build without the tag trtest.
func beforeWrite(string) {}

// RefusedSeam names the first variable of the trust test seams, which a build
// without the tag refuses.
func RefusedSeam(environ []string) string {
	for _, entry := range environ {
		if name, _, _ := strings.Cut(entry, "="); strings.HasPrefix(name, "AIBOX_TEST_TR_") {
			return name
		}
	}
	return ""
}
