//go:build !aibox_testseams && !twtest

package settings

// seamEnvironment holds the environment names of the acceptance test seams;
// the shipped build has none, so they are unknown names like any other.
var seamEnvironment []string
