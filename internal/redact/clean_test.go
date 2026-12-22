package redact

import (
	"strings"
	"testing"
)

const tokenCanary = "ghp_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"

func TestSplitSecretsAreRedacted(t *testing.T) { // TR-052
	r := New([]string{"MY_TOKEN=sup3r-secret-value"}, "")
	for name, split := range map[string]string{
		"zero width": tokenCanary[:20] + "\u200b" + tokenCanary[20:],
		"escape":     tokenCanary[:20] + "\x1b[31m" + tokenCanary[20:],
		"control":    tokenCanary[:20] + "\x07" + tokenCanary[20:],
		"known":      "sup3r-\x1b[0msecret-value",
	} {
		got := r.SecretsSplit("a " + split + " b")
		if got != "a "+Replacement+" b" {
			t.Errorf("%s: %q", name, got)
		}
	}
	plain := "no secret\x1b[31m here"
	if got := r.SecretsSplit(plain); got != plain {
		t.Errorf("changed %q", got)
	}
}

func TestSecretLinesAreRedacted(t *testing.T) { // TR-051
	r := New([]string{"PRIVATE_KEY=first-long-line\r\nsecond-long-line\nshort"}, "")
	got := r.Secrets("x second-long-line y first-long-line z short")
	if strings.Contains(got, "long-line") || !strings.Contains(got, "short") {
		t.Fatalf("%q", got)
	}
}

func TestTail(t *testing.T) { // TR-053, LC-377
	r := New(nil, "")
	text := tokenCanary[:20] + "\x1b[1m" + tokenCanary[20:] + "\n" + strings.Repeat("y", 3000) + "\u202e"
	got := r.Tail(text, 2048)
	if len([]rune(got)) > 2048 || strings.ContainsAny(got, "\x1b\n\u202e") || strings.Contains(got, "ghp_") {
		t.Fatalf("%q", got)
	}
}
