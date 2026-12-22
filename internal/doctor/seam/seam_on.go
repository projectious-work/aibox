//go:build drtest

// Package seam: the drtest build reads the replacement values from the
// environment of the test.
//
//	AIBOX_TEST_DR_ROOT           a directory that stands in for the absolute probe paths
//	AIBOX_TEST_DR_NOW            the clock of observedAt (RFC 3339)
//	AIBOX_TEST_DR_REGISTRY_HOST  host:port that replaces the registry host of every reference
//	AIBOX_TEST_DR_CA_FILE        a PEM file of the test certificate authority
package seam

import (
	"crypto/x509"
	"os"
	"time"
)

// Root is the directory that stands in for "/" in the probe paths of the local context.
func Root() string { return os.Getenv("AIBOX_TEST_DR_ROOT") }

// Now is the clock of observedAt.
func Now() time.Time {
	if text := os.Getenv("AIBOX_TEST_DR_NOW"); text != "" {
		if t, err := time.Parse(time.RFC3339, text); err == nil {
			return t
		}
	}
	return time.Now()
}

// RegistryHost replaces the registry host of every reference; empty keeps it.
func RegistryHost() string { return os.Getenv("AIBOX_TEST_DR_REGISTRY_HOST") }

// Roots are the certificate authorities of the online check.
func Roots() *x509.CertPool {
	file := os.Getenv("AIBOX_TEST_DR_CA_FILE")
	if file == "" {
		return nil
	}
	pem, err := os.ReadFile(file)
	if err != nil {
		return nil
	}
	pool := x509.NewCertPool()
	pool.AppendCertsFromPEM(pem)
	return pool
}

// Enabled reports whether this is a drtest build.
func Enabled() bool { return true }
