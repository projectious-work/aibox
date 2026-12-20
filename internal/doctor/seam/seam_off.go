//go:build !drtest

// Package seam holds the few values that a test of doctor@v2 may replace.
// The release build (no tag drtest) returns the production values and reads
// no environment variable (doctor@v2 testSeams, DR-006).
package seam

import (
	"crypto/x509"
	"time"
)

// Root is the directory that stands in for "/" in the probe paths of the local context.
func Root() string { return "" }

// Now is the clock of observedAt.
func Now() time.Time { return time.Now() }

// RegistryHost replaces the registry host of every reference; empty keeps it.
func RegistryHost() string { return "" }

// Roots are the certificate authorities of the online check; nil selects the system roots.
func Roots() *x509.CertPool { return nil }

// Enabled reports whether this is a drtest build.
func Enabled() bool { return false }
